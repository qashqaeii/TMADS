from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.finance import treasury_protection as treasury
from apps.finance.models import AccountFundingTransfer, AdvertisingOrder
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection

D = Decimal


def commitments(**extra):
    return {"paid_order_ton": D("2"), "paid_order_count": 1,
            "active_budget_ton": D("1"), "active_budget_count": 1,
            "queued_budget_count": 0, "unresolved_transfer_ton": D("0"),
            "unresolved_transfer_count": 0, "legacy_unresolved_count": 0,
            "invalid_commitments": 0, **extra}


def test_reserve_and_free_balance(settings):
    settings.GRAMADS_TREASURY_MIN_RESERVE_TON = "0.5"
    settings.GRAMADS_TREASURY_RESERVE_PERCENT = "5"
    account = {"account_id": "central", "currency": "TON", "remaining_budget": "10"}
    result = treasury.evaluate(account, commitments())
    assert result["status"] == "healthy"
    assert D(result["reserve_ton"]) == D("0.5")
    assert D(result["free_ton"]) == D("6.5")
    account["remaining_budget"] = "3"
    result = treasury.evaluate(account, commitments())
    assert result["reason"] == "coverage_shortfall"
    assert D(result["shortfall_ton"]) == D("0.5")


@pytest.mark.parametrize("balance", ["NaN", "Infinity", "-1", None, True])
def test_bad_provider_balance_never_authorizes(balance):
    account = {"account_id": "central", "currency": "TON", "remaining_budget": balance}
    assert treasury.evaluate(account, commitments())["status"] == "unknown"


def test_stale_cache_mismatch_and_uncertain_debits():
    account = {"account_id": "central", "currency": "TON", "remaining_budget": "100"}
    assert treasury.evaluate(account, commitments(), expected_account_id="other")["status"] == "unknown"
    cached = {**account, "ok": True, "stale": True, "remaining": "100"}
    assert treasury.evaluate(cached, commitments(), cached=True)["status"] == "unknown"
    result = treasury.evaluate(account, commitments(unresolved_transfer_count=1, unresolved_transfer_ton=D("5")))
    assert result["reason"] == "unresolved_debit"
    assert treasury.evaluate(account, commitments(legacy_unresolved_count=1))["status"] == "blocked"


@pytest.mark.django_db
def test_existing_commitments_not_customer_account_or_bound_legacy(customer_user):
    customer = customer_user.customer_profile
    campaign = Campaign.objects.create(customer=customer)
    first = AdvertisingOrder.objects.create(customer=customer, campaign_id=campaign.pk,
                                            status="paid", ton_allocation=D("2"))
    other = Campaign.objects.create(customer=customer)
    AdvertisingOrder.objects.create(customer=customer, campaign_id=other.pk,
                                    status="paid", ton_allocation=D("3"))
    TelegramAdvertisement.objects.create(campaign=other, remote_ad_id="40")
    direct = TelegramAdsConnection.objects.create(
        customer=customer, connection_type="customer_owned", remote_account_id="123",
        encrypted_access_token="test-only", token_fingerprint="a"*64, currency="TON",
    )
    own = Campaign.objects.create(customer=customer, telegram_connection=direct)
    AdvertisingOrder.objects.create(customer=customer, campaign_id=own.pk,
                                    status="paid", ton_allocation=D("9"))
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="")
    op = RemoteAdOperation.objects.create(advertisement=ad, action="increase_budget", status="executing",
        request_payload={"amount_ton":"1", "quote":{"quote_status":"locked","ton_allocation":"1"}})
    result = treasury.exposure()
    assert result["paid_order_ton"] == D("2")
    assert result["active_budget_ton"] == D("1")
    assert result["legacy_unresolved_count"] == 1
    current = treasury.exposure(order_id=first.pk, operation_id=op.pk)
    assert current["paid_order_ton"] == D("0")
    assert current["active_budget_ton"] == D("0")
    assert current["legacy_unresolved_count"] == 0


