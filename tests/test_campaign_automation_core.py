from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns import automation as auto
from apps.campaigns.models import (
    Campaign, CampaignAutomationDecision, CampaignAutomationRule, RemoteAdOperation, TelegramAdvertisement,
)
from apps.finance.models import AdvertisingOrder
from apps.telegram_ads.models import TelegramAdsConnection


@pytest.fixture
def linked_campaign(customer_user, settings):
    settings.GRAMADS_CAMPAIGN_MONITORING_ENABLED = True
    conn = TelegramAdsConnection.objects.create(
        customer=customer_user.customer_profile,
        connection_type=TelegramAdsConnection.Type.CUSTOMER_OWNED,
        status=TelegramAdsConnection.Status.CONNECTED,
        remote_account_id="monitor-account", currency="TON",
        encrypted_access_token="test", token_fingerprint="b"*64,
    )
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        telegram_connection=conn, status=Campaign.Status.ACTIVE)
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="88",
        remote_account_id=conn.remote_account_id, detail_synced_at=timezone.now(),
        remote_status_raw={"status":"active","currency":"TON","views":5000,"clicks":5,
                           "actions":0,"action_type":"join","remaining_budget":"0.5"})
    return campaign, ad


def ctr_rule(campaign, actor, **kwargs):
    return auto.configure_rule(campaign.pk, actor=actor, kind=auto.Kind.LOW_CTR,
        config={"threshold_pct":"0.2","min_impressions":1000}, **kwargs)


@pytest.mark.django_db
def test_owner_only_and_monitor_only(customer_user, linked_campaign):
    campaign, ad = linked_campaign
    other = User.objects.create_user(username="other-monitor", password="x")
    with pytest.raises(PermissionDenied):
        ctr_rule(campaign, other, enabled=True)
    with pytest.raises(ValueError):
        ctr_rule(campaign, customer_user, mode="automatic", enabled=True)
    with pytest.raises(ValueError):
        auto.configure_rule(campaign.pk, actor=customer_user, kind="increase_budget", config={}, enabled=True)
    assert CampaignAutomationRule.objects.count() == 0


@pytest.mark.django_db
def test_default_disabled_and_global_gate(customer_user, linked_campaign, settings):
    campaign, ad = linked_campaign
    rule = ctr_rule(campaign, customer_user)
    assert not rule.enabled
    assert auto.evaluate_rule(rule.pk) is None
    rule = ctr_rule(campaign, customer_user, enabled=True)
    settings.GRAMADS_CAMPAIGN_MONITORING_ENABLED = False
    assert auto.evaluate_rule(rule.pk) is None
    assert auto.evaluate_due_rules()["evaluated"] == 0
    assert CampaignAutomationDecision.objects.count() == 0


@pytest.mark.django_db
def test_transitions_and_repeat_evaluations(customer_user, linked_campaign):
    campaign, ad = linked_campaign
    rule = ctr_rule(campaign, customer_user, enabled=True)
    now = timezone.now()
    with patch("apps.telegram_ads.services.manage_ad._execute_operation") as execute, \
         patch("apps.telegram_ads.services.account_connections.campaign_client") as client:
        first = auto.evaluate_rule(rule.pk, now=now)
        assert first.outcome == auto.Outcome.MATCHED
        assert first.evidence["ctr_pct"] == "0.1000"
        assert first.recommendation == "review_performance"
        assert auto.evaluate_rule(rule.pk, now=now) is None
        assert auto.evaluate_rule(rule.pk, now=now+timedelta(minutes=5)).outcome == auto.Outcome.MATCHED
        assert rule.decisions.count() == 1
        ad.remote_status_raw = {**ad.remote_status_raw, "clicks":50}
        ad.detail_synced_at = now+timedelta(minutes=10)
        ad.save(update_fields=["remote_status_raw","detail_synced_at"])
        assert auto.evaluate_rule(rule.pk, now=now+timedelta(minutes=10)).outcome == auto.Outcome.CLEAR
        assert rule.decisions.count() == 2
        execute.assert_not_called()
        client.assert_not_called()
    assert not RemoteAdOperation.objects.exists()


@pytest.mark.django_db
def test_revision_resets_state_and_keeps_history(customer_user, linked_campaign):
    campaign, ad = linked_campaign
    rule = ctr_rule(campaign, customer_user, enabled=True)
    auto.evaluate_rule(rule.pk)
    updated = auto.configure_rule(campaign.pk, actor=customer_user, kind=auto.Kind.LOW_CTR,
        config={"threshold_pct":"0.3","min_impressions":1000}, enabled=True)
    assert updated.pk == rule.pk and updated.revision == 2 and updated.last_evaluated_at is None
    auto.evaluate_rule(rule.pk)
    assert set(rule.decisions.values_list("rule_revision", flat=True)) == {1,2}


