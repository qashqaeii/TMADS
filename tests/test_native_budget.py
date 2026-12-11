"""Offline account-native budget execution and recovery."""
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from unittest.mock import patch

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign, CampaignStatusHistory, RemoteAdOperation, TelegramAdvertisement
from apps.finance import native_budget as native
from apps.finance.budget_management import preview_budget, submit_budget_proposal
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, WalletLedgerEntry
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection
from apps.telegram_ads.services.account_connections import encrypt_access_token
from apps.telegram_ads.services.manage_ad import execute_operation

pytestmark=pytest.mark.django_db
S=RemoteAdOperation.Status


@pytest.fixture
def direct(customer_user,settings):
    settings.GRAMADS_NATIVE_BUDGET_ENABLED=True
    settings.GRAMADS_AUTO_MANAGED_DECREASE_ENABLED=True
    settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED=True
    settings.TELEGRAM_ADS_WRITE_ENABLED=True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED=True
    settings.TELEGRAM_ADS_TOKEN_ENCRYPTION_KEY="native-budget-test-key-"*3
    customer=customer_user.customer_profile
    conn=TelegramAdsConnection.objects.create(customer=customer,connection_type="customer_owned",
        status="connected",remote_account_id="own-account",currency="EUR",
        encrypted_access_token=encrypt_access_token("own-token"),token_fingerprint=sha256(b"own-token").hexdigest())
    c=Campaign.objects.create(customer=customer,telegram_connection=conn,status=Campaign.Status.PAUSED,
        budget_currency="EUR")
    ad=TelegramAdvertisement.objects.create(campaign=c,remote_ad_id="77",remote_account_id="own-account",
        remote_status_raw={"currency":"EUR","status":"on_hold","remaining_budget":"5","is_paused":True})
    history=CampaignStatusHistory.objects.create(campaign=c,from_status="active",to_status="paused")
    CampaignStatusHistory.objects.filter(pk=history.pk).update(created_at=timezone.now()-timedelta(minutes=15))
    return c,ad


def queue(c,actor,action="increase_budget",value="2.00"):
    data,token=preview_budget(c,actor=actor,action=action,value=value)
    assert data["native"] and data["automatic_execution"]
    assert "quote" not in data and "amount_ton" not in data
    with patch("apps.finance.automatic_budget.dispatch_after_commit"):
        op=submit_budget_proposal(c.pk,actor=actor,token=token)
        assert submit_budget_proposal(c.pk,actor=actor,token=token).pk==op.pk
    return op


def account(currency="EUR",remaining="10",identity="own-account"):
    return {"account_id":identity,"currency":currency,"remaining_budget":remaining}


def ad_state(currency="EUR",remaining="5"):
    return {"ad_id":77,"currency":currency,"remaining_budget":remaining,"status":"on_hold","is_paused":True}


def configure(api,*,currency="EUR",identity="own-account",before="10",after="8",ad_after="7",managed=False):
    client=api.return_value
    client._uses_platform_token=managed
    client.token="own-token"
    client.account_id=identity if managed else None
    client.get_account.side_effect=[account(currency,before,identity),account(currency,after,identity)]
    client.get_ad.side_effect=[ad_state(currency),ad_state(currency,ad_after)]
    client.increase_ad_budget.return_value=ad_state(currency,ad_after)
    client.decrease_ad_budget.return_value=ad_state(currency,ad_after)
    return client


def test_direct_native_increase_exactly_once(customer_user,direct):
    c,ad=direct
    op=queue(c,customer_user)
    with patch.object(native,"campaign_client") as api:
        client=configure(api)
        assert native.execute_queued(op.pk)
        assert not native.execute_queued(op.pk)
        client.increase_ad_budget.assert_called_once_with("77",2.0,idempotency_key=f"tmads-budget-{op.pk}")
    op.refresh_from_db()
    assert op.status==S.COMPLETED
    assert not WalletLedgerEntry.objects.exists()
    assert not AdvertisingOrder.objects.exists()
    assert not AccountFundingTransfer.objects.exists()


def test_native_decrease_verifies_return_to_same_account(customer_user,direct):
    c,ad=direct
    op=queue(c,customer_user,"decrease_budget")
    with patch.object(native,"campaign_client") as api:
        client=configure(api,after="12",ad_after="3")
        assert native.execute_queued(op.pk)
        client.decrease_ad_budget.assert_called_once()
    assert not WalletLedgerEntry.objects.exists()


