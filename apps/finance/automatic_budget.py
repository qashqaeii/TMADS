"""Opt-in financial queue for explicitly accepted managed budget increases.

No write is replayed after a claim. Ambiguous results retain the wallet reserve
until independent evidence supports settlement or an operator resolves them.
"""
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.finance.managed_budget_increase import (
    parse_managed_increase_quote, settle_managed_budget_increase,
)
from apps.finance.models import AccountFundingTransfer
from apps.notifications.services import notify_customer
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.services.manage_ad import (
    Action, Status, _audit, _checked_remote, _execute_operation, operation_matches_remote,
)
from apps.telegram_ads.services.sync import (
    has_financial_lock, _apply_remote_ad_payload, _sync_campaign_from_remote,
)

logger = logging.getLogger("gramads.diagnostics")
MARKER = "financial_v1"
STALE_AFTER = timedelta(minutes=30)
READ_INTERVAL = timedelta(minutes=5)
MAX_READS = 5


def binding(campaign, ad):
    connection = campaign.telegram_connection
    related = connection.related_account if connection else None
    return {
        "campaign_id": str(campaign.pk),
        "connection_id": str(campaign.telegram_connection_id or ""),
        "account_id": str(connection.remote_account_id if connection else ""),
        "main_id": str(related.main_account_id if related else ""),
        "ad_id": str(ad.remote_ad_id),
        "ad_account_id": str(ad.remote_account_id),
    }


def automatic_increase_allowed(campaign, action, data):
    if (action != Action.INCREASE_BUDGET
            or not getattr(settings, "GRAMADS_AUTO_BUDGET_ENABLED", False)
            or not settings.TELEGRAM_ADS_WRITE_ENABLED
            or not settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED
            or campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED}):
        return False
    connection = campaign.telegram_connection
    if (not connection or connection.connection_type != "platform_managed"
            or connection.status != "connected" or connection.currency != "TON"
            or connection.customer_id != campaign.customer_id):
        return False
    related = connection.related_account
    if (not related or related.status != "provisioned"
            or related.customer_id != campaign.customer_id
            or not related.main_account_id or not related.remote_account_id
            or related.remote_account_id != connection.remote_account_id):
        return False
    try:
        quote = parse_managed_increase_quote(data)
        cap = int(getattr(settings, "GRAMADS_AUTO_BUDGET_MAX_IRR", 0))
        return 0 < quote.total <= cap
    except (ValueError, TypeError):
        return False


def authorize_queued_increase(campaign, op, actor):
    customer = getattr(actor, "customer_profile", None)
    payload = op.request_payload or {}
    metadata = op.result_payload or {}
    ad = op.advertisement
    if (not actor or not actor.is_authenticated or not actor.is_active or not customer
            or customer.is_suspended or customer.pk != campaign.customer_id
            or str(actor.pk) != metadata.get("actor_id") or metadata.get("dispatch") != MARKER
            or payload.get("automatic_execution") is not True or not payload.get("proposal_key")
            or payload.get("campaign_id") != str(campaign.pk)
            or payload.get("customer_id") != str(customer.pk)
            or payload.get("ad_id") != str(ad.pk)
            or ad.campaign_id != campaign.pk or payload.get("action") != op.action):
        raise PermissionDenied
    identity = binding(campaign, ad)
    if (not identity["ad_id"].isdigit() or len(identity["ad_id"]) > 20
            or identity["ad_account_id"] != identity["account_id"]
            or payload.get("consent_binding") != identity
            or not automatic_increase_allowed(campaign, op.action, payload)):
        raise ValueError("شرایط پیش‌فاکتور یا مجوز اجرای مالی برقرار نیست.")
    return identity