@pytest.mark.django_db
@pytest.mark.parametrize("stamp", ["missing", "old", "future"])
def test_unverified_observations_skipped(customer_user, linked_campaign, stamp):
    campaign, ad = linked_campaign
    now = timezone.now()
    ad.detail_synced_at = {"missing":None,"old":now-timedelta(minutes=16),"future":now+timedelta(minutes=1)}[stamp]
    ad.save(update_fields=["detail_synced_at"])
    rule = ctr_rule(campaign, customer_user, enabled=True)
    result = auto.evaluate_rule(rule.pk, now=now)
    assert result.outcome == auto.Outcome.SKIPPED and result.reason == "stale_or_unknown_data"


@pytest.mark.django_db
def test_missing_metrics_not_zero(linked_campaign):
    campaign, ad = linked_campaign
    ad.remote_status_raw = {"currency":"TON","views":5000}
    now = timezone.now()
    result = auto.evaluate_observation(auto.Kind.LOW_CTR, {"threshold_pct":"1","min_impressions":100}, ad, now=now)
    assert result.outcome == auto.Outcome.SKIPPED
    result = auto.evaluate_observation(auto.Kind.LOW_REMAINING, {"threshold_ton":"1"}, ad, now=now)
    assert result.outcome == auto.Outcome.SKIPPED
    ad.remote_status_raw = {"currency":"EUR","remaining_budget":"0"}
    assert auto.evaluate_observation(auto.Kind.LOW_REMAINING, {"threshold_ton":"1"}, ad, now=now).outcome == auto.Outcome.SKIPPED


@pytest.mark.django_db
def test_no_actions_requires_known_event_and_min_clicks(linked_campaign):
    campaign, ad = linked_campaign
    now = timezone.now()
    ad.remote_status_raw = {"clicks":100,"actions":0,"currency":"TON"}
    config = {"min_clicks":100}
    assert auto.evaluate_observation(auto.Kind.NO_ACTIONS, config, ad, now=now).outcome == auto.Outcome.SKIPPED
    ad.remote_status_raw["action_type"] = "join"
    assert auto.evaluate_observation(auto.Kind.NO_ACTIONS, config, ad, now=now).outcome == auto.Outcome.MATCHED


@pytest.mark.django_db
@pytest.mark.parametrize("blocker,reason", [
    ("open","open_remote_operation"),("financial","financial_lock"),
    ("ambiguous","ambiguous_ad"),("binding","unverified_account"),("hidden","campaign_not_eligible"),
])
def test_blocked_campaigns(customer_user, linked_campaign, blocker, reason):
    campaign, ad = linked_campaign
    rule = ctr_rule(campaign, customer_user, enabled=True)
    if blocker == "open":
        RemoteAdOperation.objects.create(advertisement=ad, action=RemoteAdOperation.Action.PAUSE)
    elif blocker == "financial":
        AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk, status=AdvertisingOrder.Status.SUBMITTING)
    elif blocker == "ambiguous":
        TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="99", remote_account_id=ad.remote_account_id)
    elif blocker == "binding":
        ad.remote_account_id = "different"
        ad.save(update_fields=["remote_account_id"])
    else:
        campaign.customer_hidden_at = timezone.now()
        campaign.save(update_fields=["customer_hidden_at"])
    result = auto.evaluate_rule(rule.pk)
    assert result.outcome == auto.Outcome.SKIPPED and result.reason == reason


@pytest.mark.django_db
def test_due_batch_is_bounded(customer_user, linked_campaign, monkeypatch):
    campaign, ad = linked_campaign
    ctr_rule(campaign, customer_user, enabled=True)
    auto.configure_rule(campaign.pk, actor=customer_user, kind=auto.Kind.LOW_REMAINING,
        config={"threshold_ton":"1"}, enabled=True)
    monkeypatch.setattr(auto, "BATCH_SIZE", 1)
    assert auto.evaluate_due_rules()["evaluated"] == 1
    assert auto.evaluate_due_rules()["evaluated"] == 1
    assert auto.evaluate_due_rules()["evaluated"] == 0


@pytest.mark.parametrize("config", [{"threshold_pct":"NaN","min_impressions":100},
    {"threshold_pct":True,"min_impressions":100},{"threshold_pct":"0.2","min_impressions":0},
    {"threshold_pct":"0.2","min_impressions":100,"action":"increase_budget"}])
def test_invalid_config_rejected(config):
    with pytest.raises(ValueError):
        auto.validate_config(auto.Kind.LOW_CTR, config)
