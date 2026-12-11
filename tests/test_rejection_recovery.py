"""Offline tests for existing-ad correction, without spending or API calls."""
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign, AdCreative, CampaignTargeting, TelegramAdvertisement, RemoteAdOperation
from apps.campaigns import rejection_recovery as recovery
from apps.finance.models import AdvertisingOrder, WalletLedgerEntry, AccountFundingTransfer
from apps.notifications.models import Notification
from apps.policies.services.policy_versions import get_active_policy_version
from apps.policies.services.types import PolicyRunResult, PolicyFindingDTO
from apps.policies.constants import FindingSeverity
from apps.telegram_ads.models import TelegramAdsConnection
from apps.telegram_ads.services.account_connections import encrypt_access_token
from apps.telegram_ads.services.sync import _sync_campaign_from_remote
from apps.telegram_ads.services.manage_ad import execute_operation

pytestmark=pytest.mark.django_db
S=RemoteAdOperation.Status
TEXT="معرفی خدمات و امکانات کانال"


@pytest.fixture
def declined(customer_user,settings):
    settings.GRAMADS_REJECTION_RECOVERY_ENABLED=True
    settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED=True
    settings.TELEGRAM_ADS_WRITE_ENABLED=True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED=True
    settings.TELEGRAM_ADS_TOKEN_ENCRYPTION_KEY="rejection-test-key-"*4
    get_active_policy_version()
    conn=TelegramAdsConnection.objects.create(customer=customer_user.customer_profile,
        connection_type="customer_owned",status="connected",remote_account_id="own-account",
        currency="TON",encrypted_access_token=encrypt_access_token("customer-token"),
        token_fingerprint=sha256(b"customer-token").hexdigest())
    c=Campaign.objects.create(customer=customer_user.customer_profile,telegram_connection=conn,
        name="Test",objective="channel",destination="https://t.me/testchannel",target_type="channels",
        placement="channel_post",status="rejected",budget_currency="TON",account_budget_amount=2,
        ad_settings={"terms_accepted":True,"destination_rights_confirmed":True,
            "channel_active_confirmed":True,"profile_complete_confirmed":True})
    creative=AdCreative.objects.create(campaign=c,title="Test",ad_text="معرفی کانال!!!")
    CampaignTargeting.objects.create(campaign=c,config={"channel_ids":["@testchannel"]})
    raw={"ad_id":123,"status":"declined","text":creative.ad_text,"currency":"TON",
        "promote_url":c.destination,"remaining_budget":"2","decline_reason":{
            "text":"Editorial requirements","description_html":"<p>Text formatting.</p>"}}
    ad=TelegramAdvertisement.objects.create(campaign=c,remote_ad_id="123",remote_account_id="own-account",
        remote_status="declined",remote_status_raw=raw,detail_synced_at=timezone.now())
    c.refresh_from_db()
    return c,ad,creative


def policy(findings=None):
    return PolicyRunResult(findings=findings or [],policy_version_code=get_active_policy_version().code,
        submission_ready=True)


def queue(customer_user,declined):
    c,ad,creative=declined
    token=recovery.panel(c,actor=customer_user)["rejection"]["token"]
    assert token
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy()):
        op=recovery.enqueue(c.pk,actor=customer_user,token=token,text=TEXT)
        assert recovery.enqueue(c.pk,actor=customer_user,token=token,text=TEXT).pk==op.pk
    creative.refresh_from_db()
    assert creative.ad_text=="معرفی کانال!!!"
    return op


def provider(api,ad,*,status="in_review"):
    client=api.return_value
    client._uses_platform_token=False
    client.token="customer-token"
    client.get_account.return_value={"account_id":"own-account","currency":"TON"}
    after={**ad.remote_status_raw,"text":TEXT,"status":status}
    if status!="declined":
        after.pop("decline_reason",None)
    client.get_ad.side_effect=[ad.remote_status_raw,after]
    client.edit_advertisement.return_value=after
    return client,after


def test_reason_uses_documented_fields_and_sanitizes_html():
    report=recovery.reason({"decline_reason":{"text":"Editorial requirements","description_html":"<b>Text formatting</b>"}})
    assert report["category"]=="editorial" and report["details"]=="Text formatting"
    assert recovery.reason({"decline_reason":{"text":"Editorial requirements","description_html":"Prohibited destination"}})["category"]=="unknown"
    assert recovery.reason({"decline_reason":{"text":"Prohibited products"}})["category"]=="policy"
    assert recovery.reason({})["category"]=="unknown"


def test_single_existing_ad_edit_no_new_finance(customer_user,declined):
    c,ad,creative=declined
    op=queue(customer_user,declined)
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy()), patch.object(recovery,"campaign_client") as api:
        client,after=provider(api,ad)
        assert recovery.execute(op.pk)
        assert not recovery.execute(op.pk)
        client.edit_advertisement.assert_called_once_with("123",{"text":TEXT,"return_target":True})
        client.create_advertisement.assert_not_called()
        client.submit_ad_for_review.assert_not_called()
        client.increase_ad_budget.assert_not_called()
        client.decrease_ad_budget.assert_not_called()
        client.transfer_to_related_account.assert_not_called()
    c.refresh_from_db()
    creative.refresh_from_db()
    op.refresh_from_db()
    assert c.status==Campaign.Status.AWAITING_TELEGRAM and creative.ad_text==TEXT and op.status==S.COMPLETED
    assert TelegramAdvertisement.objects.filter(campaign=c).count()==1
    assert not AdvertisingOrder.objects.exists() and not WalletLedgerEntry.objects.exists() and not AccountFundingTransfer.objects.exists()


