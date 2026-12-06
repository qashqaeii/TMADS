"""Atlas shell contracts: role-aware navigation and shared theme, no provider I/O."""
import pytest
from django.contrib.staticfiles import finders
from django.templatetags.static import static

@pytest.mark.django_db
def test_atlas_customer_navigation(client, customer_user):
    client.force_login(customer_user)
    html = client.get("/app/").content.decode()
    assert "ga-atlas-shell" in html
    sidebar = html.split('id="app-sidebar"', 1)[1].split("</aside>", 1)[0]
    for label in ("فضای کار", "امور مالی", "حساب و راهنما"):
        assert f'role="group" aria-label="{label}"' in sidebar
        assert f'>{label}</h2>' not in sidebar
    assert static("css/gramads-atlas.css") in html
    assert html.index(static("css/gramads-atlas.css")) < html.index(static("css/gramads-icon-system.css"))
    assert html.count('id="app-sidebar"') == 1

def test_atlas_asset_exists():
    assert finders.find("css/gramads-atlas.css")

@pytest.mark.django_db
def test_atlas_dashboard_uses_existing_data_contract(client, customer_user):
    client.force_login(customer_user)
    response = client.get("/app/")
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-atlas-dashboard" in html
    assert "ga-next-dashboard-heading" in html
    assert html.count("ga-home-metric-icon") == 4
    assert "ga-refined-kpi-hint" in html
    assert 'data-kpi-state="missing"' in html
    assert "ga-home-wallet-available" in html
    assert "data-ga-live-rate" in html

@pytest.mark.django_db
def test_atlas_campaign_inventory_and_studio_keep_controls(client, customer_user):
    from apps.campaigns.models import Campaign
    from django.urls import reverse
    campaign = Campaign.objects.create(customer=customer_user.customer_profile, name="Atlas regression")
    client.force_login(customer_user)
    inventory = client.get(reverse("campaigns:list"))
    assert inventory.status_code == 200
    html = inventory.content.decode()
    assert "ga-atlas-campaigns" in html
    assert 'id="campaign-filter-q"' in html
    assert 'id="campaign-advanced-cols"' in html
    assert "Atlas regression" in html
    studio = client.get(reverse("campaigns:wizard", args=[campaign.id]))
    assert studio.status_code == 200
    html = studio.content.decode()
    assert "ga-atlas-studio" in html
    assert 'id="campaign-studio-form"' in html
    assert 'id="studio-preview-panel"' in html
    assert 'name="draft_revision"' in html
    assert html.count('aria-current="step"') == 1

@pytest.mark.django_db
def test_atlas_campaign_dossier_retains_tabs_and_controls(client, customer_user):
    from apps.campaigns.models import Campaign
    from django.urls import reverse
    campaign = Campaign.objects.create(customer=customer_user.customer_profile, name="Atlas dossier")
    client.force_login(customer_user)
    response = client.get(reverse("campaigns:detail", args=[campaign.id]))
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-atlas-detail" in html
    assert "Atlas dossier" in html
    for tab in ("overview", "analytics", "creative", "targeting", "finance", "history"):
        assert html.count(f'id="campaign-tab-{tab}"') == 1
        assert html.count(f'id="campaign-panel-{tab}"') == 1
    assert 'data-ga-live-panel' in html
    assert 'class="app-layout ui-shell"' in html
    assert 'data-ga-atlas-shell' in html
    assert "خط تیره: داده در دسترس نیست" in html

@pytest.mark.django_db
@pytest.mark.parametrize("route,marker", [
    ("accounts:telegram_connection", "ga-atlas-connections"),
    ("accounts:related_account", "ga-atlas-managed"),
    ("accounts:advertiser_assets", "ga-atlas-assets"),
    ("accounts:related_ads", "ga-atlas-account-ads"),
])
def test_atlas_account_centre_routes(client, customer_user, route, marker):
    from django.urls import reverse
    client.force_login(customer_user)
    response = client.get(reverse(route))
    assert response.status_code == 200
    html = response.content.decode()
    assert marker in html
    assert 'aria-label="بخش‌های حساب تبلیغاتی"' in html
    for name in ("telegram_connection", "related_account", "advertiser_assets"):
        assert reverse("accounts:" + name) in html

