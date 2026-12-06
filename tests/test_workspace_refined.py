"""Regression checks for the authenticated Refined workspace presentation."""
import pytest
from django.templatetags.static import static
from django.urls import reverse
from django.contrib.staticfiles import finders


@pytest.mark.django_db
@pytest.mark.parametrize("route", [
    "dashboard:home", "campaigns:list", "accounts:profile",
    "accounts:telegram_connection", "accounts:advertiser_assets",
    "finance:wallet", "finance:invoices", "support:list",
])
def test_refined_workspace_loaded_before_icon_reset(client, customer_user, route):
    client.force_login(customer_user)
    response = client.get(reverse(route))
    assert response.status_code == 200
    html = response.content.decode()
    asset = static("css/gramads-workspace-refined.css")
    assert asset in html
    assert html.index(static("css/gramads-atlas-final.css")) < html.index(asset)
    assert html.index(asset) < html.index(static("css/gramads-icon-system.css"))
    assert finders.find("css/gramads-workspace-refined.css")


@pytest.mark.django_db
def test_dashboard_missing_data_is_not_fabricated(client, customer_user):
    client.force_login(customer_user)
    html = client.get(reverse("dashboard:home")).content.decode()
    assert "ga-refined-kpi-hint" in html
    assert "هنوز داده‌ای دریافت نشده" in html
    assert "dash-chart-empty__viz" not in html
    assert "data-ga-live-rate" in html


@pytest.mark.django_db
def test_profile_and_campaign_controls_retained(client, customer_user):
    client.force_login(customer_user)
    profile = client.get(reverse("accounts:profile")).content.decode()
    assert "data-avatar-open" in profile
    assert 'name="action" value="password"' in profile
    campaign = client.get(reverse("campaigns:list")).content.decode()
    assert 'id="campaign-filter-q"' in campaign
    assert 'id="campaign-advanced-cols"' in campaign
    assert "ga-refined-coverage" in campaign


def test_glasswave_canvas_uses_local_optimized_webp():
    from pathlib import Path
    asset = finders.find("img/backgrounds/gramads-glasswave.webp")
    assert asset
    data = Path(asset).read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    assert len(data) < 50_000
    css = Path(finders.find("css/gramads-workspace-refined.css")).read_text(encoding="utf-8")
    assert 'url("../img/backgrounds/gramads-glasswave.webp")' in css
    assert "main.app-content" in css
    assert "background-attachment:scroll" in css


def test_glasswave_surface_artworks_are_local_valid():
    from pathlib import Path
    names = ("analytics", "feature", "header", "kpi", "operations", "profile", "wallet")
    css_path = finders.find("css/gramads-workspace-refined.css")
    assert css_path
    css = Path(css_path).read_text(encoding="utf-8")
    total_bytes = 0
    for name in names:
        relative = f"img/backgrounds/glass-{name}.webp"
        asset = finders.find(relative)
        assert asset, relative
        data = Path(asset).read_bytes()
        assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", relative
        assert int.from_bytes(data[4:8], "little") + 8 == len(data), relative
        if name in {"profile", "operations", "feature"}:
            assert f'url("../{relative}")' not in css
        else:
            assert f'url("../{relative}")' in css
        total_bytes += len(data)
    assert total_bytes < 40_000
    assert "@media(forced-colors:active)" in css


@pytest.mark.django_db
@pytest.mark.parametrize("route, count", [("dashboard:home", 4), ("campaigns:list", 5)])
def test_signature_kpi_anatomy_and_missing_data(client, customer_user, route, count):
    client.force_login(customer_user)
    response = client.get(reverse(route))
    assert response.status_code == 200
    html = response.content.decode()
    assert ("ga-next-dashboard-heading" if route == "dashboard:home" else "campaigns-table__head-lead") in html
    assert html.count("ga-signature-kpi__value") == count
    assert html.count("ga-signature-kpi__note") == count
    assert 'data-kpi-state="missing"' in html
    assert 'data-kpi-state="ready"' in html


@pytest.mark.django_db
def test_signature_shared_header_description_outside_title_row(client, customer_user):
    client.force_login(customer_user)
    html = client.get(reverse("finance:wallet")).content.decode()
    assert "ga-signature-heading__copy" in html
    title_row = html.split('class="dash-header__title-row"', 1)[1].split("</div>", 1)[0]
    assert "page-sub" not in title_row
    assert "مدیریت اعتبار و گردش مالی" in html


@pytest.mark.django_db
def test_signature_policy_header_is_compact_and_summary_retained(client, customer_user):
    client.force_login(customer_user)
    response = client.get("/app/ad-policies/")
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-signature-policy-heading" in html
    assert "ga-signature-policy-summary" in html
    assert "ga-policy-hero__glow" not in html
    assert "ga-policy-accordion" in html


