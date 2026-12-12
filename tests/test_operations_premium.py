"""Operations UI contracts with isolated data and no external provider writes."""
import pytest
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign
from apps.core.models import AuditLog
from apps.telegram_ads.models import RelatedAccountRequest


@pytest.fixture
def platform_admin(db):
    return User.objects.create_user(
        username="ops_premium_admin",
        password="Strong-test-only-pass-123!",
        role=User.Role.ADMIN,
    )


OPS_VIEWS = (
    "overview", "campaigns", "remote_operations", "related_accounts",
    "telegram_account", "refunds", "exchange_rates", "sms", "api_status",
    "release_readiness", "audit",
)


@pytest.mark.django_db
@pytest.mark.parametrize("name", OPS_VIEWS)
def test_management_pages_render_premium_shell(client, platform_admin, monkeypatch, name):
    if name in {"api_status", "overview"}:
        class LocalTelegram:
            def get_account(self):
                return {
                    "title": "حساب آزمایشی",
                    "account_id": "test",
                    "currency": "TON",
                    "remaining_budget": "12.5",
                    "spent_budget": "1.25",
                    "ads_budget": "13.75",
                }
        monkeypatch.setattr("apps.operations.views.TelegramAdsClient", LocalTelegram)
        if name == "overview":
            monkeypatch.setattr(
                "apps.finance.services.ton_equiv.resolve_ton_display_rate",
                lambda **kwargs: (2_500_000, "برآورد با نرخ فعلی بازار"),
            )
    client.force_login(platform_admin)
    response = client.get(reverse("operations:" + name))
    assert response.status_code == 200, name
    html = response.content.decode()
    assert "ga-ops-premium" in html
    assert "ga-ops-final-shell" in html
    assert static("css/gramads-ops-final.css") in html
    assert html.index("gramads-workspace-glass.css") < html.index("gramads-ops-final.css") < html.index("gramads-icon-system.css")
    assert static("css/gramads-ops-premium.css") in html
    assert '<html lang="fa" dir="rtl">' in html
    assert html.count('id="ui-confirmation"') == 1
    if name == "overview":
        assert "ops-ads-treasury" in html
        assert "موجودی تلگرام ادز" in html
        assert "تومان" in html


@pytest.mark.django_db
def test_campaign_queue_search_filter_and_paging(client, platform_admin, customer_user):
    customer = customer_user.customer_profile
    for i in range(27):
        Campaign.objects.create(
            customer=customer,
            name=f"کمپین آزمایشی {i}",
            status=Campaign.Status.PENDING_REVIEW,
        )
    client.force_login(platform_admin)
    url = reverse("operations:campaigns")
    first = client.get(url)
    assert first.status_code == 200
    assert first.context["page_obj"].paginator.count == 27
    assert len(first.context["campaigns"]) == 25
    second = client.get(url, {"page": "2"})
    assert len(second.context["campaigns"]) == 2
    exact = client.get(url, {"status": "all", "q": "کمپین آزمایشی 24"})
    assert exact.context["total_results"] == 1
    assert "کمپین آزمایشی 24" in exact.content.decode()
    assert len(exact.context["status_choices"]) == len(Campaign.Status.choices)


@pytest.mark.django_db
def test_account_request_filter_returns_only_matching_clients(client, platform_admin, customer_user):
    RelatedAccountRequest.objects.create(
        customer=customer_user.customer_profile,
        status=RelatedAccountRequest.Status.PENDING,
        title="حساب درخواست آزمایشی",
        consent_at=timezone.now(),
    )
    client.force_login(platform_admin)
    url = reverse("operations:related_accounts")
    yes = client.get(url, {"status": "pending", "q": "درخواست آزمایشی"})
    assert yes.status_code == 200
    assert yes.context["page_obj"].paginator.count == 1
    no = client.get(url, {"status": "provisioned", "q": "درخواست آزمایشی"})
    assert no.context["page_obj"].paginator.count == 0
    assert "درخواستی ثبت نشده" in no.content.decode()