@pytest.mark.django_db
def test_atlas_personal_connection_gate_remains_closed(client, customer_user, settings):
    settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED = False
    client.force_login(customer_user)
    html = client.get("/accounts/telegram-connections/").content.decode()
    assert 'id="telegram-api-token"' not in html
    assert "غیرفعال در تنظیمات سرور" in html

@pytest.mark.django_db
@pytest.mark.parametrize("route,marker", [
    ("wallet", "ga-atlas-wallet"),
    ("topup", "ga-atlas-checkout"),
    ("transactions", "ga-atlas-ledger"),
    ("invoices", "ga-atlas-invoices"),
    ("refunds", "ga-atlas-refunds"),
])
def test_atlas_finance_navigation(client, customer_user, route, marker):
    from django.urls import reverse
    client.force_login(customer_user)
    response = client.get(reverse("finance:" + route))
    assert response.status_code == 200
    html = response.content.decode()
    assert marker in html
    assert 'aria-label="بخش‌های مرکز مالی"' in html
    for name in ("wallet", "topup", "transactions", "invoices", "refunds"):
        assert reverse("finance:" + name) in html
    if route == "topup":
        assert 'name="payment_nonce"' in html
        assert 'name="amount_toman"' in html
        assert 'data-topup-amount' in html
    if route == "refunds":
        assert 'name="order_id"' in html
        assert "واریز وجه به حساب بانکی نیست" in html

@pytest.mark.django_db
@pytest.mark.parametrize("route,marker", [
    ("accounts:profile", "ga-atlas-profile"),
    ("accounts:mobile_settings", "ga-atlas-sms"),
    ("dashboard:notifications", "ga-atlas-notifications"),
    ("support:list", "ga-atlas-help"),
    ("support:create", "ga-atlas-ticket-create"),
])
def test_atlas_personal_workspace_routes(client, customer_user, route, marker):
    from django.urls import reverse
    client.force_login(customer_user)
    response = client.get(reverse(route))
    assert response.status_code == 200
    html = response.content.decode()
    assert marker in html
    assert 'aria-label="بخش‌های حساب و پشتیبانی"' in html
    for name in ("accounts:profile", "accounts:mobile_settings", "dashboard:notifications", "support:list"):
        assert reverse(name) in html
    if route == "accounts:profile":
        assert 'data-avatar-open' in html
        assert 'name="action" value="password"' in html
    elif route == "accounts:mobile_settings":
        assert 'name="action" value="send"' in html
    elif route == "support:create":
        assert 'name="subject"' in html
        assert 'name="body"' in html

@pytest.mark.django_db
def test_atlas_ticket_conversation_retains_owner_and_reply(client, customer_user):
    from apps.support.models import SupportTicket, SupportMessage
    from django.urls import reverse
    ticket = SupportTicket.objects.create(customer=customer_user.customer_profile, subject="Atlas conversation")
    SupportMessage.objects.create(ticket=ticket, author=customer_user, body="First message")
    client.force_login(customer_user)
    response = client.get(reverse("support:detail", args=[ticket.id]))
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-atlas-ticket-detail" in html
    assert "First message" in html
    assert 'id="ticket-reply"' in html

@pytest.mark.django_db
def test_atlas_operations_navigation_respects_role(client, customer_user):
    from django.urls import reverse
    from apps.accounts.models import User
    from unittest.mock import patch
    manager = User.objects.create_superuser(username="atlas_operator", email="atlas@example.invalid", password="Atlas-ci-only-123", role=User.Role.ADMIN)
    client.force_login(manager)
    with patch("apps.operations.views._telegram_ads_treasury", return_value={"ok": False}):
        response = client.get(reverse("operations:overview"))
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-atlas-ops" in html
    assert "ga-atlas-ops-sidebar" in html
    for route in ("funding_transfers", "platform_api_token", "campaigns", "audit"):
        assert reverse("operations:" + route) in html
    client.force_login(customer_user)
    for route in ("overview", "platform_api_token", "funding_transfers"):
        assert client.get(reverse("operations:" + route)).status_code == 403

