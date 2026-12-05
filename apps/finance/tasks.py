import logging

from celery import shared_task

from apps.finance.exceptions import NobitexAPIError, InvalidRateError
from apps.finance.services.ton_exchange_rate import fetch_live_snapshot

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def refresh_ton_exchange_rate(self):
    try:
        snap = fetch_live_snapshot(persist=True)
        return {
            "irr_per_ton": snap.irr_per_ton,
            "market": snap.market_symbol,
            "fetched_at": snap.fetched_at.isoformat(),
        }
    except (NobitexAPIError, InvalidRateError) as exc:
        logger.warning("refresh_ton_exchange_rate failed: %s", exc)
        raise


@shared_task
def task_settle_pending_allocations():
    """Reconcile only linked orders using the existing evidence-based settlement."""
    from apps.campaigns.models import Campaign
    from apps.finance.models import AdvertisingOrder
    from apps.finance.settlement import settle_confirmed_allocation

    candidates = Campaign.objects.filter(
        status=Campaign.Status.AWAITING_TELEGRAM,
        pk__in=AdvertisingOrder.objects.filter(
            status=AdvertisingOrder.Status.SUBMITTING,
        ).values("campaign_id"),
    ).exclude(remote_ads__remote_ad_id="").distinct().order_by("updated_at", "pk")
    result = {"settled": 0, "deferred": 0}
    for campaign_id in candidates.values_list("pk", flat=True).iterator():
        try:
            settle_confirmed_allocation(campaign_id, actor=None)
            result["settled"] += 1
        except Exception as exc:
            result["deferred"] += 1
            logger.warning("Allocation settlement deferred campaign=%s error=%s",
                           campaign_id, type(exc).__name__)
    return result
