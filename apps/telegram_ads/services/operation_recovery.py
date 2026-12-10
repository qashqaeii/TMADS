"""Conservative recovery of queued settings; never replay a remote mutation.

The write barrier is persisted before I/O. Only bounded Celery jobs (prefork
worker, 720s hard limit) use it. A generous stale window allows timeouts and
shutdowns to settle. Legacy rows without a barrier require an operator.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.notifications.services import notify_customer
from apps.telegram_ads.models import TelegramAdsPlatformCredential
from .manage_ad import (
    Action, Status, SELF_SERVICE_ACTIONS, EXISTING_REMOTE_STATES,
    _audit, _checked_remote, campaign_client, operation_matches_remote,
)
from .sync import has_financial_lock, _apply_remote_ad_payload, _sync_campaign_from_remote

logger = logging.getLogger("gramads.diagnostics")
MARKER = "self_service_v1"
STALE_AFTER = timedelta(minutes=30)
READ_INTERVAL = timedelta(minutes=5)
MAX_ATTEMPTS = 5


def account_binding(campaign, remote_ad_id):
    connection = campaign.telegram_connection
    if connection:
        account = connection.remote_account_id
    else:
        account = TelegramAdsPlatformCredential.objects.filter(
            slot="primary", is_active=True,
        ).values_list("remote_account_id", flat=True).first()
    return {
        "connection_id": str(campaign.telegram_connection_id or ""),
        "account_id": str(account or ""),
        "ad_id": str(remote_ad_id),
    }


def _queued():
    return RemoteAdOperation.objects.filter(
        action__in=SELF_SERVICE_ACTIONS, result_payload__dispatch=MARKER,
    )


def _locked(operation_id):
    """Lock in the same order as the execution service."""
    stub = _queued().select_related("advertisement").filter(pk=operation_id).first()
    if stub is None:
        return None, None
    campaign = Campaign.objects.select_for_update().get(pk=stub.advertisement.campaign_id)
    op = _queued().select_for_update().filter(pk=operation_id).first()
    return campaign, op


@transaction.atomic
def fence_stale(operation_id, *, cutoff):
    campaign, op = _locked(operation_id)
    if op is None or op.status != Status.EXECUTING or op.updated_at > cutoff:
        return False
    recovery = (op.result_payload or {}).get("recovery") or {}
    stage = recovery.get("stage")
    if stage == "preparing":
        # No write barrier was reached. Reject rather than requeue; a delayed
        # original worker will fail its final EXECUTING status check.
        op.status = Status.REJECTED
        op.note = "پردازش پیش از ارسال متوقف شد؛ هیچ تغییر تبلیغی ارسال نشده است."
    elif stage == "write_possible":
        op.status = Status.UNCERTAIN
        op.note = "پردازش قطع شد؛ نتیجه از تلگرام استعلام می‌شود و ارسال مجدد ممنوع است."
    else:
        # No proof of the execution stage for rows created by older releases.
        return False
    op.save(update_fields=["status", "note", "updated_at"])
    _audit(op, None, "recovery_fenced")
    return True


def _matches(op, remote):
    # Automatic reconciliation is stricter than the operator's legacy match:
    # on_hold/stopped alone do not prove an explicit pause.
    if str(remote.get("status") or "").lower() not in EXISTING_REMOTE_STATES:
        return False
    if op.action == Action.PAUSE and remote.get("is_paused") is not True:
        return False
    if op.action == Action.RESUME and remote.get("is_paused") is not False:
        return False
    return operation_matches_remote(op, remote)


def reconcile_queued(operation_id, *, cutoff):
    with transaction.atomic():
        campaign, op = _locked(operation_id)
        if op is None or op.status != Status.UNCERTAIN or op.updated_at > cutoff:
            return None
        recovery = (op.result_payload or {}).get("recovery") or {}
        binding = recovery.get("binding") or {}
        attempts = recovery.get("attempts", 0)
        if recovery.get("stage") != "write_possible" or attempts >= MAX_ATTEMPTS:
            return None
        # Never guess the account for environment-only legacy credentials.
        if (not binding.get("account_id") or not binding.get("ad_id", "").isdigit()
                or len(binding["ad_id"]) > 20):
            return None
        if (has_financial_lock(campaign) or campaign.status in {
                Campaign.Status.CANCELLED, Campaign.Status.FAILED, Campaign.Status.DRAFT,
            } or account_binding(campaign, op.advertisement.remote_ad_id) != binding):
            op.note = "تطبیق به دلیل وضعیت مالی یا تغییر اتصال فعلاً ممکن نیست؛ بررسی مدیر لازم است."
            op.save(update_fields=["note", "updated_at"])
            return None
        attempts += 1
        recovery = {**recovery, "attempts": attempts}
        op.result_payload = {**op.result_payload, "recovery": recovery}
        op.save(update_fields=["result_payload", "updated_at"])
        attempt_stamp = op.updated_at
    # No database lock is held during either external read.
    try:
        client = campaign_client(campaign)
        account = client.get_account()
        if not isinstance(account, dict) or str(account.get("account_id") or "") != binding["account_id"]:
            raise ValueError("account identity mismatch")
        remote = _checked_remote(client, op.advertisement)
        matched = _matches(op, remote)
    except Exception:
        logger.warning("remote recovery read failed", extra={
            "event": "remote_recovery_read_failed", "operation_id": str(operation_id),
        })
        matched = False
    with transaction.atomic():
        campaign, current = _locked(operation_id)
        if (current is None or current.status != Status.UNCERTAIN
                or current.updated_at != attempt_stamp or current.result_payload != op.result_payload):
            return False
        ad = TelegramAdvertisement.objects.select_for_update().get(pk=current.advertisement_id)
        if (has_financial_lock(campaign)
                or campaign.status in {Campaign.Status.CANCELLED, Campaign.Status.FAILED, Campaign.Status.DRAFT}
                or account_binding(campaign, ad.remote_ad_id) != binding):
            return False
        if not matched:
            current.note = (
                "نتیجه قطعی نشد؛ بررسی مدیر لازم است. ارسال مجدد ممنوع است."
                if attempts >= MAX_ATTEMPTS else
                "نتیجه هنوز تأیید نشده؛ استعلام دوباره انجام می‌شود."
            )
            current.save(update_fields=["note", "updated_at"])
            _audit(current, None, "recovery_read_unconfirmed")
            return False
        _apply_remote_ad_payload(ad, remote)
        ad.detail_synced_at = timezone.now()
        ad.save(update_fields=["remote_status", "remote_status_raw", "placement", "promotion_url", "detail_synced_at", "updated_at"])
        _sync_campaign_from_remote(ad)
        current.status = Status.COMPLETED
        current.note = "نتیجه با استعلام خودکار از تلگرام تأیید شد."
        current.result_payload = {
            **current.result_payload, "ad_id": ad.remote_ad_id,
            "status": remote.get("status"), "confirmed": True,
            "reconciled_readonly": True, "recovered_automatically": True,
        }
        current.save(update_fields=["status", "note", "result_payload", "updated_at"])
        _audit(current, None, "recovery_confirmed")
        notify_customer(campaign.customer, "نتیجه درخواست تبلیغ تأیید شد",
                        current.get_action_display(), related_campaign_id=campaign.pk)
        return True


def recover_remote_settings():
    now = timezone.now()
    stale = now - STALE_AFTER
    cutoff = now - READ_INTERVAL
    stale_ids = list(_queued().filter(
        status=Status.EXECUTING, updated_at__lte=stale,
        result_payload__recovery__stage__in=["preparing", "write_possible"],
    ).order_by("updated_at").values_list("pk", flat=True)[:50])
    fenced = sum(fence_stale(pk, cutoff=stale) for pk in stale_ids)
    # Limit external work to one operation per beat tick (two reads).
    candidates = _queued().filter(
        status=Status.UNCERTAIN, updated_at__lte=cutoff,
        result_payload__recovery__stage="write_possible",
        result_payload__recovery__attempts__lt=MAX_ATTEMPTS,
    ).exclude(result_payload__recovery__binding__account_id="")
    # Ineligible rows (identity changes/financial lock) do not consume the read
    # budget. Rotate past them by considering a bounded set.
    confirmed = 0
    for pk in candidates.order_by("updated_at").values_list("pk", flat=True)[:10]:
        result = reconcile_queued(pk, cutoff=cutoff)
        if result is not None:
            confirmed = int(result)
            # One candidate can perform at most two API reads. Never send a write.
            break
    return {"fenced": fenced, "confirmed": confirmed}
