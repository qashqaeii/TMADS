from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai.provider import AiError
from apps.ai.features import analyze_campaign
from apps.campaigns.advisor_report import local_report
from apps.campaigns.analytics import aggregate_campaign_metrics
from apps.campaigns.models import Campaign, TelegramAdvertisement, RemoteAdOperation
from apps.finance.models import WalletLedgerEntry


@pytest.fixture
def campaign_ad(customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        status=Campaign.Status.ACTIVE, objective=Campaign.Objective.BOT,
        name="Advisor test")
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="123",
        detail_synced_at=timezone.now(),
        remote_status_raw={"views":5000,"clicks":40,"actions":0,"action_type":"bot_start",
                           "currency":"TON","spent_budget":"9","remaining_budget":"1","status":"active"})
    return campaign, ad


@pytest.mark.django_db
def test_free_report_prioritizes_verified_actions(campaign_ad):
    campaign, ad = campaign_ad
    with patch("apps.ai.gateway.complete") as provider:
        result = local_report(campaign, aggregate_campaign_metrics(campaign))
        provider.assert_not_called()
    assert result["state"] == "fresh"
    assert result["actions"][0]["id"] == "destination_review"
    assert any(a["id"] == "budget_review" for a in result["actions"])
    assert not RemoteAdOperation.objects.exists()
    assert not WalletLedgerEntry.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("age,state", [(None,"unknown"),(16,"stale"),(-1,"unknown")])
def test_unverified_report_never_calls_paid_provider(campaign_ad, age, state):
    campaign, ad = campaign_ad
    ad.detail_synced_at = None if age is None else timezone.now()-timedelta(minutes=age)
    ad.save(update_fields=["detail_synced_at"])
    assert local_report(campaign, aggregate_campaign_metrics(campaign))["state"] == state
    with patch("apps.ai.features.run") as run:
        with pytest.raises(AiError, match="unverified_analysis"):
            analyze_campaign(campaign.customer, campaign)
        run.assert_not_called()


@pytest.mark.django_db
def test_unknown_action_not_inferred_as_zero(campaign_ad):
    campaign, ad = campaign_ad
    ad.remote_status_raw.pop("action_type")
    ad.save(update_fields=["remote_status_raw"])
    report = local_report(campaign, aggregate_campaign_metrics(campaign))
    assert all(item["id"] != "destination_review" for item in report["actions"])
    assert report["metrics"][2]["value"] is None


@pytest.mark.django_db
def test_historical_is_labelled(campaign_ad):
    campaign, ad = campaign_ad
    campaign.status = Campaign.Status.PAUSED
    ad.detail_synced_at = timezone.now()-timedelta(days=1)
    ad.save(update_fields=["detail_synced_at"])
    assert local_report(campaign, aggregate_campaign_metrics(campaign))["state"] == "historical"


@pytest.mark.django_db
def test_free_report_visible_without_ai_credentials(client, customer_user, campaign_ad):
    campaign, ad = campaign_ad
    client.force_login(customer_user)
    with patch("apps.ai.provider.available", return_value=False):
        response = client.get(reverse("campaigns:detail", args=[campaign.pk]))
    assert response.status_code == 200
    assert "راهنمای عملکرد تبلیغ" in response.content.decode()
    assert "دریافت تحلیل اختصاصی" not in response.content.decode()


@pytest.mark.django_db
def test_advisor_draft_repeat_is_idempotent(client, customer_user, campaign_ad):
    campaign, ad = campaign_ad
    client.force_login(customer_user)
    url = reverse("campaigns:duplicate", args=[campaign.pk])
    data = {"advisor_action":"targeting_review", "advisor_request_id":str(uuid4())}
    first = client.post(url, data)
    second = client.post(url, data)
    assert first.status_code == second.status_code == 200
    assert first.json()["url"] == second.json()["url"]
    assert Campaign.objects.filter(customer=campaign.customer).count() == 2
    assert client.post(url, {**data, "advisor_action":"delivery_review"}).status_code == 409
    campaign.refresh_from_db()
    assert campaign.status == Campaign.Status.ACTIVE
    assert not RemoteAdOperation.objects.exists()
