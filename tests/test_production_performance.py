from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.http import HttpResponse
from django.utils import timezone

from apps.campaigns.metrics import build_campaign_list_rows, optimize_campaign_list_queryset, aggregate_portfolio_kpis
from apps.campaigns.models import Campaign, TelegramAdvertisement, CampaignStatisticsSnapshot
from apps.core.context_processors import request_ui_rate
from apps.core.request_diagnostics import RequestDiagnosticsMiddleware
from apps.operations.system_health import request_log_summary


@pytest.mark.django_db
def test_dashboard_rows_skip_unused_history_and_preserve_kpis(customer_profile):
    campaign = Campaign.objects.create(customer=customer_profile, name="Performance")
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="99",
        remote_status_raw={"views":100,"clicks":5,"currency":"TON"})
    CampaignStatisticsSnapshot.objects.create(advertisement=ad,snapshot_date=timezone.localdate(),impressions=10)
    qs = Campaign.objects.filter(customer=customer_profile)
    with CaptureQueriesContext(connection) as full:
        rows = build_campaign_list_rows(optimize_campaign_list_queryset(qs.all()))
    with CaptureQueriesContext(connection) as compact:
        reduced = build_campaign_list_rows(optimize_campaign_list_queryset(qs.all(),include_creatives=False),include_sparkline=False)
    assert aggregate_portfolio_kpis(rows)==aggregate_portfolio_kpis(reduced)
    assert rows[0].sparkline == [10] and reduced[0].sparkline == []
    assert len(full)-len(compact)==2


def test_ui_rate_is_memoized_per_request():
    first, second = SimpleNamespace(), SimpleNamespace()
    with patch("apps.finance.services.ton_exchange_rate.get_ui_rate_snapshot",side_effect=[None,"new"]) as rate:
        assert request_ui_rate(first) is None
        assert request_ui_rate(first) is None
        assert request_ui_rate(second)=="new"
        assert rate.call_count==2


def test_sample_only_named_successful_get(settings):
    settings.GRAMADS_HTTP_SAMPLING_ENABLED=True
    request=SimpleNamespace(method="GET",resolver_match=SimpleNamespace(view_name="dashboard:home"))
    with patch("apps.core.request_diagnostics.random.randrange",return_value=0), patch("apps.core.request_diagnostics.performance") as log:
        middleware=RequestDiagnosticsMiddleware(lambda r:HttpResponse())
        assert middleware(request).status_code==200
        log.info.assert_called_once()
        request.method="POST"
        middleware(request)
        request.method="GET"
        request.resolver_match.view_name="/secret/123"
        middleware(request)
        assert log.info.call_count==1


def test_sample_percentiles_are_separate_from_errors(tmp_path):
    now=timezone.now()
    stamp=now.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    log=tmp_path/"django.log"
    lines=[f"{stamp} INFO gramads.performance event=http_sample pid=1 route=dashboard:home duration_ms={i}" for i in range(1,21)]
    lines += [f"{stamp} INFO gramads.performance event=http_sample pid=1 route=finance:wallet duration_ms=12",
              f"{stamp} ERROR gramads.diagnostics event=http_error pid=1 route=dashboard:home duration_ms=4000"]
    log.write_text("\n".join(lines)+"\n",encoding="utf-8")
    result=request_log_summary(log,now=now)
    samples={row["route"]:row for row in result["sampled_routes"]}
    assert samples["dashboard:home"]["p95_ms"]==19
    assert samples["finance:wallet"]["p95_ms"] is None
    assert result["routes"][0]["errors"]==1
    assert result["routes"][0]["max_ms"]==4000


@pytest.mark.django_db
def test_excluded_alerts_preserve_remaining_rows_and_reduce_queries():
    from apps.operations.alert_views import collect_alerts
    from apps.operations.command_center import COVERED
    now=timezone.now()
    with CaptureQueriesContext(connection) as full:
        rows=collect_alerts(now)
    with CaptureQueriesContext(connection) as compact:
        reduced=collect_alerts(now,exclude=COVERED)
    assert reduced==[row for row in rows if row["key"] not in COVERED]
    assert len(compact)<len(full)
