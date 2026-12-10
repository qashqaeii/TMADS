from decimal import Decimal
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.finance import automatic_budget as auto
from apps.finance.budget_management import preview_budget, submit_budget_proposal
from apps.finance.managed_budget_increase import (
    outstanding_budget_reservation, reserve_managed_budget_increase, release_managed_budget_reservation,
)
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, WalletLedgerEntry
from apps.finance.services import ensure_wallet
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection


def setup_managed(customer_user, settings):
    settings.GRAMADS_AUTO_BUDGET_ENABLED = True
    settings.GRAMADS_AUTO_BUDGET_MAX_IRR = 100_000_000
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    customer = customer_user.customer_profile
    wallet = ensure_wallet(customer)
    wallet.available_irr = 200_000_000
    wallet.save(update_fields=["available_irr"])
    related = RelatedAccountRequest.objects.create(customer=customer, status=RelatedAccountRequest.Status.PROVISIONED,
        title="Child", consent_at=timezone.now(), main_account_id="main", remote_account_id="child")
    conn = TelegramAdsConnection.objects.create(customer=customer, connection_type=TelegramAdsConnection.Type.PLATFORM_MANAGED,
        status=TelegramAdsConnection.Status.CONNECTED, remote_account_id="child", related_account=related, currency="TON")
    campaign = Campaign.objects.create(customer=customer, telegram_connection=conn, status=Campaign.Status.ACTIVE)
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="88", remote_account_id="child",
        remote_status_raw={"currency": "TON", "remaining_budget": "1", "status": "active"})
    AdvertisingOrder.objects.create(customer=customer, campaign_id=campaign.pk, status=AdvertisingOrder.Status.COMPLETED)
    return campaign, ad, wallet


def queued(campaign, actor):
    data, token = preview_budget(campaign, actor=actor, action="increase_budget", value="300000")
    assert data["automatic_execution"] is True
    with patch.object(auto, "dispatch_after_commit"):
        op = submit_budget_proposal(campaign.pk, actor=actor, token=token)
    assert op.result_payload["dispatch"] == auto.MARKER
    return op


@pytest.mark.django_db
def test_auto_gate_and_consent(customer_user, settings):
    campaign, ad, wallet = setup_managed(customer_user, settings)
    settings.GRAMADS_AUTO_BUDGET_ENABLED = False
    data, token = preview_budget(campaign, actor=customer_user, action="increase_budget", value="300000")
    assert not data["automatic_execution"]
    op = submit_budget_proposal(campaign.pk, actor=customer_user, token=token)
    assert not op.result_payload.get("dispatch")
    wallet.refresh_from_db()
    assert wallet.reserved_irr == 0


@pytest.mark.django_db
def test_automatic_budget_duplicate_delivery_and_ledger(customer_user, settings):
    campaign, ad, wallet = setup_managed(customer_user, settings)
    op = queued(campaign, customer_user)
    amount = Decimal(op.request_payload["amount_ton"])
    after = str(Decimal("1") + amount)
    quote = op.request_payload["quote"]

    def funding(*args, **kwargs):
        return AccountFundingTransfer.objects.create(operation=op, connection=campaign.telegram_connection,
            status=AccountFundingTransfer.Status.COMPLETED, amount=amount, currency="TON",
            transaction_id="tx-test", idempotency_key=f"tmads-budget-fund-{op.pk}",
            response_payload={"status":"completed","currency":"TON","transaction_id":"tx-test","amount":str(amount),
                              "main_account_id":"main","related_account_id":"child"})

    with patch("apps.telegram_ads.services.manage_ad.assert_submission_ready"), \
         patch("apps.telegram_ads.services.manage_ad.require_recorded_approval"), \
         patch("apps.finance.account_funding.fund_platform_managed_transfer", side_effect=funding) as fund, \
         patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_account.return_value = {"account_id":"child","currency":"TON"}
        api.return_value.get_ad.side_effect = [
            {"ad_id":88,"currency":"TON","status":"active","remaining_budget":"1"},
            {"ad_id":88,"currency":"TON","status":"active","remaining_budget":after},
        ]
        api.return_value.increase_ad_budget.return_value = {"ad_id":88,"currency":"TON","remaining_budget":after}
        assert auto.execute_queued(op.pk)
        assert not auto.execute_queued(op.pk)
        fund.assert_called_once()
        api.return_value.increase_ad_budget.assert_called_once()
    op.refresh_from_db()
    wallet.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.COMPLETED
    assert wallet.reserved_irr == 0
    assert wallet.available_irr == 200_000_000 - quote["advertising_budget_irr"] - quote["service_fee_irr"]
    assert WalletLedgerEntry.objects.filter(idempotency_key=f"budget-{op.pk}-allocation").count() == 1


@pytest.mark.django_db
def test_auto_insufficient_wallet_stops_before_write(customer_user, settings):
    campaign, ad, wallet = setup_managed(customer_user, settings)
    op = queued(campaign, customer_user)
    wallet.available_irr = 0
    wallet.save(update_fields=["available_irr"])
    with patch("apps.telegram_ads.services.manage_ad.assert_submission_ready"), \
         patch("apps.telegram_ads.services.manage_ad.require_recorded_approval"), \
         patch("apps.finance.account_funding.fund_platform_managed_transfer") as fund, \
         patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_account.return_value = {"account_id":"child","currency":"TON"}
        api.return_value.get_ad.return_value = {"ad_id":88,"currency":"TON","status":"active","remaining_budget":"1"}
        assert not auto.execute_queued(op.pk)
        fund.assert_not_called()
        api.return_value.increase_ad_budget.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.REJECTED


@pytest.mark.django_db
def test_reservation_release_idempotent(customer_user):
    wallet = ensure_wallet(customer_user.customer_profile)
    wallet.available_irr = 1000
    wallet.save(update_fields=["available_irr"])
    reserve_managed_budget_increase(customer_user.customer_profile, "test-release", 700)
    release_managed_budget_reservation(customer_user.customer_profile, "test-release")
    release_managed_budget_reservation(customer_user.customer_profile, "test-release")
    wallet.refresh_from_db()
    assert wallet.available_irr == 1000 and wallet.reserved_irr == 0
    assert outstanding_budget_reservation(wallet, "test-release") == 0


@pytest.mark.django_db
def test_interrupted_financial_request_is_not_replayed(customer_user, settings):
    campaign, ad, wallet = setup_managed(customer_user, settings)
    op = queued(campaign, customer_user)
    op.status = RemoteAdOperation.Status.EXECUTING
    op.result_payload = {**op.result_payload, "financial": {"stage":"funding_possible"}}
    op.save(update_fields=["status","result_payload"])
    RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now()-timedelta(hours=1))
    with patch("apps.finance.automatic_budget._execute_operation") as execute:
        assert auto.fence_stale() == 1
        assert not auto.execute_queued(op.pk)
        execute.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.UNCERTAIN
