"""Small, allowlisted Celery execution markers; never store arguments or exceptions."""
from celery.signals import task_prerun, task_postrun
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

PREFIX = "ops:maintenance:task:v1:"
TTL = 48 * 3600
FALSE_IS_FAILURE = {
    "apps.operations.tasks.task_refresh_system_health",
    "apps.telegram_ads.tasks.task_refresh_treasury_snapshot",
    "apps.telegram_ads.tasks.task_refresh_web_discovery_session",
    "apps.operations.tasks.task_autonomous_maintenance",
}


def scheduled():
    return {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}


def key(name, kind):
    return PREFIX + name + ":" + kind


@task_prerun.connect(weak=False)
def record_start(sender=None, task_id=None, **kwargs):
    name = getattr(sender, "name", "")
    if name not in scheduled() or not task_id:
        return
    try:
        cache.set(key(name, "start"), {"at": timezone.now(), "id": str(task_id)}, TTL)
    except Exception:
        # Observability is never a prerequisite for a business task.
        pass


@task_postrun.connect(weak=False)
def record_finish(sender=None, task_id=None, state=None, retval=None, **kwargs):
    name = getattr(sender, "name", "")
    if name not in scheduled() or not task_id:
        return
    try:
        status = ("ok" if state == "SUCCESS" else "retry" if state == "RETRY" else "failed")
        if status == "ok" and retval is False and name in FALSE_IS_FAILURE:
            status = "failed"
        stamp = timezone.now()
        cache.set(key(name, "finish"), {"at": stamp, "id": str(task_id), "status": status}, TTL)
        if status == "ok":
            cache.set(key(name, "success"), stamp, TTL)
    except Exception:
        pass


def markers(names):
    keys = [key(name, kind) for name in names for kind in ("start", "finish", "success")]
    values = cache.get_many(keys)
    return {name: {kind: values.get(key(name, kind)) for kind in ("start", "finish", "success")}
            for name in names}
