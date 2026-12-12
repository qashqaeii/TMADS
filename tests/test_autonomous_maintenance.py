from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.operations import maintenance as m
from apps.operations import maintenance_telemetry as telemetry


@pytest.fixture(autouse=True)
def isolate_maintenance_cache():
    cache.clear()
    yield
    cache.clear()


def ready_report(now):
    return {
        "collected_at": now, "database_ok": True, "cache_ok": True, "shared_cache": True,
        "health_heartbeat_fresh": True, "health_snapshot_fresh": True,
        "broker": {"reachable": True, "ready": 0}, "schedule": {}, "incidents": [],
        "domain": {"treasury_stale": True},
        "web_session": {"status": "stale", "private_permissions": True},
        "tasks": {
            "refresh-treasury-snapshot": {"schedule_enabled": True, "status": "late",
                "last_outcome": "ok", "last_dispatch_age": 500},
            "refresh-telegram-ads-web-session": {"schedule_enabled": True, "status": "late",
                "last_outcome": "ok", "last_dispatch_age": 1000},
        },
    }


def test_telemetry_allowlist_and_false_result(settings):
    settings.CELERY_BEAT_SCHEDULE = {"test": {"task": m.TREASURY_TASK, "schedule": 60}}
    sender = SimpleNamespace(name=m.TREASURY_TASK)
    telemetry.record_start(sender=sender, task_id="one", args=["secret"])
    telemetry.record_finish(sender=sender, task_id="one", state="SUCCESS", retval=False)
    result = telemetry.markers([m.TREASURY_TASK])[m.TREASURY_TASK]
    assert result["finish"]["status"] == "failed"
    assert result["success"] is None
    telemetry.record_finish(sender=sender, task_id="two", state="SUCCESS", retval=True)
    result = telemetry.markers([m.TREASURY_TASK])[m.TREASURY_TASK]
    assert result["finish"]["status"] == "ok"
    assert result["success"] is not None
    telemetry.record_start(sender=SimpleNamespace(name="unlisted"), task_id="three")
    assert cache.get(telemetry.key("unlisted", "start")) is None
    assert "secret" not in str(result)


def test_task_lateness_and_stale_running():
    now = timezone.now()
    row = {"enabled": True, "last_run_at": now}
    data = {"start": {"id": "old", "at": now-timedelta(seconds=400)},
            "finish": {"id": "old", "at": now-timedelta(seconds=390), "status": "ok"}}
    assert m._task_status(m.TREASURY_TASK, 60, row, data, now)["status"] == "late"
    data["finish"]["id"] = "different"
    assert m._task_status(m.TREASURY_TASK, 60, row, data, now)["status"] == "stuck"
    assert m._task_status(m.TREASURY_TASK, 60, {**row, "enabled": False}, data, now)["status"] == "disabled"
    assert m._task_status(m.TREASURY_TASK, 60, None, {}, now)["status"] == "missing_schedule"


def test_long_monetary_task_not_prematurely_stuck():
    now = timezone.now()
    marker = {"start": {"id": "one", "at": now-timedelta(minutes=8)}}
    assert m._task_status("apps.operations.tasks.task_process_autonomous_campaign", 60,
                          {"enabled": True, "last_run_at": now}, marker, now)["status"] == "running"


def test_report_stale_or_future_is_unknown():
    now = timezone.now()
    for stamp in (now-timedelta(minutes=11), now+timedelta(seconds=2)):
        cache.set(m.KEY, {"collected_at": stamp, "status": "healthy"})
        assert m.read(now=now)["fresh"] is False
    cache.set(m.KEY, {"collected_at": now, "status": "healthy"})
    assert m.read(now=now)["fresh"] is True


def test_session_probe_only_metadata(tmp_path, monkeypatch):
    path = tmp_path / "private.session"
    path.write_text("secret-cookie-and-hash")
    path.chmod(0o600)
    monkeypatch.setattr("apps.telegram_ads.services.telegram_ads_web._path", lambda: path)
    result = m.session_probe(timezone.now()+timedelta(seconds=1))
    assert result["status"] == "recent_file"
    assert "secret" not in str(result)
    link = tmp_path / "link.session"
    link.symlink_to(path)
    monkeypatch.setattr("apps.telegram_ads.services.telegram_ads_web._path", lambda: link)
    assert m.session_probe(timezone.now())["status"] == "invalid_file"


def test_recovery_off_by_default(settings):
    settings.GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED = False
    report = ready_report(timezone.now())
    with patch("apps.telegram_ads.tasks.task_refresh_treasury_snapshot.apply_async") as publish:
        assert m.recover_treasury(report) == "skipped"
        publish.assert_not_called()


@pytest.mark.django_db
def test_read_only_recovery_shared_cooldown(settings):
    settings.GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED = True
    report = ready_report(timezone.now())
    with patch("apps.telegram_ads.tasks.task_refresh_treasury_snapshot.apply_async") as treasury, \
         patch("apps.telegram_ads.tasks.task_refresh_web_discovery_session.apply_async") as web:
        assert m.recover_treasury(report) == "queued"
        assert m.recover_treasury(report) == "cooldown"
        assert m.recover_web_session(report) == "cooldown"
        treasury.assert_called_once_with(expires=60, retry=False)
        web.assert_not_called()
    from apps.core.models import AuditLog
    assert AuditLog.objects.filter(action="maintenance.treasury_refresh_queued").count() == 1


