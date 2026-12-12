"""Bounded maintenance: diagnostics, deduplicated incidents, read-only recovery.

Financial state transitions remain exclusively in the existing domain engines.
No service restart, queue purge, provider mutation or financial record deletion.
"""
import logging
import os
import shutil
import stat
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.utils import timezone

from .maintenance_telemetry import markers

logger = logging.getLogger("gramads.diagnostics")
KEY = "ops:maintenance:report:v1"
RUN_KEY = "ops:maintenance:run:v1"
INCIDENT_PREFIX = "ops:maintenance:incident:v1:"
RECOVERY_KEY = "ops:maintenance:read-only-kick:v1"
CLEANUP_KEY = "ops:maintenance:session-cleanup:v1"
TTL = 24 * 3600
MAX_AGE = 600
QUEUE_WARNING = 30
TREASURY_TASK = "apps.telegram_ads.tasks.task_refresh_treasury_snapshot"
WEB_TASK = "apps.telegram_ads.tasks.task_refresh_web_discovery_session"
MAINTENANCE_TASK = "apps.operations.tasks.task_autonomous_maintenance"
# The existing monetary tasks can legitimately run up to 12 minutes.
LONG_TASKS = {
    "apps.operations.tasks.task_process_autonomous_campaign",
    "apps.telegram_ads.tasks.task_recover_remote_settings",
    "apps.operations.tasks.task_process_direct_campaign",
    "apps.operations.tasks.task_recover_rejected_ad_text",
    "apps.telegram_ads.tasks.task_auto_provision_account",
    "apps.finance.tasks.task_settle_pending_allocations",
    "apps.finance.tasks.task_reconcile_funding_transfers",
}


def enabled():
    return bool(getattr(settings, "GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED", False))


def cleanup_enabled():
    return bool(getattr(settings, "GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED", False))


def shared_cache():
    return "redis" in settings.CACHES["default"]["BACKEND"].lower()


def age_seconds(value, now):
    try:
        age = (now - value).total_seconds()
        return int(age) if age >= 0 else None
    except (TypeError, AttributeError, OverflowError):
        return None


def read(*, now=None):
    now = now or timezone.now()
    try:
        value = cache.get(KEY)
        if isinstance(value, dict):
            age = age_seconds(value.get("collected_at"), now)
            if age is not None and age <= MAX_AGE:
                return {**value, "fresh": True}
    except Exception:
        pass
    return {"fresh": False, "enabled": enabled(), "cleanup_enabled": cleanup_enabled(),
            "incidents": [], "status": "unknown"}


def broker_probe():
    """Read only the known default Redis queue and priority lists, never scan keys."""
    url = settings.CELERY_BROKER_URL
    if urlsplit(url).scheme not in ("redis", "rediss"):
        return {"reachable": None, "ready": None, "scope": "unsupported"}
    client = None
    try:
        from redis import Redis
        client = Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2,
                                retry_on_timeout=False)
        if not client.ping():
            return {"reachable": False, "ready": None, "scope": "default_queue"}
        options = getattr(settings, "CELERY_BROKER_TRANSPORT_OPTIONS", {})
        # Do not guess custom queue namespace/priority encoding.
        if (options.get("global_keyprefix") or options.get("priority_steps")
                or options.get("sep") or getattr(settings, "CELERY_TASK_QUEUES", None)):
            return {"reachable": True, "ready": None, "scope": "custom_queue"}
        queue = getattr(settings, "CELERY_TASK_DEFAULT_QUEUE", "celery")
        with client.pipeline(transaction=False) as pipe:
            for priority in (0, 3, 6, 9):
                pipe.llen(queue if priority == 0 else queue + "\x06\x16" + str(priority))
            ready = sum(pipe.execute())
        return {"reachable": True, "ready": ready, "scope": "default_queue"}
    except Exception:
        return {"reachable": False, "ready": None, "scope": "default_queue"}
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def db_probe():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return cursor.fetchone()[0] == 1
    except Exception:
        return False


def cache_probe():
    try:
        cache.get(KEY)
        return True
    except Exception:
        return False