def test_decrease_ad_receipt_without_account_return_is_uncertain(customer_user,direct):
    c,ad=direct
    op=queue(c,customer_user,"decrease_budget")
    with patch.object(native,"campaign_client") as api:
        client=configure(api,after="10",ad_after="3")
        assert not native.execute_queued(op.pk)
        assert not native.execute_queued(op.pk)
        client.decrease_ad_budget.assert_called_once()
    op.refresh_from_db()
    assert op.status==S.UNCERTAIN
    assert op.result_payload["native"]["stage"]=="receipt_confirmed"
    assert not WalletLedgerEntry.objects.exists()


@pytest.mark.parametrize("risk",["gate","identity","balance","changed","expired"])
def test_no_write_if_ineligible(customer_user,direct,settings,risk):
    c,ad=direct
    op=queue(c,customer_user)
    if risk=="gate":
        settings.GRAMADS_NATIVE_BUDGET_ENABLED=False
    elif risk=="changed":
        TelegramAdsConnection.objects.filter(pk=c.telegram_connection_id).update(token_fingerprint="x"*64)
    elif risk=="expired":
        RemoteAdOperation.objects.filter(pk=op.pk).update(created_at=timezone.now()-timedelta(minutes=6))
    with patch.object(native,"campaign_client") as api:
        client=configure(api,identity="wrong" if risk=="identity" else "own-account",
                         before="1" if risk=="balance" else "10")
        assert not native.execute_queued(op.pk)
        client.increase_ad_budget.assert_not_called()
    op.refresh_from_db()
    assert op.status==S.REJECTED


def test_pause_required_and_currency_precision(customer_user,direct):
    c,ad=direct
    with pytest.raises(ValueError):
        preview_budget(c,actor=customer_user,action="increase_budget",value="1.001")
    c.status=Campaign.Status.ACTIVE
    c.save(update_fields=["status"])
    with pytest.raises(ValueError):
        preview_budget(c,actor=customer_user,action="decrease_budget",value="1")


def test_owner_and_no_manager_bypass(customer_user,direct):
    c,ad=direct
    data,token=preview_budget(c,actor=customer_user,action="increase_budget",value="2")
    other=User.objects.create_user(username="native-other")
    with pytest.raises(PermissionDenied):
        submit_budget_proposal(c.pk,actor=other,token=token)
    op=queue(c,customer_user)
    manager=User.objects.create_user(username="native-manager",role=User.Role.ADMIN)
    with pytest.raises(ValueError):
        execute_operation(op.pk,actor=manager)


def test_ambiguous_write_not_repeated(customer_user,direct):
    c,ad=direct
    op=queue(c,customer_user)
    with patch.object(native,"campaign_client") as api:
        client=configure(api)
        client.increase_ad_budget.side_effect=TimeoutError
        assert not native.execute_queued(op.pk)
        assert not native.execute_queued(op.pk)
        client.increase_ad_budget.assert_called_once()
    op.refresh_from_db()
    assert op.status==S.UNCERTAIN
    assert op.result_payload["native"]["stage"]=="write_possible"


def test_read_only_receipt_recovery(customer_user,direct):
    c,ad=direct
    op=queue(c,customer_user)
    with patch.object(native,"campaign_client") as api:
        client=configure(api)
        client.get_ad.side_effect=[ad_state(),TimeoutError()]
        assert not native.execute_queued(op.pk)
        RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now()-timedelta(minutes=6))
        client.get_account.side_effect=[account(remaining="8")]
        client.get_ad.side_effect=[ad_state(remaining="7")]
        assert native.reconcile(op.pk)
        client.increase_ad_budget.assert_called_once()
    op.refresh_from_db()
    assert op.status==S.COMPLETED


def test_managed_decrease_only_child_credit(customer_user,direct):
    c,ad=direct
    related=RelatedAccountRequest.objects.create(customer=c.customer,title="Child",status="provisioned",
        consent_at=timezone.now(),main_account_id="main",remote_account_id="child")
    conn=TelegramAdsConnection.objects.create(customer=c.customer,connection_type="platform_managed",
        status="connected",remote_account_id="child",currency="TON",related_account=related)
    c.telegram_connection=conn
    c.budget_currency="TON"
    c.save(update_fields=["telegram_connection","budget_currency"])
    ad.remote_account_id="child"
    ad.remote_status_raw=ad_state("TON")
    ad.save(update_fields=["remote_account_id","remote_status_raw"])
    AdvertisingOrder.objects.create(customer=c.customer,campaign_id=c.pk,status="completed")
    op=queue(c,customer_user,"decrease_budget")
    assert op.request_payload["managed_credit_only"]
    with patch.object(native,"campaign_client") as api:
        client=configure(api,currency="TON",identity="child",after="12",ad_after="3",managed=True)
        assert native.execute_queued(op.pk)
        client.decrease_ad_budget.assert_called_once()
    assert not WalletLedgerEntry.objects.exists()
    assert not AccountFundingTransfer.objects.exists()
