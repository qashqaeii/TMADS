from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.operations import command_center as cc


def test_priority_order_and_empty_categories():
    now = timezone.now()
    rows = [
        dict(key="review", severity="review", count=2, since=now-timedelta(days=2)),
        dict(key="new", severity="critical", count=1, since=now),
        dict(key="old", severity="critical", count=1, since=now-timedelta(hours=2)),
        dict(key="empty", severity="critical", count=0, since=None),
        dict(key="unknown", severity="attention", count=1, since=None),
    ]
    assert [r["key"] for r in cc._sort(rows)] == ["old","new","unknown","review"]


def test_treasury_chart_never_invents_missing_values():
    unknown = cc.treasury_context({"status":"unknown","reason":"balance_unavailable"})
    assert not unknown["bars"]
    assert unknown.get("balance_ton") is None
    report = cc.treasury_context({"status":"blocked","reason":"coverage_shortfall","balance_ton":"1",
        "reserve_ton":"0.5","paid_order_ton":"0.8","active_budget_ton":"0",
        "unresolved_transfer_ton":"0","free_ton":"-0.3","shortfall_ton":"0.3"})
    assert sum(p["width"] for p in report["bars"]) == 100
    assert all(p["width"] >= 0 for p in report["bars"])
    assert report["shortfall_ton"] == "0.3"


def test_engine_gate_is_not_runtime_success(settings):
    settings.GRAMADS_AUTO_SUBMISSION_ENABLED = True
    settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR = 0
    settings.GRAMADS_AUTO_BUDGET_ENABLED = False
    rows = {r["number"]:r for r in cc.engines()}
    assert rows["01"]["status"] == "blocked"
    assert rows["06a"]["status"] == "off"
    assert rows["09"]["status"] == "monitor"


@pytest.fixture
def manager(db):
    return User.objects.create_superuser(username="cc_manager",email="cc@example.invalid",
        password="Cc-ci-test-123",role=User.Role.ADMIN)


@pytest.mark.django_db
def test_dashboard_staff_get_only(client, customer_user, manager):
    url = reverse("operations:overview")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(manager)
    assert client.post(url).status_code == 405


@pytest.mark.django_db
def test_dashboard_read_only_unknown_and_filter(client, manager):
    from apps.core.models import AuditLog
    before = AuditLog.objects.count()
    client.force_login(manager)
    with patch("apps.finance.treasury_protection.summary",return_value={"status":"unknown","reason":"balance_unavailable","enabled":False}), \
         patch("apps.operations.maintenance.read",return_value={"fresh":False,"status":"unknown","incidents":[]}), \
         patch("apps.operations.views.TelegramAdsClient.get_account") as provider:
        response = client.get(reverse("operations:overview"),{"group":"finance"})
        assert response.status_code == 200
        assert all(r["group"] == "finance" for r in response.context["exceptions"])
        assert "treasury" in {r["key"] for r in response.context["exceptions"]}
        assert response.context["exception_total"] >= len(response.context["exceptions"])
        assert 'data-command-center' in response.content.decode()
        assert "no-store" in response["Cache-Control"]
        provider.assert_not_called()
    assert AuditLog.objects.count() == before


@pytest.mark.django_db
def test_uncertain_account_priority_and_audit_privacy(client, manager, customer_user):
    from apps.telegram_ads.models import RelatedAccountRequest
    from apps.core.models import AuditLog
    RelatedAccountRequest.objects.create(customer=customer_user.customer_profile,title="QA",
        consent_at=timezone.now(),status=RelatedAccountRequest.Status.UNCERTAIN)
    AuditLog.objects.create(actor=manager,action="qa.command",entity_type="campaign",
        new_state={"secret":"never-render-command-secret"})
    client.force_login(manager)
    response = client.get(reverse("operations:overview"),{"group":"operations"})
    assert response.status_code == 200
    row = next(r for r in response.context["exceptions"] if r["key"]=="account_uncertain")
    assert row["severity"]=="critical" and row["count"]==1
    assert row["url"]==reverse("operations:related_accounts")+"?status=uncertain"
    assert "never-render-command-secret" not in response.content.decode()


@pytest.mark.django_db
def test_account_attention_excludes_system_processing(customer_user):
    from apps.telegram_ads.models import RelatedAccountRequest
    from apps.operations.exception_queries import account_attention
    a = RelatedAccountRequest.objects.create(customer=customer_user.customer_profile,title="QA",
        consent_at=timezone.now(),status=RelatedAccountRequest.Status.PENDING,auto_state="queued")
    assert not account_attention(RelatedAccountRequest.objects.all()).filter(pk=a.pk).exists()