def test_disabled_gate_never_reads_provider_or_locks(settings):
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = False
    with patch.object(treasury, "central_lock") as lock, patch.object(treasury, "TelegramAdsClient") as api:
        with treasury.central_debit_guard(D("1")):
            pass
        lock.assert_not_called()
        api.assert_not_called()


@pytest.mark.django_db
def test_rate_protection_is_only_for_new_commitments(settings):
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = True
    settings.GRAMADS_TREASURY_REQUIRE_FRESH_RATE = True
    with patch.object(treasury, "_market_rate", return_value=D("100")):
        treasury.require_quote_coverage(D("2"), 200)
        with pytest.raises(treasury.TreasuryBlocked):
            treasury.require_quote_coverage(D("2"), 199)
    with patch.object(treasury, "_market_rate", return_value=None):
        with pytest.raises(treasury.TreasuryBlocked):
            treasury.require_quote_coverage(D("2"), 500)


@pytest.mark.django_db(transaction=True)
def test_mysql_lock_is_released_and_capacity_uses_live_read(settings):
    from django.db import connection
    if connection.vendor != "mysql":
        pytest.skip("production named-lock semantics require MySQL")
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = True
    settings.GRAMADS_TREASURY_MIN_RESERVE_TON = "0.5"
    settings.GRAMADS_TREASURY_RESERVE_PERCENT = "5"
    api = SimpleNamespace(get_account=lambda: {"account_id":"central","currency":"TON","remaining_budget":"10"})
    with patch.object(treasury, "exposure", return_value=commitments()):
        with treasury.central_debit_guard(D("6"), client=api):
            assert treasury._owned()
        assert not treasury._owned()
        with pytest.raises(treasury.TreasuryBlocked):
            with treasury.central_debit_guard(D("7"), client=api):
                pytest.fail("uncovered debit reached write boundary")
        assert not treasury._owned()


@pytest.mark.django_db
def test_report_never_calls_provider(settings):
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = False
    with patch("apps.operations.treasury_cache.read_treasury", return_value={"ok":False}), \
         patch.object(treasury, "TelegramAdsClient") as api:
        report = treasury.summary()
        assert report["status"] == "unknown"
        assert not report["enabled"]
        api.assert_not_called()


@pytest.mark.django_db
def test_outbound_receipt_counted_only_once(customer_user):
    customer = customer_user.customer_profile
    related = RelatedAccountRequest.objects.create(
        customer=customer, title="child", consent_at=timezone.now(), status="provisioned",
        main_account_id="central", remote_account_id="child",
    )
    conn = TelegramAdsConnection.objects.create(
        customer=customer, connection_type="platform_managed", remote_account_id="child",
        related_account=related, currency="TON",
    )
    campaign = Campaign.objects.create(customer=customer, telegram_connection=conn)
    order = AdvertisingOrder.objects.create(customer=customer, campaign_id=campaign.pk,
                                            status="paid", ton_allocation=D("4"))
    transfer = AccountFundingTransfer.objects.create(
        order=order, connection=conn, status="uncertain", amount=D("4"),
        currency="TON", idempotency_key="test-funding",
    )
    report = treasury.exposure()
    assert report["paid_order_ton"] == D("0")
    assert report["unresolved_transfer_ton"] == D("4")
    assert report["unresolved_transfer_count"] == 1
    transfer.status = "completed"
    transfer.save(update_fields=["status"])
    report = treasury.exposure()
    assert report["paid_order_ton"] == D("0")
    assert report["unresolved_transfer_ton"] == D("0")


@pytest.mark.django_db(transaction=True)
def test_mysql_two_sessions_serialize_admission(settings):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from django.db import connection, close_old_connections

    if connection.vendor != "mysql":
        pytest.skip("production named-lock semantics require MySQL")
    settings.GRAMADS_TREASURY_PROTECTION_ENABLED = True
    attempting, entered = Event(), Event()

    def second():
        close_old_connections()
        try:
            attempting.set()
            with treasury.central_lock():
                assert treasury._owned()
                entered.set()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with treasury.central_lock():
            future = pool.submit(second)
            assert attempting.wait(2)
            assert not entered.wait(0.15)
        future.result(timeout=7)
    assert entered.is_set()
    assert not treasury._owned()
