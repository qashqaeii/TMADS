"""Durable self-service dispatch backed by existing operation rows.

Only explicitly queued pending requests are eligible for delivery. Celery
redelivery cannot claim an executing/completed operation. No automatic replay
of a possibly transmitted mutation.
"""
import logging
from django.db import transaction
from django.core.cache import cache
from apps.campaigns.models import RemoteAdOperation
from .manage_ad import SELF_SERVICE_ACTIONS

logger = logging.getLogger("gramads.diagnostics")
MARKER = "self_service_v1"


def dispatch_pending(operation_id):
    from apps.telegram_ads.tasks import task_execute_customer_settings
    # Short-lived deduplication reduces repeated broker messages, not a correctness lock.
    key = "remote-dispatch:" + str(operation_id)
    try:
        if not cache.add(key, "queued", timeout=60):
            return False
    except Exception:
        logger.exception("dispatch cache unavailable", extra={"event":"remote_dispatch_cache_failed","operation_id":str(operation_id)})
        return False
    try:
        task_execute_customer_settings.apply_async(args=[str(operation_id)], retry=False)
        return True
    except Exception:
        logger.exception("dispatch unavailable", extra={"event":"remote_dispatch_failed","operation_id":str(operation_id)})
        try:
            cache.delete(key)
        except Exception:
            pass
        return False


def dispatch_after_commit(operation_id):
    transaction.on_commit(lambda: dispatch_pending(operation_id))


def dispatch_waiting():
    # Bound scan work per beat tick. A failed broker publish leaves the durable row pending.
    ids = list(RemoteAdOperation.objects.filter(
        status=RemoteAdOperation.Status.PENDING,
        action__in=SELF_SERVICE_ACTIONS,
        result_payload__dispatch=MARKER,
    ).order_by("created_at").values_list("pk", flat=True)[:50])
    return sum(dispatch_pending(pk) for pk in ids)
