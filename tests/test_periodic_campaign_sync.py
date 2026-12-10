from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.campaigns.models import Campaign, TelegramAdvertisement, RemoteAdOperation
from apps.telegram_ads.services import sync, sync_scheduler
from tests.test_remote_ad_management import setup_ad


@pytest.mark.django_db
def test_detail_records_success_and_external_settings(customer_user):
    campaign, ad = setup_ad(customer_user)
    with patch.object(sync, "campaign_client") as api:
        api.return_value.get_ad.return_value = {"ad_id": 101, "status": "active", "currency": "TON", "cpm": "0.60"}
        assert sync.sync_advertisement_detail(ad)
        api.return_value.edit_advertisement.assert_not_called()
    ad.refresh_from_db()
    campaign.refresh_from_db()
    assert ad.detail_synced_at is not None
    assert str(campaign.cpm_bid) == "0.60" or float(campaign.cpm_bid) == 0.6


@pytest.mark.django_db
def test_late_detail_cannot_overwrite_newer_write(customer_user):
    campaign, ad = setup_ad(customer_user)
    def delayed(*args, **kwargs):
        changed = TelegramAdvertisement.objects.get(pk=ad.pk)
        changed.remote_status_raw = {"status": "active", "cpm": "0.70"}
        changed.save(update_fields=["remote_status_raw", "updated_at"])
        return {"ad_id": 101, "status": "active", "currency": "TON", "cpm": "0.60"}
    with patch.object(sync, "campaign_client") as api:
        api.return_value.get_ad.side_effect = delayed
        assert not sync.sync_advertisement_detail(ad)
    ad.refresh_from_db()
    assert ad.remote_status_raw["cpm"] == "0.70"
    assert ad.detail_synced_at is None


@pytest.mark.django_db
def test_detail_skips_open_uncertain_operation(customer_user):
    campaign, ad = setup_ad(customer_user)
    RemoteAdOperation.objects.create(advertisement=ad, action="edit_cpm", status="uncertain")
    with patch.object(sync, "campaign_client") as api:
        assert not sync.sync_advertisement_detail(ad)
        api.assert_not_called()


@pytest.mark.django_db
def test_scheduler_attempt_backoff_and_fairness(customer_user):
    campaign, ad = setup_ad(customer_user)
    with patch.object(sync_scheduler, "sync_advertisement_detail", return_value=False) as read:
        sync_scheduler.run_due_sync("detail")
        sync_scheduler.run_due_sync("detail")
        read.assert_called_once()
    ad.refresh_from_db()
    assert ad.detail_attempted_at and not ad.detail_synced_at
    assert not sync_scheduler.due_ads("detail", timezone.now()).exists()
    assert sync_scheduler.due_ads("detail", timezone.now() + timedelta(minutes=6)).exists()


@pytest.mark.django_db
def test_old_daily_response_cannot_replace_newer_snapshot(customer_user):
    from datetime import datetime, timezone as dt_timezone
    from apps.campaigns.models import CampaignStatisticsSnapshot
    campaign, ad = setup_ad(customer_user)
    ts = int(datetime(2026, 1, 5, tzinfo=dt_timezone.utc).timestamp())
    def delayed(*args, **kwargs):
        TelegramAdvertisement.objects.filter(pk=ad.pk).update(stats_synced_at=timezone.now() + timedelta(seconds=1))
        return {"items": [{"from_time": ts, "views": 10}]}
    with patch.object(sync, "campaign_client") as api:
        api.return_value.get_ad_statistics.side_effect = delayed
        assert sync.sync_ad_statistics_for(ad, days=7) == 0
    assert not CampaignStatisticsSnapshot.objects.filter(advertisement=ad).exists()


@pytest.mark.django_db
def test_failed_daily_response_does_not_mark_fresh(customer_user):
    from apps.telegram_ads.exceptions import TelegramAdsError
    campaign, ad = setup_ad(customer_user)
    with patch.object(sync, "campaign_client") as api:
        api.return_value.get_ad_statistics.return_value = {"unexpected": True}
        with pytest.raises(TelegramAdsError):
            sync.sync_ad_statistics_for(ad, days=7)
    ad.refresh_from_db()
    assert ad.stats_synced_at is None