def disk_probe():
    try:
        disk = shutil.disk_usage(settings.BASE_DIR)
        return {"free_percent": round(100 * disk.free / disk.total, 1),
                "free_mib": disk.free // (1024 * 1024)}
    except (OSError, ZeroDivisionError):
        return {"free_percent": None, "free_mib": None}


def session_probe(now):
    """Only stat the private web-session file. No read of cookies, hashes or tokens."""
    from apps.telegram_ads.services.telegram_ads_web import _path
    try:
        info = _path().lstat()
        if not stat.S_ISREG(info.st_mode):
            return {"status": "invalid_file", "age_seconds": None}
        age = now.timestamp() - info.st_mtime
        if age < 0:
            return {"status": "unknown", "age_seconds": None}
        private = not bool(info.st_mode & 0o077) if os.name != "nt" else None
        return {"status": "stale" if age > 900 else "recent_file",
                "age_seconds": int(age), "private_permissions": private}
    except FileNotFoundError:
        return {"status": "missing", "age_seconds": None}
    except OSError:
        return {"status": "unknown", "age_seconds": None}


def _task_status(name, interval, row, marker, now):
    start = marker.get("start") or {}
    finish = marker.get("finish") or {}
    elapsed = age_seconds(start.get("at"), now)
    ended = age_seconds(finish.get("at"), now)
    success = age_seconds(marker.get("success"), now)
    limit = max(900 if name in LONG_TASKS else 300, int(interval) * 3)
    if row is None:
        status = "missing_schedule"
    elif not row["enabled"]:
        status = "disabled"
    elif start.get("id") and (start.get("id") != finish.get("id") or
                              (ended is not None and elapsed is not None and ended > elapsed)):
        status = "stuck" if elapsed is not None and elapsed > limit else "running"
    elif ended is None:
        status = "unobserved"
    elif ended > limit:
        status = "late"
    else:
        status = finish.get("status", "unknown")
    return {"status": status, "interval_seconds": int(interval),
            "unobserved_warning_after_seconds": max(900, int(interval) + 300),
            "last_start_age": elapsed, "last_finish_age": ended,
            "last_success_age": success, "last_outcome": finish.get("status"),
            "schedule_enabled": bool(row and row["enabled"]),
            "last_dispatch_age": age_seconds(row.get("last_run_at"), now) if row else None}


def task_report(now):
    from django_celery_beat.models import PeriodicTask
    config = settings.CELERY_BEAT_SCHEDULE
    rows = {row["name"]: row for row in PeriodicTask.objects.filter(name__in=config).values(
        "name", "task", "enabled", "last_run_at")}
    data = markers([entry["task"] for entry in config.values()])
    return {
        label: _task_status(entry["task"], entry["schedule"],
                            rows.get(label) if rows.get(label, {}).get("task") == entry["task"] else None,
                            data.get(entry["task"], {}), now)
        for label, entry in config.items() if entry["task"] != MAINTENANCE_TASK
    }


def _incidents(report):
    """Stable keys are deduplicated; no customer IDs or raw errors are included."""
    result = []
    def add(key, severity="attention"):
        result.append({"key": key, "severity": severity})

    if not report["database_ok"]:
        add("database_unavailable", "critical")
    if not report["cache_ok"]:
        add("cache_unavailable", "critical")
    elif not report["shared_cache"]:
        add("cache_not_shared")
    broker = report["broker"]
    if broker["reachable"] is not True:
        add("broker_unavailable" if broker["reachable"] is False else "broker_unknown", "critical")
    elif broker["ready"] is None:
        add("broker_depth_unknown")
    elif broker["ready"] >= QUEUE_WARNING:
        add("broker_backlog")
    if not report["health_heartbeat_fresh"]:
        add("worker_heartbeat_stale", "critical")
    if not report["health_snapshot_fresh"]:
        add("health_snapshot_stale")
    disk = report["disk"]
    if disk["free_percent"] is None:
        add("disk_unknown")
    elif disk["free_percent"] < 10 or disk["free_mib"] < 1024:
        add("disk_low", "critical" if disk["free_percent"] < 5 or disk["free_mib"] < 512 else "attention")
    for key, values in report["schedule"].items():
        if values:
            add("schedule_" + key)
    for label, task in report["tasks"].items():
        status = task["status"]
        if status in ("stuck", "late", "failed", "retry"):
            add("task:" + label, "critical" if status == "stuck" else "attention")
        elif (status == "unobserved" and task["last_dispatch_age"] is not None
              and task["last_dispatch_age"] > task["unobserved_warning_after_seconds"]):
            add("task:" + label)
    session = report["web_session"]
    if session["status"] in ("stale", "missing", "invalid_file") and report["tasks"].get(
            "refresh-telegram-ads-web-session", {}).get("schedule_enabled"):
        add("web_session_" + session["status"])
    if session.get("private_permissions") is False:
        add("web_session_permissions", "critical")
    health = report["domain"]
    if health.get("treasury_stale"):
        add("treasury_snapshot_stale")
    if health.get("market_rate_stale"):
        add("market_rate_stale")
    if health.get("telegram_api_failed", 0):
        add("telegram_api_errors")
    if health.get("financial_uncertain", 0):
        add("financial_reconciliation_required", "critical")
    if health.get("stuck_operations", 0):
        add("domain_operations_stuck")
    if health.get("sync_stale", 0):
        add("advertisement_sync_stale")
    return result


def collect(*, now=None):
    """Independent local infrastructure probes; no third-party provider calls."""
    from .system_health import read as read_health
    from .integrity_checks import periodic_task_flags
    from apps.operations.treasury_cache import read_treasury
    from apps.finance.services.ton_exchange_rate import get_cached_snapshot, resolve_manual_snapshot
    now = now or timezone.now()
    database_ok = db_probe()
    cache_ok = cache_probe()
    health = read_health(now=now)
    schedule, tasks = {}, {}
    if database_ok:
        try:
            schedule = periodic_task_flags()
            if cache_ok:
                tasks = task_report(now)
        except Exception:
            schedule = {"inspection_failed": ["unknown"]}
    domain = {}
    if health["fresh"]:
        s = health["snapshot"]
        domain = {
            "telegram_api_failed": s["api"]["failed"],
            "financial_uncertain": (s["funding"]["uncertain"] + s["funding"]["executing_old"]
                                    + s["wallet_flags"] + s["payment_flags"] + s["ops"]["uncertain"]),
            "stuck_operations": (s["ops"]["executing_old"] + s["ops"]["queued_old"]
                                 + s["auto_submission"]["stale"] + s["auto_accounts"]["stale"]
                                 + s.get("direct_submission", {}).get("stale", 0)),
            "sync_stale": s["sync"]["detail_stale"] + s["sync"]["stats_stale"],
        }
    if database_ok and cache_ok:
        try:
            treasury = read_treasury()
            domain["treasury_stale"] = not treasury.get("ok") or bool(treasury.get("stale"))
            rate = resolve_manual_snapshot() or get_cached_snapshot(allow_stale=False)
            domain["market_rate_stale"] = not rate or not rate.is_fresh
        except Exception:
            domain["read_failed"] = True
    report = {
        "collected_at": now, "enabled": enabled(), "cleanup_enabled": cleanup_enabled(),
        "database_ok": database_ok, "cache_ok": cache_ok, "shared_cache": shared_cache(),
        "broker": broker_probe(), "disk": disk_probe(),
        "health_heartbeat_fresh": health["heartbeat_fresh"],
        "health_snapshot_fresh": health["fresh"], "tasks": tasks, "schedule": schedule,
        "web_session": session_probe(now), "domain": domain,
    }
    report["incidents"] = _incidents(report)
    if domain.get("read_failed"):
        report["incidents"].append({"key": "domain_probe_failed", "severity": "attention"})
    report["status"] = ("critical" if any(i["severity"] == "critical" for i in report["incidents"])
                        else "attention" if report["incidents"] else
                        "unknown" if any(t["status"] == "unobserved" for t in tasks.values()) else "healthy")
    return report


def _audit(action, **state):
    from apps.core.models import AuditLog
    AuditLog.objects.create(action="maintenance." + action, entity_type="system",
                            new_state=state)


def _safe_to_recover(report):
    return (enabled() and report["database_ok"] and report["cache_ok"] and report["shared_cache"]
            and report["health_heartbeat_fresh"] and report["health_snapshot_fresh"]
            and report["broker"]["reachable"] is True and report["broker"]["ready"] is not None
            and report["broker"]["ready"] < 5 and not any(report["schedule"].values())
            and not any(i["severity"] == "critical" for i in report["incidents"]))


def recover_treasury(report):
    """At most one read-only kick per 15 minutes, only for a missed schedule.

    A recent failure is left to normal backoff/scheduled refresh; do not amplify
    provider errors or dispatch duplicate business tasks.
    """
    if not _safe_to_recover(report) or not report["domain"].get("treasury_stale"):
        return "skipped"
    task = report["tasks"].get("refresh-treasury-snapshot", {})
    if (not task.get("schedule_enabled") or task.get("status") != "late"
            or task.get("last_outcome") != "ok"):
        return "skipped"
    if task.get("last_dispatch_age") is None or task["last_dispatch_age"] < 300:
        return "skipped"
    if not cache.add(RECOVERY_KEY, True, timeout=900):
        return "cooldown"
    from apps.telegram_ads.tasks import task_refresh_treasury_snapshot
    # Write intent first; a failed publish is not reported as a repair.
    _audit("treasury_refresh_requested", reason="missed_read_only_refresh")
    try:
        task_refresh_treasury_snapshot.apply_async(expires=60, retry=False)
    except Exception:
        _audit("treasury_refresh_publish_failed")
        return "publish_failed"
    _audit("treasury_refresh_queued")
    return "queued"


def recover_web_session(report):
    """Only missed verified-session maintenance; never retry known rejection."""
    if not _safe_to_recover(report):
        return "skipped"
    session = report["web_session"]
    if session.get("status") != "stale" or session.get("private_permissions") is not True:
        return "skipped"
    task = report["tasks"].get("refresh-telegram-ads-web-session", {})
    if (not task.get("schedule_enabled") or task.get("status") != "late"
            or task.get("last_outcome") != "ok"
            or task.get("last_dispatch_age") is None or task["last_dispatch_age"] < 900):
        return "skipped"
    if not cache.add(RECOVERY_KEY, True, timeout=900):
        return "cooldown"
    from apps.telegram_ads.tasks import task_refresh_web_discovery_session
    _audit("web_session_refresh_requested", reason="missed_read_only_refresh")
    try:
        task_refresh_web_discovery_session.apply_async(expires=120, retry=False)
    except Exception:
        _audit("web_session_refresh_publish_failed")
        return "publish_failed"
    _audit("web_session_refresh_queued")
    return "queued"


def clean_expired_sessions(report, *, now):
    """Remove only Django DB sessions expired at least seven days, max 200/day."""
    if not cleanup_enabled() or not _safe_to_recover(report):
        return 0
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        return 0
    if not cache.add(CLEANUP_KEY, True, timeout=86400):
        return 0
    from django.contrib.sessions.models import Session
    from django.db import transaction
    cutoff = now - timedelta(days=7)
    with transaction.atomic():
        keys = list(Session.objects.filter(expire_date__lt=cutoff).order_by(
            "expire_date", "session_key").values_list("session_key", flat=True)[:200])
        count, _ = Session.objects.filter(session_key__in=keys, expire_date__lt=cutoff).delete()
        _audit("expired_sessions_cleaned", deleted=count)
    return count


def _announce(report):
    # Per-incident cooldown; no repeated warning flood or error payloads.
    for item in report["incidents"]:
        key = INCIDENT_PREFIX + item["key"]
        if cache.add(key, True, timeout=TTL):
            logger.warning("maintenance incident", extra={"event": "maintenance_incident",
                           "stage": item["severity"] + ":" + item["key"]})


def run():
    """Periodic worker; never run corrective actions without shared Redis."""
    try:
        if not cache.add(RUN_KEY, True, timeout=120):
            return True
        report = collect()
        _announce(report)
        treasury_action = recover_treasury(report)
        actions = {"treasury_refresh": treasury_action,
                   "web_session_refresh": recover_web_session(report) if treasury_action == "skipped" else "skipped",
                   "expired_sessions_deleted": clean_expired_sessions(report, now=report["collected_at"])}
        report["actions"] = actions
        cache.set(KEY, report, timeout=TTL)
        return True
    except Exception:
        # Never log raw broker URLs or provider response bodies.
        logger.warning("maintenance cycle failed", extra={"event": "maintenance_cycle_failed"})
        return False
