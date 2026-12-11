from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns import automation, smart_management as smart
from apps.campaigns.models import Campaign, CampaignSmartManagement, CampaignAutomationRule, RemoteAdOperation, TelegramAdvertisement
from apps.notifications.models import Notification
from apps.telegram_ads.models import TelegramAdsConnection
from apps.telegram_ads.services.manage_ad import execute_customer_settings


@pytest.fixture
def linked(customer_user, settings):
    settings.GRAMADS_CAMPAIGN_MONITORING_ENABLED = True
    settings.GRAMADS_SMART_AUTO_PAUSE_ENABLED = True
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    conn = TelegramAdsConnection.objects.create(customer=customer_user.customer_profile,
        connection_type="customer_owned", remote_account_id="smart-child", currency="TON",
        encrypted_access_token="test", token_fingerprint="e"*64)
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        telegram_connection=conn, status=Campaign.Status.ACTIVE)
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="91",
        remote_account_id="smart-child", detail_synced_at=timezone.now(),
        remote_status_raw={"status":"active","is_paused":False,"currency":"TON","views":6000,
            "clicks":10,"actions":2,"action_type":"join","remaining_budget":"0.5"})
    return campaign, ad


def enable(campaign, actor, mode="auto"):
    return smart.set_mode(campaign.pk, actor=actor, mode=mode)


def observe(ad, **changes):
    ad.remote_status_raw = {**ad.remote_status_raw, **changes}
    ad.detail_synced_at = timezone.now()
    ad.save(update_fields=["remote_status_raw", "detail_synced_at"])


def queue_pause(campaign, ad, actor):
    profile = enable(campaign, actor)
    observe(ad, clicks=110)
    rule = campaign.automation_rules.get(kind=smart.Kind.NO_ACTIONS)
    with patch("apps.telegram_ads.services.operation_queue.dispatch_after_commit"):
        automation.evaluate_rule(rule.pk)
    profile.refresh_from_db()
    return profile, RemoteAdOperation.objects.get(pk=profile.auto_operation_id)


@pytest.mark.django_db
def test_inline_fragment_owner_only_and_default_off(client, customer_user, linked):
    campaign, ad = linked
    url = reverse("campaigns:smart_management", args=[campaign.pk])
    client.force_login(customer_user)
    response = client.get(url, HTTP_X_GRAMADS_SMART="1")
    assert response.status_code == 200 and "مدیریت هوشمند تبلیغ" in response.content.decode()
    assert not CampaignSmartManagement.objects.exists()
    response = client.post(url, {"mode":"suggest"}, HTTP_X_GRAMADS_SMART="1")
    assert response.status_code == 200
    assert CampaignSmartManagement.objects.get(campaign=campaign).mode == "suggest"
    assert campaign.automation_rules.filter(enabled=True).count() == 3
    other = User.objects.create_user(username="smart-other", password="x")
    client.force_login(other)
    assert client.post(url, {"mode":"off"}, HTTP_X_GRAMADS_SMART="1").status_code == 404


@pytest.mark.django_db
def test_suggest_mode_never_queues_and_emits_local_alert(customer_user, linked):
    campaign, ad = linked
    enable(campaign, customer_user, "suggest")
    rule = campaign.automation_rules.get(kind=smart.Kind.LOW_REMAINING)
    before = Notification.objects.filter(customer=campaign.customer).count()
    automation.evaluate_rule(rule.pk)
    assert Notification.objects.filter(customer=campaign.customer).count() == before + 1
    assert smart.panel_context(campaign)["smart_suggestions"]
    assert not RemoteAdOperation.objects.exists()


@pytest.mark.django_db
def test_automatic_gate_is_required(customer_user, linked, settings):
    campaign, ad = linked
    settings.GRAMADS_SMART_AUTO_PAUSE_ENABLED = False
    with pytest.raises(ValueError):
        enable(campaign, customer_user)
    assert not CampaignSmartManagement.objects.exists()


@pytest.mark.django_db
def test_pause_requires_new_clicks_and_no_additional_action(customer_user, linked):
    campaign, ad = linked
    profile = enable(campaign, customer_user)
    rule = campaign.automation_rules.get(kind=smart.Kind.NO_ACTIONS)
    observe(ad, clicks=109)
    automation.evaluate_rule(rule.pk)
    assert not RemoteAdOperation.objects.exists()
    observe(ad, clicks=110, actions=3)
    automation.evaluate_rule(rule.pk, now=timezone.now()+timedelta(minutes=5, seconds=1))
    assert not RemoteAdOperation.objects.exists()


@pytest.mark.django_db
def test_only_one_pause_and_revocation(customer_user, linked):
    campaign, ad = linked
    profile, op = queue_pause(campaign, ad, customer_user)
    assert op.action == RemoteAdOperation.Action.PAUSE
    assert op.result_payload["dispatch"] == "self_service_v1"
    assert op.result_payload["smart_pause"]["revision"] == profile.revision
    assert op.request_payload == {}
    rule = campaign.automation_rules.get(kind=smart.Kind.NO_ACTIONS)
    automation.evaluate_rule(rule.pk, now=timezone.now()+timedelta(minutes=6))
    assert RemoteAdOperation.objects.count() == 1
    enable(campaign, customer_user, "off")
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.REJECTED
    assert not campaign.automation_rules.filter(enabled=True).exists()
    with pytest.raises(ValueError):
        smart.authorize_smart_pause(campaign, op)


@pytest.mark.django_db
def test_live_changed_condition_blocks_write(customer_user, linked):
    campaign, ad = linked
    profile, op = queue_pause(campaign, ad, customer_user)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_ad.return_value = {**ad.remote_status_raw, "ad_id":91,"actions":3}
        from apps.telegram_ads.exceptions import TelegramAdsError
        with pytest.raises(TelegramAdsError):
            execute_customer_settings(op.pk, actor=customer_user)
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.REJECTED


@pytest.mark.django_db
def test_confirmed_auto_pause_uses_existing_queue_executor(customer_user, linked):
    campaign, ad = linked
    profile, op = queue_pause(campaign, ad, customer_user)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_ad.side_effect = [
            {**ad.remote_status_raw, "ad_id":91},
            {**ad.remote_status_raw, "ad_id":91, "status":"stopped","is_paused":True},
        ]
        result = execute_customer_settings(op.pk, actor=customer_user)
        api.return_value.edit_advertisement.assert_called_once_with("91", {"is_paused":True})
        assert result.status == RemoteAdOperation.Status.COMPLETED
    assert RemoteAdOperation.objects.count() == 1