@pytest.mark.django_db
def test_signature_inventory_filter_results_and_controls(client, customer_user):
    from apps.campaigns.models import Campaign
    Campaign.objects.create(customer=customer_user.customer_profile, name="Signature match")
    Campaign.objects.create(customer=customer_user.customer_profile, name="Other item")
    client.force_login(customer_user)
    response = client.get(reverse("campaigns:list"), {"q": "Signature match", "sort": "-views"})
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-signature-inventory" in html
    assert "ga-signature-filter-summary" in html
    assert "نتیجه مطابق فیلتر" in html
    assert "Signature match" in html and "Other item" not in html
    for field in ("q", "status", "placement"):
        assert f'for="campaign-filter-{field}"' in html
        assert f'id="campaign-filter-{field}"' in html
    assert 'name="sort" value="-views"' in html
    assert 'id="campaign-advanced-cols"' in html
    assert 'id="campaign-data-table"' in html
    assert "col-advanced" in html
    assert "tmads_campaign_advanced_cols" in html


@pytest.mark.django_db
def test_signature_support_has_one_new_ticket_action(client, customer_user):
    client.force_login(customer_user)
    html = client.get(reverse("support:list")).content.decode()
    assert "ga-signature-ticket-panel" in html
    assert html.count(f'href="{reverse("support:create")}"') == 1
    assert "ga-signature-help-note" in html


@pytest.mark.django_db
def test_signature_refund_form_keeps_financial_guards(client, customer_user):
    client.force_login(customer_user)
    response = client.get(reverse("finance:refunds"))
    assert response.status_code == 200
    html = response.content.decode()
    assert "ga-signature-refund-form" in html
    assert "ga-signature-steps" in html
    assert 'name="order_id" required' in html
    assert 'name="reason" rows="3" required' in html
    assert "واریز وجه به حساب بانکی نیست" in html


@pytest.mark.django_db
def test_signature_finance_native_table_and_scroll_region(client, customer_user):
    client.force_login(customer_user)
    response = client.get(reverse("finance:transactions"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'class="table-wrap ga-signature-table-region" tabindex="0" role="region"' in html
    assert 'class="data-table ui-finance-table ga-signature-table"' in html
    assert '<th scope="col">' in html


@pytest.mark.django_db
def test_signature_topup_accessible_error_and_existing_payment_hooks(client, customer_user):
    client.force_login(customer_user)
    response = client.get(reverse("finance:topup"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'aria-describedby="topup-help topup-error"' in html
    assert 'id="topup-error"' in html
    assert 'name="payment_nonce"' in html
    assert 'data-payment-submit' in html
    assert 'data-quick-amounts' in html


@pytest.mark.django_db
def test_signature_avatar_dialog_has_labels_and_existing_submit_contract(client, customer_user):
    client.force_login(customer_user)
    response = client.get(reverse("accounts:profile"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'aria-describedby="profile-avatar-description"' in html
    assert 'class="ga-avatar-dialog__label"' in html
    assert 'name="action" value="avatar"' in html
    assert 'name="avatar"' in html
    assert "resetAvatarChoice" in html
    assert 'data-avatar-close' in html
    assert 'aria-describedby="profile-email-help"' in html


@pytest.mark.django_db
def test_signature_support_required_fields_and_security_notice(client, customer_user):
    client.force_login(customer_user)
    response = client.get(reverse("support:create"))
    assert response.status_code == 200
    html = response.content.decode()
    assert html.count('class="ga-signature-required"') == 2
    assert 'name="subject"' in html
    assert 'name="body"' in html
    assert 'aria-describedby="ticket-help"' in html
    assert "رمز عبور و اطلاعات کارت بانکی را ارسال نکنید" in html


@pytest.mark.django_db
@pytest.mark.parametrize("url, marker", [
    ("/app/", "ga-signature-home-workspace"),
    ("/app/ad-policies/", "ga-signature-policy-layout"),
])
def test_signature_customer_page_composition(client, customer_user, url, marker):
    client.force_login(customer_user)
    response = client.get(url)
    assert response.status_code == 200
    assert marker in response.content.decode()


@pytest.mark.django_db
def test_signature_customer_inbox_and_sms_layout(client, customer_user):
    client.force_login(customer_user)
    for route, marker in [
        ("dashboard:notifications", "ga-signature-inbox"),
        ("accounts:mobile_settings", "ga-signature-sms-layout"),
        ("accounts:related_account", "ga-signature-managed-status"),
    ]:
        response = client.get(reverse(route))
        assert response.status_code == 200
        assert marker in response.content.decode()
