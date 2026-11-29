"""Atlas shell contracts: role-aware navigation and shared theme, no provider I/O."""
import pytest
from django.contrib.staticfiles import finders
from django.templatetags.static import static

@pytest.mark.django_db
def test_atlas_customer_navigation(client, customer_user):
    client.force_login(customer_user)
    html = client.get("/app/").content.decode()
    assert "ga-atlas-shell" in html
    for section in ("work", "finance", "help"):
        assert html.count(f'id="atlas-nav-{section}"') == 1
        assert f'aria-labelledby="atlas-nav-{section}"' in html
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
    assert "ga-atlas-masthead" in html
    assert html.count("ga-home-metric-icon") == 4
    assert "ga-home-coverage" in html
    assert "ga-home-wallet-available" in html
    assert "data-ga-live-rate" in html
