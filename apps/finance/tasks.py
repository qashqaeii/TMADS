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


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True,
             soft_time_limit=660, time_limit=720)
def task_execute_automatic_budget(operation_id):
    from apps.finance.automatic_budget import execute_queued
    from apps.finance.native_budget import rows, execute_queued as execute_native
    if rows().filter(pk=operation_id).exists():
        return execute_native(operation_id)
    return execute_queued(operation_id)


@shared_task(ignore_result=True)
def task_dispatch_automatic_budgets():
    from apps.finance.automatic_budget import dispatch_waiting, fence_stale
    from apps.finance import native_budget
    fence_stale()
    native_budget.fence_stale()
    return dispatch_waiting()+native_budget.dispatch_waiting()


@shared_task(ignore_result=True, soft_time_limit=100, time_limit=120)
def task_reconcile_automatic_budgets():
    from apps.finance.automatic_budget import reconcile_waiting
    from apps.finance.native_budget import reconcile_waiting as reconcile_native
    return reconcile_waiting()+reconcile_native()


@shared_task(ignore_result=True, soft_time_limit=45, time_limit=60)
def task_recover_zibal_payments():
    from apps.finance.payment_recovery import process_next
    return process_next()