@pytest.mark.django_db
def test_audit_log_search_type_and_paginated_timeline(client, platform_admin):
    for i in range(31):
        AuditLog.objects.create(
            actor=platform_admin,
            action="ops.approve",
            entity_type="campaign",
        )
    AuditLog.objects.create(actor=platform_admin, action="refund.review", entity_type="refund")
    client.force_login(platform_admin)
    url = reverse("operations:audit")
    first = client.get(url, {"entity": "campaign"})
    assert first.status_code == 200
    assert first.context["page_obj"].paginator.count == 31
    assert len(first.context["logs"]) == 30
    second = client.get(url, {"entity": "campaign", "page": 2})
    assert len(second.context["logs"]) == 1
    refund = client.get(url, {"entity": "refund", "q": platform_admin.username})
    assert refund.context["page_obj"].paginator.count == 1


@pytest.mark.django_db
def test_customer_cannot_enter_any_premium_operations_view(client, customer_user):
    client.force_login(customer_user)
    for name in ("overview", "campaigns", "refunds", "audit"):
        assert client.get(reverse("operations:" + name)).status_code == 403


@pytest.mark.django_db
def test_crystal_review_dossier_preserves_customer_boundary(client, platform_admin, customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile, name="پرونده آزمایشی")
    url = reverse("operations:campaign_review", args=[campaign.pk])
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-ops-review-crystal" in html
    assert static("css/gramads-ops-review-crystal.css") in html
    for anchor in ("ops-review-facts", "ops-review-creative", "ops-review-decisions"):
        assert f'id="{anchor}"' in html
        assert f'href="#{anchor}"' in html
    assert "پرونده آزمایشی" in html
    assert html.count('id="ui-confirmation"') == 1


@pytest.mark.django_db
def test_crystal_related_account_disabled_and_uncertain_guards(client, platform_admin, customer_user, monkeypatch):
    from html.parser import HTMLParser

    class Actions(HTMLParser):
        def __init__(self):
            super().__init__()
            self.buttons = []
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "button" and attrs.get("name") == "action":
                self.buttons.append(attrs)

    row = RelatedAccountRequest.objects.create(customer=customer_user.customer_profile, title="حساب آزمایشی", consent_at=timezone.now())
    monkeypatch.setattr("apps.telegram_ads.related_views.provisioning_enabled", lambda: False)
    url = reverse("operations:related_accounts")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    html = client.get(url).content.decode()
    assert "ga-ops-accounts-crystal" in html
    parser = Actions()
    parser.feed(html)
    assert any(b.get("value") == "execute" and "disabled" in b for b in parser.buttons)
    row.status = RelatedAccountRequest.Status.UNCERTAIN
    row.save(update_fields=["status"])
    parser = Actions()
    html = client.get(url, {"status": "uncertain"}).content.decode()
    parser.feed(html)
    assert "نتیجه ایجاد حساب نیازمند تطبیق است" in html
    assert not parser.buttons


def test_analytics_summary_does_not_invent_missing_counts():
    from apps.operations.account_reports import _performance_summary, _performance_chart
    rows = [["day1", 10, 0, 3, 1, "1.2", "TON"], ["day2", 0, 0, "—", 2, "2", "TON"]]
    result = _performance_summary(rows, "stats")
    assert [item["value"] for item in result] == [10, None, 3]
    assert [item["percent"] for item in _performance_chart(rows, "stats")] == [100, 0]
    assert _performance_summary(rows, "transactions") == []
    assert _performance_chart([["day", "—"]], "stats") == []


@pytest.mark.django_db
def test_crystal_platform_api_token_never_renders_secret(client, platform_admin, customer_user, settings):
    from apps.telegram_ads.models import TelegramAdsPlatformCredential
    settings.TELEGRAM_ADS_TOKEN_ENCRYPTION_KEY = "x" * 32
    TelegramAdsPlatformCredential.objects.create(
        encrypted_access_token="test-encrypted-secret-never-render",
        token_fingerprint="test-fingerprint-never-render",
        remote_account_id="test-central-account",
        account_title="حساب مرکزی آزمایشی",
        currency="TON",
    )
    url = reverse("operations:platform_api_token")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-ops-api-crystal" in html
    assert "test-central-account" in html
    assert "test-encrypted-secret-never-render" not in html
    assert "test-fingerprint-never-render" not in html
    assert 'type="password"' in html
    assert "no-store" in response["Cache-Control"]
    settings.TELEGRAM_ADS_TOKEN_ENCRYPTION_KEY = ""
    html = client.get(url).content.decode()
    assert 'name="api_token"' not in html
    assert "رمزنگاری هنوز آماده نیست" in html