@pytest.mark.parametrize("risk",["gate","changed","policy","account","budget"])
def test_prewrite_risks_never_edit(customer_user,declined,settings,risk):
    c,ad,creative=declined
    op=queue(customer_user,declined)
    findings=[]
    if risk=="gate":
        settings.GRAMADS_REJECTION_RECOVERY_ENABLED=False
    elif risk=="changed":
        creative.ad_text="changed"
        creative.save(update_fields=["ad_text"])
    elif risk=="policy":
        findings=[PolicyFindingDTO(rule_id="test",severity=FindingSeverity.WARNING,message_fa="test")]
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy(findings)), patch.object(recovery,"campaign_client") as api:
        client,_=provider(api,ad)
        if risk=="account":
            client.get_account.return_value={"account_id":"wrong","currency":"TON"}
        elif risk=="budget":
            client.get_ad.side_effect=[{**ad.remote_status_raw,"remaining_budget":"0"}]
        assert not recovery.execute(op.pk)
        client.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status==S.REJECTED


def test_ambiguous_edit_is_read_only_recovered(customer_user,declined):
    c,ad,creative=declined
    op=queue(customer_user,declined)
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy()), patch.object(recovery,"campaign_client") as api:
        client,after=provider(api,ad)
        client.edit_advertisement.side_effect=TimeoutError
        assert not recovery.execute(op.pk)
        assert not recovery.execute(op.pk)
        op.refresh_from_db()
        assert op.status==S.UNCERTAIN
        RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now()-timedelta(minutes=6))
        client.get_ad.side_effect=[after]
        assert recovery.reconcile(op.pk)
        client.edit_advertisement.assert_called_once()
    op.refresh_from_db()
    assert op.status==S.COMPLETED


def test_ready_for_review_does_not_send_second_write(customer_user,declined):
    c,ad,creative=declined
    op=queue(customer_user,declined)
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy()), patch.object(recovery,"campaign_client") as api:
        client,_=provider(api,ad,status="ready_for_review")
        assert recovery.execute(op.pk)
        client.submit_ad_for_review.assert_not_called()
    c.refresh_from_db()
    assert recovery.panel(c)["rejection"]["ready"]
    assert recovery.ready_review().filter(pk=op.pk).exists()


def test_non_editorial_and_internal_rejection_not_eligible(customer_user,declined):
    c,ad,creative=declined
    ad.remote_status_raw["decline_reason"]={"text":"Prohibited products"}
    ad.save(update_fields=["remote_status_raw"])
    assert not recovery.panel(c,actor=customer_user)["rejection"]["token"]
    internal=Campaign.objects.create(customer=c.customer,status=Campaign.Status.REJECTED)
    assert recovery.panel(internal,actor=customer_user)["rejection"]["internal"]


def test_owner_post_only_and_manager_no_bypass(client,customer_user,declined):
    c,ad,creative=declined
    token=recovery.panel(c,actor=customer_user)["rejection"]["token"]
    other=User.objects.create_user(username="rejection-other",role=User.Role.CUSTOMER)
    with pytest.raises(PermissionDenied):
        recovery.enqueue(c.pk,actor=other,token=token,text=TEXT)
    client.force_login(customer_user)
    url=reverse("campaigns:rejection_correct",args=[c.pk])
    assert client.get(url).status_code==405
    assert client.post(url,{"token":token,"text":TEXT}).status_code==302
    assert not recovery.rows().exists()
    op=queue(customer_user,declined)
    manager=User.objects.create_user(username="rejection-manager",role=User.Role.ADMIN)
    with pytest.raises(ValueError):
        execute_operation(op.pk,actor=manager)


def test_decline_transition_notifies_once(declined):
    c,ad,creative=declined
    c.status=Campaign.Status.AWAITING_TELEGRAM
    c.save(update_fields=["status"])
    _sync_campaign_from_remote(ad)
    _sync_campaign_from_remote(ad)
    assert Notification.objects.filter(customer=c.customer,related_campaign_id=c.pk,
        title="تبلیغ توسط تلگرام رد شد").count()==1


def test_financial_lock_blocks_correction(customer_user,declined):
    c,ad,creative=declined
    AdvertisingOrder.objects.create(customer=c.customer,campaign_id=c.pk,status="submitting")
    assert not recovery.panel(c,actor=customer_user)["rejection"]["token"]


def test_stale_write_fence_never_replays(customer_user,declined):
    c,ad,creative=declined
    op=queue(customer_user,declined)
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**kw:policy()):
        assert recovery._claim(op.pk)
        recovery._mark(op.pk,ad.remote_status_raw)
    RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now()-timedelta(hours=1))
    with patch.object(recovery,"campaign_client") as api:
        recovery.process_next()
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status==S.UNCERTAIN
