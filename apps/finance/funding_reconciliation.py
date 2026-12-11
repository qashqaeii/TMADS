"""Read-only reconciliation for uncertain platform account funding transfers."""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.models import AuditLog
from apps.finance.models import AccountFundingTransfer
from apps.telegram_ads.client import TelegramAdsClient


def _manager(actor) -> None:
    if not actor.is_authenticated or not actor.is_platform_manager:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied


def _validate_source_owner(transfer):
    from apps.campaigns.models import Campaign
    connection = transfer.connection
    related = connection.related_account
    if (not related or related.customer_id != connection.customer_id
            or not related.remote_account_id or related.remote_account_id != connection.remote_account_id
            or bool(transfer.order_id) == bool(transfer.operation_id)):
        raise ValueError("مالکیت سند انتقال نیازمند بررسی مستقل است.")
    if transfer.order_id:
        order = transfer.order
        campaign = Campaign.objects.filter(pk=order.campaign_id, customer_id=order.customer_id).first()
        if order.customer_id != connection.customer_id or not campaign:
            raise ValueError("مالکیت سفارش انتقال با حساب مطابقت ندارد.")
    else:
        campaign = transfer.operation.advertisement.campaign
        if campaign.customer_id != connection.customer_id:
            raise ValueError("مالکیت عملیات انتقال با حساب مطابقت ندارد.")
    if campaign.telegram_connection_id and campaign.telegram_connection_id != connection.pk:
        raise ValueError("اتصال کمپین از زمان انتقال تغییر کرده است.")


def _parse_status(status_payload: dict, *, transfer: AccountFundingTransfer) -> dict:
    status = str(status_payload.get("status") or "").strip().lower()
    if status not in {"completed", "failed"}:
        raise ValueError("تراکنش هنوز کامل نشده یا وضعیت آن قابل تأیید نیست.")
    transaction_id = str(status_payload.get("transaction_id") or transfer.transaction_id or "").strip()
    if not transaction_id or (transfer.transaction_id and transaction_id != transfer.transaction_id):
        raise ValueError("شناسه تراکنش در پاسخ تلگرام معتبر نیست.")
    try:
        amount = Decimal(str(status_payload.get("amount")))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("مبلغ تراکنش قابل تأیید نیست.") from None
    if status == "completed" and (amount != transfer.amount or status_payload.get("currency") != transfer.currency):
        raise ValueError("مبلغ یا ارز تراکنش با سند انتقال مطابقت ندارد.")
    return {
        "status": status,
        "transaction_id": transaction_id,
        "amount": str(amount) if status == "completed" else str(transfer.amount),
        "currency": transfer.currency,
        "reconciled_at": timezone.now().isoformat(),
    }


def fetch_transfer_status_payload(transfer: AccountFundingTransfer) -> dict:
    if not transfer.transaction_id:
        raise ValueError("شناسه تراکنش روی سند ثبت نشده است؛ تطبیق دستی لازم است.")
    return TelegramAdsClient().get_account_transaction_status(transfer.transaction_id)


def _validate_evidence_against_transfer(transfer: AccountFundingTransfer, evidence: dict) -> None:
    """Re-check parsed evidence against the locked transfer row before persisting."""
    status = evidence.get("status")
    if status not in {"completed", "failed"}:
        raise ValueError("وضعیت تطبیق معتبر نیست.")
    if str(evidence.get("transaction_id") or "") != str(transfer.transaction_id or "") or not transfer.transaction_id:
        raise ValueError("شناسه تراکنش با سند انتقال مطابقت ندارد.")
    if status == "completed":
        try:
            amount = Decimal(str(evidence.get("amount")))
        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("مبلغ تراکنش قابل تأیید نیست.") from None
        if amount != transfer.amount or evidence.get("currency") != transfer.currency:
            raise ValueError("مبلغ یا ارز تراکنش با سند انتقال مطابقت ندارد.")
        transaction_id = str(evidence.get("transaction_id") or "").strip()
        if not transaction_id:
            raise ValueError("شناسه تراکنش در تطبیق موجود نیست.")


@transaction.atomic
def apply_reconciled_transfer(transfer_id, *, actor, evidence: dict) -> AccountFundingTransfer:
    _manager(actor)
    transfer = AccountFundingTransfer.objects.select_for_update(of=("self",)).get(pk=transfer_id)
    if transfer.status != AccountFundingTransfer.Status.UNCERTAIN:
        raise ValueError("فقط انتقال‌های نیازمند تطبیق قابل بررسی هستند.")
    _validate_source_owner(transfer)
    _validate_evidence_against_transfer(transfer, evidence)

    if evidence["status"] == "failed" and (transfer.response_payload or {}).get("status") == "completed":
        raise ValueError("پاسخ جدید با رسید ثبت‌شده انتقال متناقض است؛ بررسی دستی لازم است.")
    if evidence["status"] == "completed":
        transfer.status = AccountFundingTransfer.Status.COMPLETED
        transfer.transaction_id = evidence["transaction_id"]
        transfer.confirmed_at = timezone.now()
    else:
        transfer.status = AccountFundingTransfer.Status.FAILED
        if transfer.operation_id:
            operation = transfer.operation
            if (operation and operation.action == "increase_budget"
                    and not (operation.result_payload or {}).get("financial", {}).get("ad_write_possible")):
                from apps.finance.managed_budget_increase import release_managed_budget_reservation

                campaign = operation.advertisement.campaign
                release_managed_budget_reservation(campaign.customer, transfer.operation_id)

    transfer.response_payload = {**(transfer.response_payload or {}), "reconciliation": evidence}
    transfer.save(update_fields=["status", "transaction_id", "response_payload", "confirmed_at", "updated_at"])
    AuditLog.objects.create(
        actor=actor,
        action="account_funding_transfer.reconciled",
        entity_type="account_funding_transfer",
        entity_id=transfer.pk,
        new_state=evidence,
    )
    return transfer


def reconcile_uncertain_funding_transfer(transfer_id, *, actor) -> AccountFundingTransfer:
    _manager(actor)
    transfer = AccountFundingTransfer.objects.select_related("connection").get(pk=transfer_id)
    if transfer.status != AccountFundingTransfer.Status.UNCERTAIN:
        raise ValueError("فقط انتقال‌های نیازمند تطبیق قابل بررسی هستند.")
    _validate_source_owner(transfer)
    evidence = _parse_status(fetch_transfer_status_payload(transfer), transfer=transfer)
    return apply_reconciled_transfer(transfer_id, actor=actor, evidence=evidence)