@pytest.mark.django_db
def test_crystal_funding_queue_staff_only_and_empty_state(client, platform_admin, customer_user):
    url = reverse("operations:funding_transfers")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url)
    assert response.status_code == 200
    assert response.context["filter_status"] == "uncertain"
    assert response.context["uncertain_count"] == 0
    html = response.content.decode()
    assert "ga-ops-funding-crystal" in html
    assert "انتقالی یافت نشد" in html
    assert 'name="transfer_id"' not in html
    assert client.get(url, {"status": "invalid"}).context["filter_status"] == "uncertain"


@pytest.mark.django_db
def test_crystal_refunds_empty_filters_and_staff_boundary(client, platform_admin, customer_user):
    url = reverse("operations:refunds")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url, {"status": "review", "q": "qa-no-such-refund"})
    assert response.status_code == 200
    assert response.context["filter_status"] == "review"
    html = response.content.decode()
    assert "ga-ops-refunds-crystal" in html
    assert html.count('id="ops-refund-status"') == 1
    assert html.count('id="ops-refund-query"') == 1
    assert "درخواستی با این فیلتر یافت نشد" in html
    assert 'name="refund_id"' not in html


@pytest.mark.django_db
def test_crystal_exchange_rates_manual_priority_is_displayed(client, platform_admin, customer_user, monkeypatch):
    from types import SimpleNamespace
    from decimal import Decimal
    from apps.finance.services import ton_exchange_rate
    market = SimpleNamespace(best_ask_irr=Decimal("100000"), best_bid_irr=Decimal("99000"),
                             irr_per_ton=100000, source="nobitex", is_fresh=True, fetched_at=timezone.now())
    manual = SimpleNamespace(irr_per_ton=123456)
    monkeypatch.setattr(ton_exchange_rate, "get_cached_snapshot", lambda **kwargs: market)
    monkeypatch.setattr(ton_exchange_rate, "resolve_manual_snapshot", lambda: manual)
    url = reverse("operations:exchange_rates")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url)
    assert response.status_code == 200
    assert response.context["manual_rate"] is manual
    html = response.content.decode()
    assert "ga-ops-rates-crystal" in html
    assert "نرخ دستی فعال؛ افزایش نرخ نوبیتکس اعمال نمی‌شود." in html
    assert 'name="action" value="manual"' in html
    assert 'name="action" value="save_markup"' in html


@pytest.mark.django_db
def test_crystal_sms_report_masks_phone_and_preserves_read_only(client, platform_admin, customer_user, monkeypatch):
    from apps.notifications.models import SmsOutbox
    from apps.operations import sms_views
    SmsOutbox.objects.create(customer=customer_user.customer_profile, event_key="qa-crystal-sms",
                            purpose="wallet_credit", phone="09123456789", status=SmsOutbox.Status.UNKNOWN)
    def unexpected_balance():
        raise AssertionError("GET must not call provider")
    monkeypatch.setattr(sms_views, "get_balance", unexpected_balance)
    url = reverse("operations:sms")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url, {"status": "unknown"})
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-ops-sms-crystal" in html
    assert "0912•••••89" in html
    assert "09123456789" not in html
    assert 'data-sms-state="unknown"' in html
    assert "no-store" in response["Cache-Control"]
    assert client.get(url, {"status": "invalid"}).context["status"] == ""


@pytest.mark.django_db
def test_crystal_api_health_filters_preserve_global_counts(client, platform_admin, customer_user, monkeypatch):
    from apps.telegram_ads.models import APICapability
    from apps.telegram_ads.exceptions import TelegramAdsError
    from apps.operations import views

    class OfflineTelegram:
        def get_account(self):
            pytest.fail("The health page must not contact Telegram")

    monkeypatch.setattr(views, "TelegramAdsClient", OfflineTelegram)
    monkeypatch.setattr("apps.operations.treasury_cache.read_treasury", lambda: {"ok": False})
    APICapability.objects.create(feature_key="qa-supported", state=APICapability.State.SUPPORTED)
    APICapability.objects.create(feature_key="qa-unverified", state=APICapability.State.UNVERIFIED)
    url = reverse("operations:api_status")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(platform_admin)
    response = client.get(url, {"state": "unverified"})
    assert response.status_code == 200
    assert response.context["capability_count"] >= 2
    assert response.context["supported_count"] >= 1
    assert all(c.state == "unverified" for c in response.context["capabilities"])
    html = response.content.decode()
    assert "ga-ops-health-crystal" in html
    assert "گزارش حساب در دسترس نیست" in html
    assert "no-store" in response["Cache-Control"]
    assert "offline" not in html
    assert 'data-capability-state="supported"' not in html
    assert client.get(url, {"state": "invalid"}).context["selected_state"] == ""