@pytest.mark.django_db
def test_missed_web_refresh_only_for_last_success(settings):
    settings.GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED = True
    report = ready_report(timezone.now())
    task = report["tasks"]["refresh-telegram-ads-web-session"]
    with patch("apps.telegram_ads.tasks.task_refresh_web_discovery_session.apply_async") as publish:
        task["last_outcome"] = "failed"
        assert m.recover_web_session(report) == "skipped"
        task["last_outcome"] = "ok"
        report["web_session"]["private_permissions"] = False
        assert m.recover_web_session(report) == "skipped"
        report["web_session"]["private_permissions"] = True
        assert m.recover_web_session(report) == "queued"
        publish.assert_called_once_with(expires=120, retry=False)


@pytest.mark.parametrize("condition", ["backlog", "uncertain", "cache", "disabled_schedule", "provider_failure"])
def test_unsafe_conditions_do_not_publish(settings, condition):
    settings.GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED = True
    report = ready_report(timezone.now())
    if condition == "backlog":
        report["broker"]["ready"] = 5
    elif condition == "uncertain":
        report["incidents"] = [{"key":"financial_reconciliation_required","severity":"critical"}]
    elif condition == "cache":
        report["shared_cache"] = False
    elif condition == "disabled_schedule":
        report["schedule"] = {"disabled": ["refresh-treasury-snapshot"]}
    elif condition == "provider_failure":
        report["tasks"]["refresh-treasury-snapshot"]["last_outcome"] = "failed"
    with patch("apps.telegram_ads.tasks.task_refresh_treasury_snapshot.apply_async") as publish:
        assert m.recover_treasury(report) == "skipped"
        publish.assert_not_called()


@pytest.mark.django_db
def test_housekeeping_bounded_expired_sessions_only(settings):
    from django.contrib.sessions.models import Session
    from apps.core.models import AuditLog
    settings.GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED = True
    settings.GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED = True
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.db"
    now = timezone.now()
    report = ready_report(now)
    Session.objects.bulk_create([Session(session_key="expired-%03d" % i, session_data="x",
        expire_date=now-timedelta(days=8)) for i in range(201)])
    Session.objects.create(session_key="recent", session_data="x", expire_date=now-timedelta(days=1))
    Session.objects.create(session_key="active", session_data="x", expire_date=now+timedelta(days=1))
    assert m.clean_expired_sessions(report, now=now) == 200
    assert m.clean_expired_sessions(report, now=now) == 0
    assert Session.objects.filter(session_key__startswith="expired-").count() == 1
    assert Session.objects.filter(session_key__in=["active","recent"]).count() == 2
    assert AuditLog.objects.filter(action="maintenance.expired_sessions_cleaned").count() == 1


def test_incidents_are_deduplicated():
    report = {"incidents":[{"key":"broker_backlog","severity":"attention"}]}
    with patch.object(m.logger, "warning") as warning:
        m._announce(report)
        m._announce(report)
        warning.assert_called_once()


@pytest.mark.django_db
def test_probe_read_only():
    from django.core.management import call_command
    from io import StringIO
    import json
    from apps.core.models import AuditLog
    before = AuditLog.objects.count()
    with patch.object(m, "broker_probe", return_value={"reachable":True,"ready":0,"scope":"default_queue"}), \
         patch("apps.telegram_ads.tasks.task_refresh_treasury_snapshot.apply_async") as publish, \
         patch("apps.telegram_ads.client.TelegramAdsClient.get_account") as provider:
        output = StringIO()
        call_command("maintenance_status", "--probe", stdout=output)
        result = json.loads(output.getvalue())
        assert result["database_ok"]
        assert "worker_heartbeat_stale" in {x["key"] for x in result["incidents"]}
        publish.assert_not_called()
        provider.assert_not_called()
    assert AuditLog.objects.count() == before


def test_broker_probe_counts_known_priority_lists(settings):
    settings.CELERY_BROKER_URL = "redis://127.0.0.1:6379/1"
    settings.CELERY_BROKER_TRANSPORT_OPTIONS = {}
    settings.CELERY_TASK_QUEUES = None
    settings.CELERY_TASK_DEFAULT_QUEUE = "celery"
    with patch("redis.Redis.from_url") as factory:
        client = factory.return_value
        client.ping.return_value = True
        pipe = client.pipeline.return_value.__enter__.return_value
        pipe.execute.return_value = [3, 2, 1, 4]
        assert m.broker_probe() == {"reachable":True,"ready":10,"scope":"default_queue"}
        assert pipe.llen.call_count == 4
        client.scan.assert_not_called()
        client.close.assert_called_once()


@pytest.mark.django_db
def test_maintenance_periodic_inventory():
    from django.core.management import call_command
    from django_celery_beat.models import PeriodicTask
    call_command("setup_beat")
    row = PeriodicTask.objects.get(name="autonomous-maintenance")
    assert row.task == m.MAINTENANCE_TASK
    assert row.interval.every == 180
    assert row.expire_seconds == 170


@pytest.mark.parametrize("interval,age,expected", [
    (3600, 1172, False), (3600, 3900, False), (3600, 3901, True),
    (60, 899, False), (60, 901, True), (300, 901, True),
])
def test_unobserved_incident_respects_task_interval(interval, age, expected):
    now = timezone.now()
    row = {"enabled": True, "last_run_at": now-timedelta(seconds=age)}
    task = m._task_status("test.task", interval, row, {}, now)
    report = ready_report(now)
    report.update(disk={"free_percent": 60, "free_mib": 4096},
                  tasks={"budget-alerts-hourly": task})
    incidents = m._incidents(report)
    assert ("task:budget-alerts-hourly" in {i["key"] for i in incidents}) is expected
    assert task["status"] == "unobserved"