def validate_live_increase(campaign, ad, client, remote):
    identity = binding(campaign, ad)
    account = client.get_account()
    if (not isinstance(account, dict)
            or str(account.get("account_id") or "") != identity["account_id"]
            or account.get("currency") != "TON"
            or remote.get("currency") != "TON"
            or remote.get("status") not in {"active", "stopped", "on_hold"}):
        raise ValueError("حساب یا وضعیت تبلیغ از تلگرام تأیید نشد.")
    try:
        remaining = Decimal(str(remote["remaining_budget"]))
        if not remaining.is_finite() or remaining < 0:
            raise ValueError
    except (InvalidOperation, ValueError, KeyError, TypeError):
        raise ValueError("مانده تبلیغ معتبر نیست.") from None
    return identity


def _rows():
    return RemoteAdOperation.objects.filter(
        action=Action.INCREASE_BUDGET, result_payload__dispatch=MARKER,
    )


def _locked(operation_id):
    stub = _rows().select_related("advertisement").filter(pk=operation_id).first()
    if not stub:
        return None, None
    campaign = Campaign.objects.select_for_update().get(pk=stub.advertisement.campaign_id)
    op = _rows().select_for_update().filter(pk=operation_id).first()
    return campaign, op


def _transfer_valid(op, identity, transfer):
    if not transfer:
        return False
    evidence = transfer.response_payload or {}
    try:
        amount = Decimal(str(op.request_payload["amount_ton"]))
        return (str(transfer.operation_id) == str(op.pk)
                and str(transfer.connection_id) == identity["connection_id"]
                and transfer.direction == AccountFundingTransfer.Direction.MAIN_TO_RELATED
                and transfer.status == AccountFundingTransfer.Status.COMPLETED
                and transfer.currency == "TON" and transfer.amount == amount
                and bool(transfer.transaction_id)
                and not AccountFundingTransfer.objects.exclude(pk=transfer.pk).filter(transaction_id=transfer.transaction_id).exists()
                and evidence.get("status") == "completed" and evidence.get("currency") == "TON"
                and evidence.get("transaction_id") == transfer.transaction_id
                and evidence.get("main_account_id") == identity["main_id"]
                and evidence.get("related_account_id") == identity["account_id"]
                and Decimal(str(evidence.get("amount"))) == amount)
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return False


@transaction.atomic
def mark_ad_write_possible(operation_id, identity, transfer):
    campaign, op = _locked(operation_id)
    if (not op or op.status != Status.EXECUTING
            or binding(campaign, op.advertisement) != identity):
        raise ValueError("وضعیت اجرای مالی تغییر کرده است.")
    actor=get_user_model().objects.filter(pk=op.result_payload.get("actor_id"),is_active=True).first()
    authorize_queued_increase(campaign,op,actor)
    if has_financial_lock(campaign):
        raise ValueError("وضعیت مالی کمپین تغییر کرده است.")
    metadata = op.result_payload.get("financial") or {}
    persisted = AccountFundingTransfer.objects.select_for_update().filter(operation=op).first()
    if (metadata.get("stage") != "funding_possible" or metadata.get("binding") != identity
            or not transfer or not persisted or transfer.pk != persisted.pk
            or not _transfer_valid(op, identity, persisted)):
        raise ValueError("سند انتقال اعتبار قابل تأیید نیست.")
    op.result_payload = {**op.result_payload, "financial": {
        **metadata, "stage": "ad_write_possible", "ad_write_possible": True,
        "transfer_id": str(persisted.pk),
    }}
    op.save(update_fields=["result_payload", "updated_at"])


def _receipt_valid(op, identity, receipt):
    return (isinstance(receipt, dict) and str(receipt.get("ad_id")) == identity["ad_id"]
            and operation_matches_remote(op, receipt))