@pytest.mark.django_db
def test_crystal_governance_keeps_release_fail_closed_and_audit_private(client, platform_admin, customer_user):
    for name in ("release_readiness", "audit"):
        client.force_login(customer_user)
        assert client.get(reverse("operations:" + name)).status_code == 403
        client.force_login(platform_admin)
        response = client.get(reverse("operations:" + name))
        assert response.status_code == 200
        assert "ga-ops-governance-crystal" in response.content.decode()
    readiness = client.get(reverse("operations:release_readiness"))
    assert not readiness.context["can_launch"]
    assert readiness.context["pending"] > 0
    assert "no-store" in readiness["Cache-Control"]
    assert client.post(reverse("operations:release_readiness")).status_code == 405
    AuditLog.objects.create(actor=platform_admin, action="qa.audit", entity_type="campaign",
                            new_state={"secret": "qa-private-audit-payload"})
    audit = client.get(reverse("operations:audit"), {"entity": "campaign", "q": "qa.audit"})
    assert audit.context["page_obj"].paginator.count == 1
    assert "qa-private-audit-payload" not in audit.content.decode()
    assert "no-store" in audit["Cache-Control"]


@pytest.mark.django_db
def test_command_desk_prioritizes_unresolved_accounts_and_hides_audit_payload(client, platform_admin, customer_user, monkeypatch):
    from apps.operations import views
    from apps.accounts.models import CustomerProfile
    monkeypatch.setattr(views, "_telegram_ads_treasury", lambda: {"ok": False})
    RelatedAccountRequest.objects.create(customer=customer_user.customer_profile, title="QA",
        consent_at=timezone.now(), status=RelatedAccountRequest.Status.UNCERTAIN)
    CustomerProfile.objects.get_or_create(user=platform_admin)
    AuditLog.objects.create(actor=platform_admin, action="qa.command", entity_type="campaign",
                            new_state={"secret": "never-render-command-secret"})
    client.force_login(platform_admin)
    response = client.get(reverse("operations:overview"))
    assert response.status_code == 200
    row = next(row for row in response.context["exceptions"] if row["key"] == "account_uncertain")
    assert row["severity"] == "critical" and row["count"] == 1
    assert response.context["counts"]["critical"] >= 1
    assert all(row["count"] > 0 for row in response.context["exceptions"])
    assert response.context["customer_count"] == 1
    html = response.content.decode()
    assert "qa.command" in html
    assert "never-render-command-secret" not in html
    assert "no-store" in response["Cache-Control"]


@pytest.mark.django_db
def test_customer_center_is_read_only_and_isolates_dossiers(client, platform_admin, customer_user):
    from apps.accounts.models import CustomerProfile
    other = User.objects.create_user(username="other_customer", role=User.Role.CUSTOMER)
    CustomerProfile.objects.get_or_create(user=platform_admin)
    customer = customer_user.customer_profile
    Campaign.objects.create(customer=customer, name="own-campaign-qa")
    Campaign.objects.create(customer=other.customer_profile, name="other-campaign-qa")
    directory = reverse("operations:customers")
    detail = reverse("operations:customer_detail", args=[customer.pk])
    client.force_login(customer_user)
    assert client.get(directory).status_code == 403
    assert client.get(detail).status_code == 403
    client.force_login(platform_admin)
    response = client.get(directory, {"q": customer_user.username})
    assert response.status_code == 200
    assert response.context["page_obj"].paginator.count == 1
    assert response.context["summary"]["total"] == 2
    assert "no-store" in response["Cache-Control"]
    response = client.get(detail)
    assert response.status_code == 200
    assert "own-campaign-qa" in response.content.decode()
    assert "other-campaign-qa" not in response.content.decode()
    assert client.get(detail, {"tab": "invalid"}).context["tab"] == "campaigns"
    assert client.post(detail).status_code == 405
    assert client.get(reverse("operations:customer_detail", args=[platform_admin.customer_profile.pk])).status_code == 404
    for tab in ("orders", "ledger", "refunds", "tickets"):
        assert client.get(detail, {"tab": tab}).status_code == 200
