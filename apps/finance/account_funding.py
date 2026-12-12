"""Idempotent main → related account funding (orders or budget operations)."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.finance.models import AccountFundingTransfer
from apps.telegram_ads.client import TelegramAdsClient
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.services.account_connections import campaign_account_snapshot


def fund_platform_managed_transfer(
    campaign,
    *,
    amount: Decimal,
    idempotency_key: str,
    order=None,
    operation=None,
) -> AccountFundingTransfer | None:
    """Move TON from the platform main account to the campaign child account once."""
    if bool(order) == bool(operation):
        raise ValueError("سند انتقال باید دقیقاً به یک سفارش یا یک عملیات بودجه متصل باشد.")
    connection = campaign.telegram_connection
    if not connection or connection.connection_type != "platform_managed":
        return None
    related = connection.related_account
    if (connection.customer_id != campaign.customer_id
            or not related or related.customer_id != campaign.customer_id
            or not related.main_account_id or not related.remote_account_id
            or related.remote_account_id != connection.remote_account_id
            or (order and (order.customer_id != campaign.customer_id or order.campaign_id != campaign.pk))
            or (operation and operation.advertisement.campaign_id != campaign.pk)):
        raise ValueError("مالکیت یا شناسه مقصد انتقال اعتبار با کمپین مطابقت ندارد.")
    if not amount.is_finite() or amount <= 0:
        raise ValueError("مبلغ انتقال معتبر نیست.")

    lookup = {"order": order} if order else {"operation": operation}
    from apps.finance.treasury_protection import central_debit_guard, enabled
    if enabled():
        existing = AccountFundingTransfer.objects.filter(**lookup).first()
        if existing is not None:
            return _existing_transfer(existing, connection, amount, idempotency_key)
    quote_coverage = None
    if operation is not None and enabled():
        from apps.finance.managed_budget_increase import parse_managed_increase_quote
        quote = parse_managed_increase_quote(operation.request_payload or {})
        quote_coverage = quote.cost + quote.buffer
    with central_debit_guard(
        amount, expected_account_id=related.main_account_id,
        order_id=order.pk if order else None, operation_id=operation.pk if operation else None,
        campaign_id=campaign.pk, quote_coverage_irr=quote_coverage,
    ):
        return _execute_transfer(campaign, connection, related, lookup, amount, idempotency_key)


def _existing_transfer(transfer, connection, amount, idempotency_key):
    if (transfer.connection_id != connection.pk or transfer.amount != amount
            or transfer.currency != "TON"
            or transfer.direction != AccountFundingTransfer.Direction.MAIN_TO_RELATED
            or transfer.idempotency_key != idempotency_key):
        raise ValueError("سند انتقال اعتبار با مقصد و مبلغ مطابقت ندارد.")
    if transfer.status == AccountFundingTransfer.Status.COMPLETED:
        return transfer
    if transfer.status == AccountFundingTransfer.Status.FAILED:
        raise ValueError("انتقال اعتبار قبلی ناموفق بوده است؛ بررسی مالی لازم است.")
    raise ValueError("انتقال اعتبار قبلی نیازمند تطبیق است؛ اجرای مجدد ممنوع است.")


def _execute_transfer(campaign, connection, related, lookup, amount, idempotency_key):
    transfer, created = AccountFundingTransfer.objects.get_or_create(
        **lookup,
        defaults={
            "connection": connection,
            "direction": AccountFundingTransfer.Direction.MAIN_TO_RELATED,
            "status": AccountFundingTransfer.Status.EXECUTING,
            "amount": amount,
            "currency": "TON",
            "idempotency_key": idempotency_key,
        },
    )
    if (
        transfer.connection_id != connection.pk
        or transfer.amount != amount
        or transfer.currency != "TON"
        or transfer.direction != AccountFundingTransfer.Direction.MAIN_TO_RELATED
        or transfer.idempotency_key != idempotency_key
    ):
        raise ValueError("سند انتقال اعتبار با مقصد و مبلغ مطابقت ندارد.")
    if transfer.status == AccountFundingTransfer.Status.COMPLETED:
        return transfer
    if transfer.status == AccountFundingTransfer.Status.FAILED:
        raise ValueError("انتقال اعتبار قبلی ناموفق بوده است؛ بررسی مالی لازم است.")
    if transfer.status == AccountFundingTransfer.Status.UNCERTAIN or not created:
        raise ValueError("انتقال اعتبار قبلی نیازمند تطبیق است؛ اجرای مجدد ممنوع است.")

    try:
        result = TelegramAdsClient().transfer_to_related_account(
            account_id=related.remote_account_id,
            amount=float(amount),
            idempotency_key=idempotency_key,
        )
        transaction_id = str(result.get("transaction_id") or "").strip()
        moved = Decimal(str(result.get("amount")))
        main_account = result.get("main_account") or {}
        child_account = result.get("related_account") or {}
        valid = (
            result.get("status") == "completed"
            and transaction_id
            and result.get("currency") == "TON"
            and moved == amount
            and str(main_account.get("account_id") or "") == related.main_account_id
            and str(child_account.get("account_id") or "") == related.remote_account_id
        )
        if not valid:
            raise ValueError("پاسخ انتقال اعتبار کامل یا منطبق نیست.")
        # Persist the verified provider transaction id before any further network read.
        recorded = AccountFundingTransfer.objects.filter(pk=transfer.pk, status=AccountFundingTransfer.Status.EXECUTING).update(
            transaction_id=transaction_id, updated_at=timezone.now(),
            response_payload={"status": "completed", "transaction_id": transaction_id,
                              "currency": "TON", "amount": str(moved),
                              "main_account_id": related.main_account_id,
                              "related_account_id": related.remote_account_id},
        )
        if not recorded:
            raise ValueError("وضعیت انتقال هنگام ثبت رسید تغییر کرده است؛ تطبیق لازم است.")
        child_snapshot = campaign_account_snapshot(campaign)
        if child_snapshot["currency"] != "TON" or child_snapshot["remaining_budget"] < amount:
            raise ValueError("موجودی حساب مرتبط پس از انتقال قابل تأیید نیست.")
        transfer.status = AccountFundingTransfer.Status.COMPLETED
        transfer.transaction_id = transaction_id
        transfer.response_payload = {
            "status": result.get("status"),
            "transaction_id": transaction_id,
            "currency": result.get("currency"),
            "amount": str(moved),
            "main_account_id": related.main_account_id,
            "related_account_id": related.remote_account_id,
        }
        transfer.confirmed_at = timezone.now()
        updated = AccountFundingTransfer.objects.filter(
            pk=transfer.pk, status=AccountFundingTransfer.Status.EXECUTING,
            transaction_id=transaction_id,
        ).update(status=transfer.status, response_payload=transfer.response_payload,
                 confirmed_at=transfer.confirmed_at, updated_at=timezone.now())
        if not updated:
            raise ValueError("وضعیت سند انتقال تغییر کرده است؛ تطبیق مستقل لازم است.")
        transfer.refresh_from_db()
        return transfer
    except Exception as exc:
        AccountFundingTransfer.objects.filter(pk=transfer.pk, status=AccountFundingTransfer.Status.EXECUTING).update(
            status=AccountFundingTransfer.Status.UNCERTAIN,
            error_code=type(exc).__name__, updated_at=timezone.now(),
        )
        raise TelegramAdsError(
            "نتیجه انتقال اعتبار به حساب اختصاصی مشتری نیازمند تطبیق است."
        ) from exc