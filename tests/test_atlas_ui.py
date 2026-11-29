"""Atlas shell contracts: role-aware navigation and shared theme, no provider I/O."""
import pytest
from django.contrib.staticfiles import finders

@pytest.mark.django_db
def test_atlas_customer_navigation(client, customer_user):
    client.force_login(customer_user)
    html = client.get("/app/").content.decode()
    assert "ga-atlas-shell" in html
    for section in ("work", "finance", "help"):
        assert html.count(f'id="atlas-nav-{section}"') == 1
        assert f'aria-labelledby="atlas-nav-{section}"' in html
    assert "gramads-atlas.css" in html
    assert html.index("gramads-atlas.css") < html.index("gramads-icon-system.css")
    assert html.count('id="app-sidebar"') == 1

def test_atlas_asset_exists():
    assert finders.find("css/gramads-atlas.css")