@transaction.atomic
def record_ad_receipt(operation_id, identity, response):
    campaign, op = _locked(operation_id)
    if not op or op.status != Status.EXECUTING or binding(campaign, op.advertisement) != identity:
        raise ValueError("هویت عملیات مالی تغییر کرده است.")
    metadata = op.result_payload.get("financial") or {}
    if (metadata.get("stage") != "ad_write_possible"
            or metadata.get("binding") != identity or not _receipt_valid(op, identity, response)):
        raise ValueError("رسید تغییر اعتبار از تلگرام قابل تأیید نیست.")
    receipt = {k: str(response[k]) for k in ("ad_id", "currency", "remaining_budget")}
    op.result_payload = {**op.result_payload, "financial": {
        **metadata, "stage": "ad_receipt_confirmed", "ad_receipt": receipt, "reads": 0,
    }}
    op.save(update_fields=["result_payload", "updated_at"])


def assert_settlement_evidence(campaign, op, ad):
    metadata = (op.result_payload or {}).get("financial") or {}
    identity = metadata.get("binding") or {}
    transfer = AccountFundingTransfer.objects.select_for_update().filter(operation=op).first()
    if (metadata.get("stage") != "ad_receipt_confirmed"
            or identity != binding(campaign, ad) or not transfer
            or str(transfer.pk) != metadata.get("transfer_id")
            or not _transfer_valid(op, identity, transfer)
            or not _receipt_valid(op, identity, metadata.get("ad_receipt"))):
        raise ValueError("مدارک تسویه مالی کامل نیست.")


def dispatch_pending(operation_id):
    from apps.finance.tasks import task_execute_automatic_budget
    key = "financial-dispatch:" + str(operation_id)
    try:
        if not cache.add(key, 1, timeout=60):
            return False
        try:
            task_execute_automatic_budget.apply_async(args=[str(operation_id)], retry=False)
            return True
        except Exception:
            cache.delete(key)
            raise
    except Exception:
        logger.warning("financial queue unavailable", extra={"operation_id": str(operation_id)})
        return False


def dispatch_after_commit(operation_id):
    transaction.on_commit(lambda: dispatch_pending(operation_id))


def dispatch_waiting():
    ids = list(_rows().filter(status=Status.PENDING).order_by("created_at").values_list("pk", flat=True)[:30])
    return sum(dispatch_pending(pk) for pk in ids)


def execute_queued(operation_id):
    op = _rows().filter(pk=operation_id, status=Status.PENDING).first()
    if not op:
        return False
    actor = get_user_model().objects.filter(pk=op.result_payload.get("actor_id"), is_active=True).first()
    try:
        if actor is None:
            raise PermissionDenied
        _execute_operation(op.pk, actor=actor, customer_budget=True)
        return True
    except (ValueError, PermissionDenied):
        # Only a request not yet claimed may be rejected by the dispatcher.
        with transaction.atomic():
            campaign, current = _locked(operation_id)
            if current and current.status == Status.PENDING:
                current.status = Status.REJECTED
                current.note = "شرایط اجرای خودکار یا اعتبار پیش‌فاکتور برقرار نیست؛ برداشت انجام نشد."
                current.save(update_fields=["status", "note", "updated_at"])
                _audit(current, actor, "budget_auto_rejected")
        return False
    except TelegramAdsError:
        return False
    except Exception:
        logger.exception("financial task interrupted", extra={"operation_id": str(operation_id)})
        return False


@transaction.atomic
def _fence(operation_id, cutoff):
    campaign, op = _locked(operation_id)
    if not op or op.status != Status.EXECUTING or op.updated_at > cutoff:
        return False
    metadata = op.result_payload.get("financial") or {}
    if metadata.get("stage") == "preparing":
        op.status = Status.REJECTED
        op.note = "پردازش قبل از رزرو و ارسال متوقف شد؛ مبلغی برداشت نشده است."
    else:
        op.status = Status.UNCERTAIN
        op.note = "پردازش مالی قطع شد؛ اجرای مجدد و آزادسازی خودکار ممنوع است."
        AccountFundingTransfer.objects.filter(operation=op, status=AccountFundingTransfer.Status.EXECUTING).update(
            status=AccountFundingTransfer.Status.UNCERTAIN, updated_at=timezone.now(),
        )
    op.save(update_fields=["status", "note", "updated_at"])
    _audit(op, None, "budget_auto_fenced")
    return True