@pytest.mark.django_db
@pytest.mark.parametrize("route", ["campaigns", "refunds", "funding_transfers", "remote_operations", "related_accounts", "platform_api_token", "audit"])
def test_atlas_operations_subnavigation(client, route):
    from django.urls import reverse
    from apps.accounts.models import User
    manager = User.objects.create_superuser(username="atlas_ops", email="atlas@example.invalid", password="Atlas-ci-only-123", role=User.Role.ADMIN)
    client.force_login(manager)
    response = client.get(reverse("operations:" + route))
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-atlas-ops" in html
    assert 'aria-label="ناوبری مرکز عملیات"' in html
    assert reverse("operations:overview") in html
    if route == "funding_transfers":
        response = client.get(reverse("operations:funding_transfers"), {"status": "all"})
        assert response.context["filter_status"] == "all"
        response = client.get(reverse("operations:funding_transfers"), {"status": "invalid"})
        assert response.context["filter_status"] == "uncertain"

@pytest.mark.django_db
def test_atlas_final_assets_precede_icon_reset(client, customer_user):
    from django.templatetags.static import static
    from django.urls import reverse
    for route in ("public:home", "accounts:login"):
        html = client.get(reverse(route)).content.decode()
        assert static("css/gramads-atlas-final.css") in html
        assert html.index(static("css/gramads-atlas-final.css")) < html.index(static("css/gramads-icon-system.css"))
    client.force_login(customer_user)
    html = client.get(reverse("dashboard:home")).content.decode()
    assert 'class="ga-next-dashboard-heading" data-atlas-motion="progressive"' in html
    assert html.count('data-atlas-motion="progressive"') >= 2
    assert reverse("campaigns:wizard_new") in html
    assert 'id="ui-confirmation"' in html

@pytest.mark.django_db
def test_atlas_sidebar_v2_customer_static_glyphs(client, customer_user):
    import re
    from django.urls import reverse
    client.force_login(customer_user)
    response = client.get(reverse("dashboard:home"))
    assert response.status_code == 200
    sidebar = response.content.decode().split('id="app-sidebar"', 1)[1].split("</aside>", 1)[0]
    glyphs = re.findall(r'data-atlas-nav-glyph="([^"]+)"', sidebar)
    assert glyphs == ["dashboard", "campaigns", "account", "audience", "wallet", "invoice", "refund", "policy", "support"]
    assert sidebar.count('aria-current="page"') == 1
    assert 'ga-customer-nav' in sidebar
    assert sidebar.count(f'href="{reverse("accounts:profile")}"') == 1
    assert 'operations:overview' not in sidebar
    assert reverse("operations:overview") not in sidebar

@pytest.mark.django_db
def test_atlas_sidebar_v2_operator_static_glyphs(client):
    import re
    from django.urls import reverse
    from apps.accounts.models import User
    manager = User.objects.create_superuser(username="atlas_nav_operator", email="atlas-nav@example.invalid", password="Atlas-ci-only-123", role=User.Role.ADMIN)
    client.force_login(manager)
    response = client.get(reverse("operations:remote_operations"))
    assert response.status_code == 200
    sidebar = response.content.decode().split('id="app-sidebar"', 1)[1].split("</aside>", 1)[0]
    glyphs = re.findall(r'data-atlas-nav-glyph="([^"]+)"', sidebar)
    assert glyphs == ["ops", "review", "remote", "related", "report", "transfer", "refund", "key", "sms", "api", "release", "audit"]
    assert 'ga-gram-icon' in sidebar
    assert sidebar.count('aria-current="page"') == 1
    assert 'id="atlas-nav-work"' not in sidebar


@pytest.mark.django_db
def test_customer_profile_is_only_in_sidebar_footer_and_marks_current_route(client, customer_user):
    from django.urls import reverse
    client.force_login(customer_user)
    response = client.get(reverse("accounts:profile"))
    assert response.status_code == 200
    sidebar = response.content.decode().split('id="app-sidebar"', 1)[1].split("</aside>", 1)[0]
    menu, footer = sidebar.split("</nav>", 1)
    profile_href = f'href="{reverse("accounts:profile")}"'
    assert profile_href not in menu
    assert footer.count(profile_href) == 1
    assert 'class="sidebar-foot__user is-current"' in footer
    assert sidebar.count('aria-current="page"') == 1
    assert 'data-atlas-nav-glyph="support"' in menu
