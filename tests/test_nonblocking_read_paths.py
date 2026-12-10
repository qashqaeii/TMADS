"""Regression checks for cached read paths and background refresh."""
from unittest.mock import patch
import pytest
from django.urls import reverse
from django.core.cache import cache
from django.utils import timezone
from apps.accounts.models import User
from apps.campaigns.models import Campaign, TelegramAdvertisement


@pytest.mark.django_db
def test_treasury_cold_cache_never_calls_provider(settings):
    from apps.operations.treasury_cache import read_treasury
    settings.TELEGRAM_ADS_API_TOKEN = "test-only"
    with patch("apps.operations.views.TelegramAdsClient") as api:
        assert not read_treasury()["ok"]
        api.assert_not_called()


@pytest.mark.django_db
def test_treasury_failure_keeps_last_good_snapshot(settings):
    from apps.operations.treasury_cache import refresh_treasury, read_treasury
    settings.TELEGRAM_ADS_API_TOKEN = "test-only"
    with patch("apps.operations.views._fetch_telegram_ads_treasury", side_effect=[{"ok":True,"account_id":"1","currency":"TON","remaining":"12"}, {"ok":False}]):
        assert refresh_treasury()
        assert not refresh_treasury()
        assert read_treasury()["remaining"] == "12"
        settings.TELEGRAM_ADS_API_TOKEN = "different-test-token"
        assert not read_treasury()["ok"]


@pytest.mark.django_db
def test_live_stats_endpoint_queues_without_provider(client, customer_user):
    from apps.telegram_ads.tasks import task_refresh_customer_stats
    campaign = Campaign.objects.create(customer=customer_user.customer_profile, status=Campaign.Status.ACTIVE)
    TelegramAdvertisement.objects.create(campaign=campaign,remote_ad_id="101")
    client.force_login(customer_user)
    with patch.object(task_refresh_customer_stats,"apply_async") as publish, patch("apps.telegram_ads.services.sync.sync_advertisement_detail") as remote:
        result = client.post(reverse("campaigns:live_stats"), {"campaign_id":str(campaign.pk)})
        assert result.status_code == 200
        assert result.json()["reason"] == "queued"
        publish.assert_called_once()
        remote.assert_not_called()


@pytest.mark.django_db
def test_display_rate_cold_cache_does_not_fetch():
    from apps.finance.services.ton_equiv import resolve_ton_display_rate
    with patch("apps.finance.services.ton_exchange_rate.get_ui_rate_snapshot",return_value=None), patch("apps.finance.services.ton_exchange_rate.fetch_live_snapshot") as provider:
        assert resolve_ton_display_rate() == (None,"")
        provider.assert_not_called()