def fence_stale():
    cutoff = timezone.now() - STALE_AFTER
    ids = list(_rows().filter(status=Status.EXECUTING, updated_at__lte=cutoff).order_by("updated_at").values_list("pk", flat=True)[:30])
    return sum(_fence(pk, cutoff) for pk in ids)


def reconcile_confirmed_receipt(operation_id, *, actor=None):
    """Read-only ad/account verification; settle only with durable transfer and write receipts."""
    from apps.telegram_ads.services.account_connections import campaign_client
    with transaction.atomic():
        campaign, op = _locked(operation_id)
        if (not op or op.status != Status.UNCERTAIN or has_financial_lock(campaign)
                or campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED, Campaign.Status.COMPLETED}):
            return False
        ad = op.advertisement
        metadata = op.result_payload.get("financial") or {}
        if (metadata.get("stage") != "ad_receipt_confirmed"
                or metadata.get("reads", 0) >= MAX_READS
                or op.updated_at > timezone.now() - READ_INTERVAL):
            return False
        assert_settlement_evidence(campaign, op, ad)
        identity = metadata["binding"]
        metadata = {**metadata, "reads": metadata.get("reads", 0) + 1}
        op.result_payload = {**op.result_payload, "financial": metadata}
        op.save(update_fields=["result_payload", "updated_at"])
        stamp = op.updated_at
    try:
        client = campaign_client(campaign)
        remote = _checked_remote(client, ad)
        if validate_live_increase(campaign, ad, client, remote) != identity or not operation_matches_remote(op, remote):
            return False
    except Exception:
        logger.warning("financial reconciliation read unavailable", extra={"operation_id": str(operation_id)})
        return False
    with transaction.atomic():
        campaign, current = _locked(operation_id)
        if (not current or current.status != Status.UNCERTAIN or current.updated_at != stamp
                or has_financial_lock(campaign)
                or campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED, Campaign.Status.COMPLETED}):
            return False
        ad = TelegramAdvertisement.objects.select_for_update().get(pk=current.advertisement_id)
        assert_settlement_evidence(campaign, current, ad)
        quote = parse_managed_increase_quote(current.request_payload, allow_expired=True)
        settle_managed_budget_increase(campaign.customer, current.pk, quote)
        _apply_remote_ad_payload(ad, remote)
        ad.detail_synced_at = timezone.now()
        ad.save(update_fields=["remote_status", "remote_status_raw", "placement", "promotion_url", "detail_synced_at", "updated_at"])
        _sync_campaign_from_remote(ad)
        current.status = Status.COMPLETED
        current.note = "انتقال اعتبار و تسویه کیف پول با مدارک ثبت‌شده تأیید شد."
        current.result_payload = {**current.result_payload, "confirmed": True, "reconciled_readonly": True}
        current.save(update_fields=["status", "note", "result_payload", "updated_at"])
        _audit(current, actor, "budget_auto_reconciled")
        notify_customer(campaign.customer, "نتیجه افزایش اعتبار تأیید شد",
                        current.get_action_display(), related_campaign_id=campaign.pk)
        return True


def reconcile_waiting():
    ids = list(_rows().filter(status=Status.UNCERTAIN,
        result_payload__financial__stage="ad_receipt_confirmed",
        result_payload__financial__reads__lt=MAX_READS,
        updated_at__lte=timezone.now() - READ_INTERVAL,
    ).order_by("updated_at").values_list("pk", flat=True)[:5])
    for pk in ids:
        try:
            if reconcile_confirmed_receipt(pk):
                return 1
        except Exception:
            logger.warning("financial settlement evidence incomplete", extra={"operation_id": str(pk)})
    return 0
