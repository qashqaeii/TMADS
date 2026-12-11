"""Offline evidence, bounded attempts and exact financial recovery."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignStatusHistory, RemoteAdOperation, TelegramAdvertisement
from apps.finance import financial_recovery as recovery
from apps.finance.automatic_budget import binding
from apps.finance.models import AccountFundingTransfer, AdvertisingOrder, WalletLedgerEntry
from apps.finance.services import ensure_wallet, credit_wallet_deposit, outstanding_order_reservation
from apps.finance.managed_budget_increase import reserve_managed_budget_increase
from apps.finance.cost_basis import historical_cost
from apps.finance.settlement import settle_confirmed_allocation
from apps.telegram_ads.models import APIRequestLog, RelatedAccountRequest, TelegramAdsConnection
from tests.test_submission_safety import paid_campaign

pytestmark=pytest.mark.django_db
T=AccountFundingTransfer.Status


@pytest.fixture
def managed(customer_user,settings):
    settings.GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED=True
    c,order=paid_campaign(customer_user)
    related=RelatedAccountRequest.objects.create(customer=c.customer,status="provisioned",
        title="Child",consent_at=timezone.now(),main_account_id="main",remote_account_id="child")
    conn=TelegramAdsConnection.objects.create(customer=c.customer,connection_type="platform_managed",
        status="connected",remote_account_id="child",currency="TON",related_account=related)
    c.telegram_connection=conn
    c.status=Campaign.Status.RECONCILIATION
    c.save(update_fields=["telegram_connection","status"])
    order.status=AdvertisingOrder.Status.SUBMITTING
    order.save(update_fields=["status"])
    t=AccountFundingTransfer.objects.create(order=order,connection=conn,status=T.UNCERTAIN,
        amount=order.ton_allocation,currency="TON",idempotency_key="test-funding",transaction_id="tx-test")
    AccountFundingTransfer.objects.filter(pk=t.pk).update(updated_at=timezone.now()-timedelta(hours=1))
    t.refresh_from_db()
    return c,order,t


def receipt(t,status="completed"):
    return {"status":status,"transaction_id":t.transaction_id,"amount":str(t.amount),
        "currency":"TON","main_account_id":"main","related_account_id":"child","direction":"main_to_related"}


def configure(api,t,**kwargs):
    client=api.return_value
    client.get_account.return_value={"account_id":"main","currency":"TON"}
    client.get_account_transaction_status.return_value={**receipt(t),**kwargs}
    return client


def test_known_transfer_confirmed_no_new_write_or_order_credit(managed):
    c,order,t=managed
    with patch.object(recovery,"TelegramAdsClient") as api:
        client=configure(api,t)
        assert recovery.reconcile_next()=="reconciled"
        assert recovery.reconcile_next()=="idle"
        client.get_account_transaction_status.assert_called_once_with(t.transaction_id)
        client.transfer_to_related_account.assert_not_called()
        client.transfer_from_related_account.assert_not_called()
    t.refresh_from_db()
    order.refresh_from_db()
    assert t.status==T.COMPLETED
    assert t.response_payload["related_account_id"]=="child"
    assert order.status==AdvertisingOrder.Status.SUBMITTING
    assert outstanding_order_reservation(ensure_wallet(c.customer),order.pk)==order.total_irr
    assert recovery.summary()["transfers_confirmed"]==1


@pytest.mark.parametrize("risk",["amount","missing_id","wrong_destination","wrong_central","duplicate","disabled","missing_tx"])
def test_invalid_or_ambiguous_transfer_preserves_reservation(managed,settings,risk):
    c,order,t=managed
    overrides={}
    if risk=="amount":
        overrides["amount"]=str(t.amount+1)
    elif risk=="missing_id":
        overrides["transaction_id"]=None
    elif risk=="wrong_destination":
        overrides["related_account_id"]="other"
    elif risk=="disabled":
        settings.GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED=False
    elif risk=="missing_tx":
        AccountFundingTransfer.objects.filter(pk=t.pk).update(transaction_id="")
    elif risk=="duplicate":
        other=AdvertisingOrder.objects.create(customer=c.customer,campaign_id=c.pk)
        AccountFundingTransfer.objects.create(order=other,connection=t.connection,
            amount=t.amount,currency="TON",transaction_id=t.transaction_id,idempotency_key="duplicate")
    with patch.object(recovery,"TelegramAdsClient") as api:
        client=configure(api,t,**overrides)
        if risk=="wrong_central":
            client.get_account.return_value={"account_id":"other","currency":"TON"}
        assert recovery.reconcile_next()!="reconciled"
        client.transfer_to_related_account.assert_not_called()
    t.refresh_from_db()
    assert t.status==T.UNCERTAIN
    assert outstanding_order_reservation(ensure_wallet(c.customer),order.pk)==order.total_irr


def test_original_receipt_can_supply_missing_endpoint_but_not_conflicting_endpoint(managed):
    c,order,t=managed
    t.response_payload=receipt(t)
    t.save(update_fields=["response_payload"])
    with patch.object(recovery,"TelegramAdsClient") as api:
        client=configure(api,t)
        client.get_account_transaction_status.return_value={k:v for k,v in receipt(t).items()
            if k not in {"main_account_id","related_account_id","direction"}}
        assert recovery.reconcile_next()=="reconciled"


def test_bounded_attempts_and_worker_loss_visible(managed):
    c,order,t=managed
    with patch.object(recovery,"TelegramAdsClient") as api:
        client=configure(api,t,status="pending")
        for i in range(recovery.MAX_ATTEMPTS):
            assert recovery.reconcile_next()=="deferred"
            assert recovery.reconcile_next()=="idle"
            AccountFundingTransfer.objects.filter(pk=t.pk).update(reconcile_next_at=timezone.now()-timedelta(seconds=1))
        assert recovery.reconcile_next()=="idle"
        assert client.get_account_transaction_status.call_count==recovery.MAX_ATTEMPTS
    assert recovery.transfer_review().filter(pk=t.pk).exists()


def attach_ad(c,order):
    claim=CampaignStatusHistory.objects.create(campaign=c,to_status=Campaign.Status.SUBMITTING)
    ad=TelegramAdvertisement.objects.create(campaign=c,remote_ad_id="123",remote_account_id="child",
        promotion_url=c.destination)
    APIRequestLog.objects.create(operation="create_ad_receipt",success=True,meta={
        "campaign_id":str(c.pk),"order_id":str(order.pk),"remote_ad_id":ad.remote_ad_id,
        "idempotency_key":f"tmads-create-{c.pk}"})
    return claim,ad


def test_settlement_requires_funding_and_exact_ledger(managed):
    c,order,t=managed
    claim,ad=attach_ad(c,order)
    with patch("apps.finance.settlement.campaign_client") as api:
        with pytest.raises(ValueError):
            settle_confirmed_allocation(c.pk,actor=None)
        api.assert_not_called()
        t.status=T.COMPLETED
        t.response_payload=receipt(t)
        t.save(update_fields=["status","response_payload"])
        api.return_value.get_account.return_value={"account_id":"child","currency":"TON"}
        api.return_value.get_ad.return_value={"ad_id":123,"currency":"TON","promote_url":c.destination,"status":"active"}
        api.return_value.get_ad_transactions.return_value={"total_count":1,"transactions":[
            {"peer":{"type":"account"},"currency":"TON","date":int(claim.created_at.timestamp()),"amount":str(order.ton_allocation)}]}
        assert recovery.settle_next()=="settled"
        assert recovery.settle_next()=="idle"
    order.refresh_from_db()
    assert order.status==AdvertisingOrder.Status.COMPLETED
    assert ensure_wallet(c.customer).reserved_irr==0
    report=historical_cost(c)
    assert report["historical_principal_irr"]==order.advertising_budget_irr
    assert report["refundable_irr"] is None


def test_allocation_queue_bounded_even_when_evidence_missing(managed):
    c,order,t=managed
    attach_ad(c,order)
    with patch("apps.finance.settlement.settle_confirmed_allocation",side_effect=ValueError) as settle:
        assert recovery.settle_next()=="deferred"
        assert recovery.settle_next()=="idle"
        settle.assert_called_once()
    assert outstanding_order_reservation(ensure_wallet(c.customer),order.pk)==order.total_irr


def budget_transfer(managed):
    c,order,t=managed
    # Resolve original order state for this isolated increase fixture.
    t.status=T.COMPLETED
    t.response_payload=receipt(t)
    t.save(update_fields=["status","response_payload"])
    c.status=Campaign.Status.ACTIVE
    c.save(update_fields=["status"])
    order.status=AdvertisingOrder.Status.COMPLETED
    order.save(update_fields=["status"])
    ad=TelegramAdvertisement.objects.create(campaign=c,remote_ad_id="777",remote_account_id="child")
    identity=binding(c,ad)
    quote={"quote_status":"locked","advertising_budget_irr":100000,"service_fee_irr":5000,
           "risk_buffer_irr":1000,"total_irr":106000,"ton_allocation":"1.00"}
    op=RemoteAdOperation.objects.create(advertisement=ad,action="increase_budget",status="uncertain",
        request_payload={"amount_ton":"1.00","quote":quote,"consent_binding":identity,
                         "automatic_execution":True,"customer_id":str(c.customer_id),
                         "proposal_key":"test-confirmed","action":"increase_budget",
                         "campaign_id":str(c.pk),"ad_id":str(ad.pk)},
        result_payload={"dispatch":"financial_v1","financial":{"stage":"funding_possible","binding":identity}})
    wallet=ensure_wallet(c.customer)
    credit_wallet_deposit(wallet,106000,"budget-test-deposit")
    reserve_managed_budget_increase(c.customer,op.pk,106000)
    transfer=AccountFundingTransfer.objects.create(operation=op,connection=t.connection,status=T.UNCERTAIN,
        amount=Decimal("1.00"),currency="TON",idempotency_key="failed-budget-transfer",transaction_id="tx-budget")
    AccountFundingTransfer.objects.filter(pk=transfer.pk).update(updated_at=timezone.now()-timedelta(hours=1))
    transfer.refresh_from_db()
    return c,op,transfer


@pytest.mark.parametrize("unsafe",[False,True])
def test_failed_transfer_releases_only_exact_prewrite_reserve(managed,unsafe):
    c,op,t=budget_transfer(managed)
    if unsafe:
        op.result_payload["financial"]["ad_write_possible"]=True
        op.save(update_fields=["result_payload"])
    wallet=ensure_wallet(c.customer)
    before=wallet.available_irr
    with patch.object(recovery,"TelegramAdsClient") as api:
        client=configure(api,t,status="failed")
        assert recovery.reconcile_next()=="reconciled"
        assert recovery.reconcile_next()=="idle"
        client.transfer_to_related_account.assert_not_called()
    op.refresh_from_db()
    t.refresh_from_db()
    wallet.refresh_from_db()
    assert t.status==T.FAILED
    assert wallet.available_irr==before+(0 if unsafe else 106000)
    assert op.status==("uncertain" if unsafe else "rejected")
    assert t.reconcile_reason==("failed_review" if unsafe else "released")
    assert WalletLedgerEntry.objects.filter(idempotency_key=f"budget-{op.pk}-release").count()==int(not unsafe)


def test_status_read_only(managed):
    with patch.object(recovery,"TelegramAdsClient") as api:
        output=StringIO()
        call_command("financial_reconciliation_status",stdout=output)
        assert '"transfer_due": 1' in output.getvalue()
        api.assert_not_called()
