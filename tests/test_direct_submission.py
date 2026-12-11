from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from unittest.mock import patch
import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign, AdCreative, CampaignTargeting, DirectCampaignSubmission, TelegramAdvertisement
from apps.campaigns import direct_submission as direct
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, WalletLedgerEntry
from apps.policies.services.policy_versions import get_active_policy_version
from apps.policies.services.types import PolicyRunResult, PolicyFindingDTO
from apps.policies.constants import FindingSeverity
from apps.telegram_ads.models import TelegramAdsConnection
from apps.telegram_ads.services.account_connections import encrypt_access_token
from apps.telegram_ads.services.submission import submit_campaign_to_telegram

pytestmark=pytest.mark.django_db
S=DirectCampaignSubmission.State


@pytest.fixture
def ready(customer_user,settings):
    settings.GRAMADS_DIRECT_SELF_SERVICE_ENABLED=True
    settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED=True
    settings.TELEGRAM_ADS_WRITE_ENABLED=True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED=True
    settings.TELEGRAM_ADS_TOKEN_ENCRYPTION_KEY="direct-test-key-"*4
    get_active_policy_version()
    conn=TelegramAdsConnection.objects.create(customer=customer_user.customer_profile,
        connection_type="customer_owned",status="connected",remote_account_id="direct-account",
        currency="TON",encrypted_access_token=encrypt_access_token("customer-token"),
        token_fingerprint=sha256(b"customer-token").hexdigest())
    c=Campaign.objects.create(customer=customer_user.customer_profile,telegram_connection=conn,
        name="Direct test",objective="channel",destination="https://t.me/testchannel",
        target_type="search",placement="search_result",status="ready_for_submission",
        budget_currency="TON",account_budget_amount=Decimal("2"),account_daily_budget_limit=Decimal("1"),
        cpm_bid=Decimal("0.5"),ad_settings={"terms_accepted":True,"destination_rights_confirmed":True,
        "channel_active_confirmed":True,"profile_complete_confirmed":True})
    AdCreative.objects.create(campaign=c,title="Test",ad_text="معرفی کانال")
    CampaignTargeting.objects.create(campaign=c,config={"search_queries":["test"]})
    c.refresh_from_db()
    return c


def queue(user,c):
    c.refresh_from_db()
    token=direct.panel(c)["direct_token"]
    assert token
    return direct.enqueue(actor=user,campaign_id=c.pk,token=token)


def policy(findings=None):
    return PolicyRunResult(findings=findings or [],policy_version_code=get_active_policy_version().code,
                           submission_ready=True)


def test_owner_consent_queue_once_and_no_wallet(customer_user,ready):
    with patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        token=direct.panel(ready)["direct_token"]
        job=direct.enqueue(actor=customer_user,campaign_id=ready.pk,token=token)
        assert direct.enqueue(actor=customer_user,campaign_id=ready.pk,token=token).pk==job.pk
        submit.assert_not_called()
    assert not AdvertisingOrder.objects.exists()
    assert not AccountFundingTransfer.objects.exists()
    assert not WalletLedgerEntry.objects.exists()
    assert ready.policy_acceptances.filter(acceptance_text_fa=direct.CONSENT).count()==1


def test_owner_and_stale_confirmation(customer_user,ready):
    token=direct.panel(ready)["direct_token"]
    other=User.objects.create_user(username="direct-other",role=User.Role.CUSTOMER)
    with pytest.raises(PermissionDenied):
        direct.enqueue(actor=other,campaign_id=ready.pk,token=token)
    ready.account_budget_amount=Decimal("3")
    ready.save(update_fields=["account_budget_amount"])
    with pytest.raises(ValueError):
        direct.enqueue(actor=customer_user,campaign_id=ready.pk,token=token)
    assert not DirectCampaignSubmission.objects.exists()


def test_post_only(client,customer_user,ready):
    client.force_login(customer_user)
    url=reverse("campaigns:direct_submit",args=[ready.pk])
    assert client.get(url).status_code==405
    assert client.post(url,{"token":direct.panel(ready)["direct_token"]}).status_code==302
    assert not DirectCampaignSubmission.objects.exists()
    assert client.post(url,{"token":direct.panel(ready)["direct_token"],"confirm_direct":"1"}).status_code==302
    assert DirectCampaignSubmission.objects.count()==1


@pytest.mark.parametrize("risk",["disabled","changed","order","warning","expired"])
def test_prewrite_failure_never_creates(customer_user,ready,settings,risk):
    job=queue(customer_user,ready)
    findings=[]
    if risk=="disabled":
        settings.GRAMADS_DIRECT_SELF_SERVICE_ENABLED=False
    elif risk=="changed":
        ready.creatives.update(ad_text="changed")
    elif risk=="order":
        AdvertisingOrder.objects.create(customer=ready.customer,campaign_id=ready.pk)
    elif risk=="warning":
        findings=[PolicyFindingDTO(rule_id="test",severity=FindingSeverity.WARNING,message_fa="test")]
    else:
        DirectCampaignSubmission.objects.filter(pk=job.pk).update(requested_at=timezone.now()-timedelta(hours=1))
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**k:policy(findings)), \
         patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        assert direct.process_next() in {S.RETRY,S.REVIEW}
        submit.assert_not_called()
    job.refresh_from_db()
    assert job.write_at is None
    assert not WalletLedgerEntry.objects.exists()


def test_existing_submission_path_no_funding(customer_user,ready):
    job=queue(customer_user,ready)
    def create(c,**kwargs):
        assert kwargs["direct_job_id"]==job.pk
        TelegramAdvertisement.objects.create(campaign=c,remote_ad_id="123",remote_account_id="direct-account")
    with patch("apps.policies.services.preflight.evaluate_campaign",side_effect=lambda *a,**k:policy()), \
         patch("apps.telegram_ads.services.submission.campaign_client") as client, \
         patch("apps.telegram_ads.services.submission._validate_targets_and_catalog"), \
         patch("apps.telegram_ads.services.submission.campaign_account_snapshot",return_value={"currency":"TON","remaining_budget":Decimal("10")}), \
         patch("apps.telegram_ads.services.submission.execute_create_ad",side_effect=create) as execute, \
         patch("apps.telegram_ads.services.submission._fund_platform_managed_account") as fund:
        client.return_value.resolve_target_channel.return_value={"channel_id":-100123}
        assert direct.process_next()==S.SENT
        assert direct.process_next()=="idle"
        execute.assert_called_once()
        fund.assert_not_called()
    ready.refresh_from_db()
    job.refresh_from_db()
    assert ready.status==Campaign.Status.AWAITING_TELEGRAM and job.write_at
    assert not AdvertisingOrder.objects.exists() and not WalletLedgerEntry.objects.exists()


def test_stale_after_write_is_never_replayed(customer_user,ready):
    job=queue(customer_user,ready)
    direct._claim(job.pk)
    DirectCampaignSubmission.objects.filter(pk=job.pk).update(claimed_at=timezone.now()-timedelta(hours=1),write_at=timezone.now())
    ready.status=Campaign.Status.SUBMITTING
    ready.save(update_fields=["status"])
    with patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        direct.process_next()
        submit.assert_not_called()
    job.refresh_from_db()
    ready.refresh_from_db()
    assert job.state==S.UNCERTAIN and ready.status==Campaign.Status.RECONCILIATION
    assert not direct.panel(ready)["direct_token"]


def test_legacy_staff_path_cannot_bypass_customer_consent(ready):
    with pytest.raises(ValueError):
        submit_campaign_to_telegram(ready)
