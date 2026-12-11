from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.ai.models import AiRun
from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.operations import system_health as health
from apps.telegram_ads.models import APIRequestLog


@pytest.fixture(autouse=True)
def clean_health_cache():
    cache.delete_many([health.KEY, health.HEARTBEAT])
    yield
    cache.delete_many([health.KEY, health.HEARTBEAT])


@pytest.mark.django_db
def test_aggregate_report_no_provider_calls(customer_user):
    now = timezone.now()
    campaign = Campaign.objects.create(customer=customer_user.customer_profile, status=Campaign.Status.ACTIVE)
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="45",
        detail_synced_at=now-timedelta(minutes=20))
    op = RemoteAdOperation.objects.create(advertisement=ad, action="pause", status="pending",
        result_payload={"dispatch":"self_service_v1"})
    RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=now-timedelta(minutes=31))
    APIRequestLog.objects.create(operation="get_account", success=False, meta={"secret":"never-show"})
    AiRun.objects.create(customer=campaign.customer, day=timezone.localdate(), feature="analysis",
        fingerprint="a"*64, state="failed", error="provider_auth")
    with patch("apps.operations.views.TelegramAdsClient") as telegram, patch("apps.ai.gateway.complete") as ai:
        report = health.collect(now=timezone.now())
        telegram.assert_not_called()
        ai.assert_not_called()
    assert report["ops"]["queued_old"] == 1
    assert report["sync"]["detail_stale"] == 1
    assert report["sync"]["stats_stale"] == 1
    assert report["api"]["failed"] == 1
    assert report["ai"]["provider_failed"] == 1
    assert "never-show" not in str(report)
    op.refresh_from_db()
    assert op.status == "pending"


@pytest.mark.django_db
def test_health_page_is_staff_read_only(client, customer_user):
    manager = User.objects.create_user(username="health-manager", role=User.Role.ADMIN)
    url = reverse("operations:system_health")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(manager)
    with patch("apps.operations.system_health.collect") as collect:
        response = client.get(url)
        collect.assert_not_called()
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert "گزارش تازه در دسترس نیست" in response.content.decode()
    assert client.post(url).status_code == 405


@pytest.mark.django_db
def test_refresh_and_stale_snapshot(customer_user):
    assert health.refresh()
    state = health.read()
    assert state["fresh"] and state["heartbeat_fresh"]
    later = timezone.now()+timedelta(minutes=11)
    stale = health.read(now=later)
    assert not stale["fresh"] and not stale["heartbeat_fresh"]
    assert all(row["label"] != "تطبیق مالی" for row in health.checks(stale))


@pytest.mark.django_db
def test_api_status_never_calls_telegram(client):
    manager = User.objects.create_user(username="api-health-manager", role=User.Role.ADMIN)
    client.force_login(manager)
    with patch("apps.operations.views.TelegramAdsClient") as api:
        response = client.get(reverse("operations:api_status"))
        api.assert_not_called()
    assert response.status_code == 200


def test_log_tail_aggregates_only_safe_fields(tmp_path):
    stamp = timezone.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    path = tmp_path / "diagnostics.log"
    path.write_text(f"{stamp} WARNING gramads.diagnostics event=slow_request pid=1 route=campaigns:detail duration_ms=3000 secret=private-data\n"
                    f"{stamp} ERROR gramads.diagnostics event=http_error pid=1 route=campaigns:detail duration_ms=200\n"
                    f"{stamp} WARNING gramads.diagnostics event=slow_request pid=1 route=/secret/123 duration_ms=4000\n", encoding="utf-8")
    result = health.request_log_summary(path)
    assert result["routes"] == [{"route":"campaigns:detail","slow":1,"errors":1,"max_ms":3000}]
    assert "private-data" not in str(result)
    assert not health.request_log_summary(tmp_path / "missing")["available"]


def test_cache_error_is_unknown(monkeypatch):
    def unavailable(*args, **kwargs):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(health.cache, "get", unavailable)
    state = health.read()
    assert not state["cache_ok"] and not state["fresh"]
    assert all(row["status"] == "unknown" for row in health.checks(state))
