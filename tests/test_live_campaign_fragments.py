
from unittest.mock import patch
import pytest
from django.urls import reverse
from tests.test_remote_ad_management import setup_ad
from apps.campaigns.models import RemoteAdOperation


@pytest.mark.django_db
def test_live_fragments_do_not_contact_telegram(client, customer_user):
    campaign, ad = setup_ad(customer_user)
    RemoteAdOperation.objects.create(advertisement=ad, action="edit_cpm", status="executing")
    client.force_login(customer_user)
    with patch("apps.telegram_ads.services.sync.campaign_client") as api:
        snap = client.get(reverse("campaigns:live_snapshot", args=[campaign.pk]))
        history = client.get(reverse("campaigns:remote_management", args=[campaign.pk]) + "?history=1")
        api.assert_not_called()
    assert snap.status_code == history.status_code == 200
    assert b'data-ga-poll-kind="snapshot"' in snap.content
    assert b'data-ga-poll-kind="history"' in history.content
    assert "no-store" in snap["Cache-Control"]
    assert "no-store" in history["Cache-Control"]
