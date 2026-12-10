"""Pricing page and public indicative rate boundary."""
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import reverse
from PIL import Image


ART = ("hero_orbit", "wallet_and_coins", "discount_badge", "cpm_calculator",
       "invoice_checklist", "refund_cycle", "roi_target")


@pytest.mark.django_db
def test_pricing_orbit_assets_and_financial_boundary(client):
    with patch("apps.finance.services.campaign_pricing.build_campaign_quote") as quote:
        response = client.get(reverse("public:pricing"))
        quote.assert_not_called()
    assert response.status_code == 200
    html = response.content.decode()
    for role in ART:
        path = f"img/pricing/tmads_pricing_{role}.webp"
        if role not in ("refund_cycle", "roi_target"):
            assert static(path) in html
        source = finders.find(path)
        assert source
        with Image.open(Path(source)) as image:
            assert image.format == "WEBP"
            assert image.getchannel("A").getextrema() == (0, 255)
    assert "orbit-pricing" in html
    assert static("css/pricing-orbit.css") in html
    assert static("js/pricing-orbit.js") in html
    assert html.count("<h1") == 1
    for section in ("pricing-model", "pricing-cpm", "budget-decisions"):
        assert f'id="{section}"' in html
    assert "data-pr-calculator hidden" in html
    assert reverse("public:gram_rate") in html
    assert 'id="pr-calc-example"' in html
    assert reverse("accounts:register") in html


@pytest.mark.django_db
def test_pricing_assets_scoped_and_authenticated_conversion(client, customer_user):
    for route in ("public:home", "public:features", "accounts:login"):
        html = client.get(reverse(route)).content.decode()
        assert static("css/pricing-orbit.css") not in html
        assert static("js/pricing-orbit.js") not in html
    client.force_login(customer_user)
    html = client.get(reverse("public:pricing")).content.decode()
    assert reverse("campaigns:wizard_new") in html

@pytest.mark.django_db
def test_public_gram_rate(client):
    from decimal import Decimal
    from types import SimpleNamespace
    from django.utils import timezone
    snapshot = SimpleNamespace(is_fresh=True, best_ask_irr=Decimal("178500"), irr_per_ton=178500, fetched_at=timezone.now())
    with patch("apps.finance.services.ton_exchange_rate.get_ui_rate_snapshot", return_value=snapshot) as rate:
        response = client.get(reverse("public:gram_rate"))
        rate.assert_called_once_with(refresh=True)
    assert response.status_code == 200
    assert response.json()["irr_per_gram"] == "178500"
    assert "no-store" in response["Cache-Control"]
    snapshot.is_fresh = False
    with patch("apps.finance.services.ton_exchange_rate.get_ui_rate_snapshot", return_value=snapshot):
        assert client.get(reverse("public:gram_rate")).status_code == 503
    assert client.post(reverse("public:gram_rate")).status_code == 405
