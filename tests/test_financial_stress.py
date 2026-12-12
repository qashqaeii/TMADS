"""MySQL transaction races and offline provider faults.

Thread workers use independent Django connections; no live provider call.
SQLite skips only MySQL-specific races, never passes them as concurrency proof.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier, Lock
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import close_old_connections, connection, transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign
from apps.finance.account_funding import fund_platform_managed_transfer
from apps.finance.models import AccountFundingTransfer, AdvertisingOrder, Invoice, Payment, RefundRequest, Wallet, WalletLedgerEntry
from apps.finance.order_cancellation import cancel_paid_order
from apps.finance.services import (complete_topup_payment, credit_wallet_deposit,
    ensure_wallet, reserve_for_order, release_reservation_for_order)
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection

D = Decimal


@pytest.fixture
def mysql_race(transactional_db):
    if connection.vendor != "mysql":
        pytest.skip("requires independent MySQL sessions and real row locks")

    def run(calls):
        barrier = Barrier(len(calls), timeout=10)
        def worker(call):
            close_old_connections()
            try:
                # A DB lock timeout is an unexpected failure, not a pass.
                with connection.cursor() as cursor:
                    cursor.execute("SET SESSION innodb_lock_wait_timeout = 10")
                barrier.wait()
                return call()
            finally:
                connection.close()
        with ThreadPoolExecutor(max_workers=len(calls)) as executor:
            futures = [executor.submit(worker, call) for call in calls]
            return [future.result(timeout=30) for future in futures]
    return run


def ledger(wallet):
    return WalletLedgerEntry.objects.filter(wallet_id=wallet.pk)


@pytest.mark.django_db(transaction=True)
def test_mysql_same_deposit_8_concurrent_requests(customer_profile, mysql_race):
    wallet = ensure_wallet(customer_profile)
    def deposit():
        return credit_wallet_deposit(wallet, 50000, "stress-same-deposit").pk
    ids = mysql_race([deposit]*8)
    wallet.refresh_from_db()
    assert len(set(ids)) == 1
    assert wallet.available_irr == 50000 and wallet.reserved_irr == 0
    assert ledger(wallet).count() == 1


@pytest.mark.django_db(transaction=True)
def test_mysql_distinct_deposits_never_lose_balance(customer_profile, mysql_race):
    wallet = ensure_wallet(customer_profile)
    def deposit(i):
        return credit_wallet_deposit(wallet, 10000, f"stress-distinct-{i}").pk
    ids = mysql_race([lambda i=i: deposit(i) for i in range(8)])
    wallet.refresh_from_db()
    assert len(set(ids)) == 8
    assert wallet.available_irr == 80000 and wallet.reserved_irr == 0
    assert ledger(wallet).count() == 8


@pytest.mark.django_db(transaction=True)
def test_mysql_competing_reservations_cannot_overspend(customer_profile, mysql_race):
    wallet = ensure_wallet(customer_profile)
    credit_wallet_deposit(wallet, 100000, "stress-reserve-seed")
    def reserve(i):
        try:
            reserve_for_order(wallet, 60000, uuid4(), f"stress-reserve-{i}")
            return "reserved"
        except ValueError:
            return "blocked"
    outcomes = mysql_race([lambda i=i: reserve(i) for i in range(6)])
    wallet.refresh_from_db()
    assert outcomes.count("reserved") == 1 and outcomes.count("blocked") == 5
    assert wallet.available_irr == 40000 and wallet.reserved_irr == 60000
    assert ledger(wallet).count() == 2


@pytest.mark.django_db(transaction=True)
def test_mysql_competing_release_keys_cannot_double_refund(customer_profile, mysql_race):
    wallet = ensure_wallet(customer_profile)
    order_id = uuid4()
    credit_wallet_deposit(wallet, 100000, "stress-release-seed")
    reserve_for_order(wallet, 80000, order_id, "stress-release-reserve")
    def release(i):
        try:
            release_reservation_for_order(wallet, 80000, order_id, f"stress-release-{i}")
            return "released"
        except ValueError:
            return "blocked"
    outcomes = mysql_race([lambda i=i: release(i) for i in range(6)])
    wallet.refresh_from_db()
    assert outcomes.count("released") == 1 and outcomes.count("blocked") == 5
    assert wallet.available_irr == 100000 and wallet.reserved_irr == 0
    assert ledger(wallet).filter(entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE).count() == 1


@pytest.mark.django_db(transaction=True)
def test_mysql_payment_completion_race_exactly_one_invoice(customer_profile, mysql_race):
    wallet = ensure_wallet(customer_profile)
    payment = Payment.objects.create(customer=customer_profile, amount_irr=50000,
        gateway="fake", idempotency_key="stress-payment", status=Payment.Status.REDIRECTED)
    assert all(mysql_race([lambda: complete_topup_payment(payment)]*8))
    payment.refresh_from_db()
    wallet.refresh_from_db()
    assert payment.status == Payment.Status.VERIFIED
    assert wallet.available_irr == 50000 and wallet.reserved_irr == 0
    assert ledger(wallet).count() == Invoice.objects.filter(payment=payment).count() == 1


@pytest.mark.django_db(transaction=True)
def test_mysql_duplicate_cancel_returns_single_receipt(customer_user, mysql_race, settings):
    settings.GRAMADS_AUTO_CANCEL_ENABLED = True
    customer = customer_user.customer_profile
    wallet = ensure_wallet(customer)
    campaign = Campaign.objects.create(customer=customer, status=Campaign.Status.PENDING_REVIEW)
    order = AdvertisingOrder.objects.create(customer=customer, campaign_id=campaign.pk,
        total_irr=60000, status=AdvertisingOrder.Status.PAID)
    credit_wallet_deposit(wallet, 100000, "stress-cancel-seed")
    reserve_for_order(wallet, 60000, order.pk, "stress-cancel-reserve")
    def cancel():
        user = User.objects.get(pk=customer_user.pk)
        return cancel_paid_order(actor=user, campaign_id=campaign.pk, order_id=order.pk,
            expected_total_irr=60000).pk
    ids = mysql_race([cancel]*6)
    wallet.refresh_from_db()
    order.refresh_from_db()
    assert len(set(ids)) == 1
    assert order.status == AdvertisingOrder.Status.CANCELLED
    assert wallet.available_irr == 100000 and wallet.reserved_irr == 0
    assert RefundRequest.objects.filter(order=order).count() == 1
    assert ledger(wallet).filter(entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE).count() == 1


@pytest.fixture
def funding_case(customer_profile, settings):
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = False
    related = RelatedAccountRequest.objects.create(customer=customer_profile, title="Synthetic",
        consent_at=timezone.now(), status="provisioned", main_account_id="stress-main",
        remote_account_id="stress-child")
    account = TelegramAdsConnection.objects.create(customer=customer_profile,
        connection_type="platform_managed", status="connected", currency="TON",
        remote_account_id="stress-child", related_account=related)
    campaign = Campaign.objects.create(customer=customer_profile, telegram_connection=account)
    order = AdvertisingOrder.objects.create(customer=customer_profile, campaign_id=campaign.pk,
        status=AdvertisingOrder.Status.SUBMITTING, ton_allocation=D("1"))
    return campaign, order


def fund(case):
    campaign, order = case
    return fund_platform_managed_transfer(campaign, amount=D("1"),
        idempotency_key="stress-funding", order=order)


def receipt():
    return {"status":"completed","transaction_id":"stress-tx","amount":"1","currency":"TON",
        "main_account":{"account_id":"stress-main"},"related_account":{"account_id":"stress-child"}}


@pytest.mark.django_db(transaction=True)
def test_mysql_duplicate_funding_claim_sends_at_most_once(funding_case, mysql_race):
    campaign, order = funding_case
    calls = []
    mutex = Lock()
    def transfer(**kwargs):
        with mutex:
            calls.append(kwargs)
        return receipt()
    def attempt():
        current = Campaign.objects.select_related("telegram_connection__related_account").get(pk=campaign.pk)
        try:
            return fund((current,order)).pk
        except ValueError:
            return None  # An executing claim is deliberately not replayed.
    with patch("apps.finance.account_funding.TelegramAdsClient") as provider, \
         patch("apps.finance.account_funding.campaign_account_snapshot",return_value={"currency":"TON","remaining_budget":D("1")}):
        provider.return_value.transfer_to_related_account.side_effect=transfer
        results=mysql_race([attempt]*6)
    row=AccountFundingTransfer.objects.get(order=order)
    assert len(calls)==1 and row.status==AccountFundingTransfer.Status.COMPLETED
    assert row.pk in results and all(r in (None,row.pk) for r in results)


@pytest.mark.django_db
@pytest.mark.parametrize("fault", ["timeout","wrong_destination","wrong_amount","read_failure"])
def test_ambiguous_funding_does_not_repeat(funding_case, fault):
    _, order = funding_case
    value=receipt()
    if fault=="wrong_destination":
        value["related_account"]["account_id"]="other-child"
    if fault=="wrong_amount":
        value["amount"]="2"
    with patch("apps.finance.account_funding.TelegramAdsClient") as provider, \
         patch("apps.finance.account_funding.campaign_account_snapshot") as snapshot:
        send=provider.return_value.transfer_to_related_account
        send.return_value=value
        snapshot.return_value={"currency":"TON","remaining_budget":D("1")}
        if fault=="timeout":
            send.side_effect=TimeoutError("synthetic response lost")
        if fault=="read_failure":
            snapshot.side_effect=TimeoutError("synthetic read lost")
        with pytest.raises(TelegramAdsError):
            fund(funding_case)
        with pytest.raises(ValueError):
            fund(funding_case)
        send.assert_called_once()
    row=AccountFundingTransfer.objects.get(order=order)
    assert row.status==AccountFundingTransfer.Status.UNCERTAIN
    if fault=="read_failure":
        assert row.transaction_id=="stress-tx"


@pytest.mark.django_db
def test_foreign_funding_binding_rejected_before_provider(funding_case):
    campaign, order=funding_case
    other=User.objects.create_user(username="stress-other",role=User.Role.CUSTOMER)
    order.customer=other.customer_profile
    order.save(update_fields=["customer"])
    with patch("apps.finance.account_funding.TelegramAdsClient") as provider:
        with pytest.raises(ValueError):
            fund(funding_case)
        provider.assert_not_called()
    assert not AccountFundingTransfer.objects.filter(order=order).exists()


@pytest.mark.django_db
def test_other_customer_cannot_read_invoice_or_cancel_order(client,customer_user):
    owner=User.objects.create_user(username="stress-invoice-owner",role=User.Role.CUSTOMER)
    customer=owner.customer_profile
    campaign=Campaign.objects.create(customer=customer)
    order=AdvertisingOrder.objects.create(customer=customer,campaign_id=campaign.pk,total_irr=50000,status="paid")
    invoice=Invoice.objects.create(customer=customer,order=order,invoice_number="STRESS-PRIVATE",amount_irr=50000)
    client.force_login(customer_user)
    assert client.get(reverse("finance:invoice_detail",args=[invoice.pk])).status_code==404
    assert client.post(reverse("finance:cancel_order",args=[order.pk]),{"expected_total_irr":"50000"}).status_code==404
    order.refresh_from_db()
    assert order.status=="paid"
