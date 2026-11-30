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


def test_glasswave_surface_artworks_are_local_valid_and_used():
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
    assert "ga-signature-heading" in html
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
