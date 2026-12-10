import logging

from celery import shared_task

from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.services.sync import sync_ad_statistics_for, sync_remote_advertisements_readonly

from apps.campaigns.models import TelegramAdvertisement

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def task_sync_remote_ads(self):
    try:
        return sync_remote_advertisements_readonly()
    except TelegramAdsError as exc:
        logger.warning("sync_remote_ads failed: %s", exc)
        raise self.retry(exc=exc)


@shared_task
def task_emit_budget_alerts():
    from apps.notifications.budget_alerts import send_budget_alerts
    return send_budget_alerts()


@shared_task
def task_sync_active_ad_stats():
    count = 0
    for ad in TelegramAdvertisement.objects.exclude(remote_ad_id="").select_related("campaign"):
        if ad.campaign.status in {"active", "awaiting_telegram", "paused"}:
            try:
                sync_ad_statistics_for(ad)
                count += 1
            except TelegramAdsError:
                continue
    return count


@shared_task(ignore_result=True)
def task_refresh_web_discovery_session():
    from apps.telegram_ads.services.telegram_ads_web import TelegramAdsWebClient, WebDiscoveryUnavailable

    try:
        TelegramAdsWebClient().refresh_session()
    except WebDiscoveryUnavailable as exc:
        logger.warning("Telegram Ads web session refresh unavailable: %s", exc)
        raise
    logger.info("Telegram Ads web session refreshed")


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True,
             soft_time_limit=660, time_limit=720)
def task_execute_customer_settings(operation_id):
    from django.contrib.auth import get_user_model
    from django.core.exceptions import PermissionDenied
    from django.db import transaction
    from apps.campaigns.models import RemoteAdOperation, Campaign
    from apps.telegram_ads.services.manage_ad import execute_customer_settings, SELF_SERVICE_ACTIONS, _audit
    from apps.telegram_ads.services.operation_queue import MARKER
    diagnostic = logging.getLogger("gramads.diagnostics")
    op = RemoteAdOperation.objects.filter(pk=operation_id, status=RemoteAdOperation.Status.PENDING,
                                         action__in=SELF_SERVICE_ACTIONS, result_payload__dispatch=MARKER).first()
    if not op:
        return
    actor = get_user_model().objects.filter(pk=op.result_payload.get("actor_id"), is_active=True).first()
    try:
        if actor is None:
            raise PermissionDenied
        execute_customer_settings(op.pk, actor=actor)
    except (ValueError, PermissionDenied):
        # Local guard failed before claim, or another delivery already claimed it.
        # Only still-pending rows may be rejected here.
        with transaction.atomic():
            Campaign.objects.select_for_update().get(pk=op.advertisement.campaign_id)
            current = RemoteAdOperation.objects.select_for_update().get(pk=op.pk)
            if current.status == RemoteAdOperation.Status.PENDING:
                current.status = RemoteAdOperation.Status.REJECTED
                current.note = "شرایط اجرای درخواست برقرار نیست؛ تغییری ارسال نشد."
                current.save(update_fields=["status","note","updated_at"])
                _audit(current, actor, "self_service_rejected")
    except TelegramAdsError:
        # The service determines pending/rejected/uncertain. Pending claim conflicts
        # are eligible for later delivery; uncertain results never are.
        diagnostic.warning("remote task failed", exc_info=True, extra={"event":"remote_task_failed","operation_id":str(operation_id)})
    except Exception:
        diagnostic.exception("remote task interrupted", extra={"event":"remote_task_interrupted","operation_id":str(operation_id)})
        # Do not reset EXECUTING: the write may already have reached Telegram.


@shared_task(ignore_result=True)
def task_dispatch_waiting_remote_settings():
    from apps.telegram_ads.services.operation_queue import dispatch_waiting
    return dispatch_waiting()


@shared_task(ignore_result=True)
def task_refresh_treasury_snapshot():
    from apps.operations.treasury_cache import refresh_treasury
    return refresh_treasury()


@shared_task(ignore_result=True, soft_time_limit=660, time_limit=720)
def task_refresh_customer_stats(customer_id, campaign_id=None, force=False):
    from apps.accounts.models import CustomerProfile
    from apps.campaigns.models import Campaign
    from apps.campaigns.live_data import refresh_customer_live_stats
    customer = CustomerProfile.objects.filter(pk=customer_id, is_suspended=False).first()
    if not customer:
        return
    campaign = None
    if campaign_id:
        campaign = Campaign.objects.filter(pk=campaign_id, customer=customer, customer_hidden_at__isnull=True).first()
        if not campaign:
            return
    return refresh_customer_live_stats(customer, campaign=campaign, force=force)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def task_recover_remote_settings():
    from apps.telegram_ads.services.operation_recovery import recover_remote_settings
    return recover_remote_settings()
