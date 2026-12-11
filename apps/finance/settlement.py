"""Conservative allocation settlement. No Telegram write or remote-ID attachment."""
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignStatusHistory
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, PriceQuote, Wallet, WalletLedgerEntry
from apps.finance.services import ensure_wallet, outstanding_order_reservation, release_reservation_for_order
from apps.notifications.services import notify_customer
from apps.telegram_ads.models import APIRequestLog, TelegramAdsConnection
from apps.telegram_ads.services.account_connections import campaign_client
from apps.telegram_ads.status_map import map_remote_status_to_campaign


def _verify_transfer(data, *, amount, claimed_at):
    """Only accept a complete history with one exact inbound account allocation.

    The API does not expose a unique transaction ID on AdTransaction. Refuse
    ambiguous histories instead of guessing which credit belongs to this order.
    """
    try:
        rows = data["transactions"]
        if not isinstance(rows, list) or data.get("next_offset") or data["total_count"] != len(rows):
            raise ValueError
        transfers = []
        for row in rows:
            peer = row["peer"]["type"]
            value = Decimal(str(row["amount"]))
            if row["currency"] != "TON" or not value.is_finite() or peer not in {"account", "views"}:
                raise ValueError
            if peer == "account":
                transfers.append((value, int(row["date"])))
            elif value > 0:
                raise ValueError
        if len(transfers) != 1:
            raise ValueError
        value, timestamp = transfers[0]
        if value != amount or not int(claimed_at.timestamp()) <= timestamp <= int(timezone.now().timestamp()) + 1:
            raise ValueError
        return {"amount_ton": str(value), "transaction_date": timestamp, "currency": "TON", "peer": "account"}
    except (TypeError, KeyError, ValueError, InvalidOperation, OverflowError):
        raise ValueError("سند تخصیص اعتبار کامل یا منطبق نیست؛ رزرو بدون تغییر باقی ماند.") from None


def _consume(wallet, order, amount, kind, suffix, description):
    if not amount:
        return
    if amount < 0 or wallet.reserved_irr < amount:
        raise ValueError("مبلغ رزرو سفارش نامعتبر است.")
    wallet.reserved_irr -= amount
    wallet.save(update_fields=["reserved_irr", "updated_at"])
    WalletLedgerEntry.objects.create(
        wallet=wallet, related_order_id=order.pk, entry_type=kind,
        amount_irr=amount, balance_after_available=wallet.available_irr,
        balance_after_reserved=wallet.reserved_irr,
        idempotency_key=f"settle-{order.pk}-{suffix}", description=description,
    )


@dataclass(frozen=True)
class _SettlementPrepared:
    campaign_id: int
    order_id: int
    ad_pk: int
    remote_ad_id: str
    customer_id: object
    destination: str
    connection_id: object
    account_identity: tuple
    ad_account_id: str
    receipt_id: object
    claim_id: object
    claim_created_at: object
    quote_id: object
    quote_ton_value: object
    cost: int
    fee: int
    buffer: int
    order_total_irr: int
    ton_allocation: Decimal
    remote: dict
    evidence: dict


def _account_identity(connection):
    if connection is None:
        return ()
    return (connection.customer_id, connection.remote_account_id,
            connection.connection_type, connection.status, connection.currency,
            connection.related_account_id, connection.token_fingerprint)


def _load_settlement_context(campaign_id) -> tuple[Campaign, AdvertisingOrder, object, _SettlementPrepared]:
    campaign = Campaign.objects.select_related("telegram_connection", "customer").get(pk=campaign_id)
    orders = list(AdvertisingOrder.objects.filter(campaign_id=campaign.pk)[:2])
    if len(orders) != 1 or orders[0].customer_id != campaign.customer_id:
        raise ValueError("سفارش یکتا یافت نشد.")
    order = orders[0]
    if order.status == AdvertisingOrder.Status.COMPLETED:
        if WalletLedgerEntry.objects.filter(
            wallet__customer=campaign.customer, related_order_id=order.pk,
            idempotency_key=f"settle-{order.pk}-allocation",
            entry_type=WalletLedgerEntry.EntryType.CREDIT_ALLOCATION,
        ).exists():
            return campaign, order, None, None  # type: ignore[return-value]
        raise ValueError("سفارش قدیمی نیازمند تطبیق دستی است.")
    if order.status != AdvertisingOrder.Status.SUBMITTING:
        raise ValueError("سفارش در وضعیت قابل تسویه نیست.")
    ads = list(campaign.remote_ads.exclude(remote_ad_id="")[:2])
    if len(ads) != 1:
        raise ValueError("شناسه معتبر و یکتای تبلیغ ثبت نشده است.")
    ad = ads[0]
    receipt = APIRequestLog.objects.filter(
        operation="create_ad_receipt", success=True,
        meta__campaign_id=str(campaign.pk), meta__order_id=str(order.pk),
        meta__remote_ad_id=ad.remote_ad_id, meta__idempotency_key=f"tmads-create-{campaign.pk}",
    ).first()
    claim = campaign.status_history.filter(to_status=Campaign.Status.SUBMITTING).first()
    if not receipt or not claim or receipt.created_at < claim.created_at:
        raise ValueError("سند ایجاد تبلیغ ثبت نشده است؛ بررسی دستی لازم است.")
    quote = getattr(order, "quote", None)
    payload = quote.payload if quote else {}
    try:
        cost = payload["advertising_budget_irr"]
        fee = payload["service_fee_irr"]
        buffer = payload["risk_buffer_irr"]
        if (payload.get("quote_status") != "locked"
                or payload.get("buffer_disposition") != "return_after_confirmed_allocation"
                or not all(type(x) is int and x >= 0 for x in (cost, fee, buffer))
                or cost <= 0 or cost != order.advertising_budget_irr or fee != order.service_fee_irr
                or quote.locked_total_irr != order.total_irr or cost + fee + buffer != order.total_irr
                or Decimal(str(payload["ton_allocation"])) != order.ton_allocation or order.ton_allocation <= 0):
            raise ValueError
    except (KeyError, ValueError, TypeError, InvalidOperation):
        raise ValueError("شرایط مالی پیش‌فاکتور نیازمند تطبیق دستی است.") from None

    connection = getattr(campaign, "telegram_connection", None)
    if connection:
        if connection.customer_id != campaign.customer_id or connection.connection_type != "platform_managed":
            raise ValueError("مالکیت یا نوع حساب مالی معتبر نیست.")
        if ad.remote_account_id and ad.remote_account_id != connection.remote_account_id:
            raise ValueError("شناسه حساب تبلیغ با حساب انتخاب‌شده کمپین مطابقت ندارد.")
        if not ad.remote_account_id:
            raise ValueError("شناسه حساب تبلیغ ثبت نشده است.")
        from apps.finance.financial_recovery import assert_order_funding
        assert_order_funding(campaign,order)

    return campaign, order, ad, _SettlementPrepared(
        campaign_id=campaign.pk,
        order_id=order.pk,
        ad_pk=ad.pk,
        remote_ad_id=ad.remote_ad_id,
        customer_id=campaign.customer_id,
        destination=campaign.destination,
        connection_id=campaign.telegram_connection_id,
        account_identity=_account_identity(connection),
        ad_account_id=ad.remote_account_id,
        receipt_id=receipt.pk,
        claim_id=claim.pk,
        claim_created_at=claim.created_at,
        quote_id=quote.pk,
        quote_ton_value=payload['ton_allocation'],
        cost=cost,
        fee=fee,
        buffer=buffer,
        order_total_irr=order.total_irr,
        ton_allocation=order.ton_allocation,
        remote={},
        evidence={},
    )


def _fetch_settlement_evidence(campaign, order, ad, claim, prepared: _SettlementPrepared) -> _SettlementPrepared:
    client = campaign_client(campaign)
    if prepared.connection_id:
        account=client.get_account()
        if (not isinstance(account,dict) or str(account.get("account_id"))!=prepared.ad_account_id
                or account.get("currency")!="TON"):
            raise ValueError("هویت حساب برای تسویه تأیید نشد.")
    remote = client.get_ad(ad.remote_ad_id)
    if str(remote.get("ad_id")) != ad.remote_ad_id or remote.get("promote_url") != campaign.destination:
        raise ValueError("هویت تبلیغ با سند ایجاد آن یکسان نیست.")
    if remote.get("currency") != "TON":
        raise ValueError("ارز تبلیغ با سند ایجاد آن یکسان نیست.")
    evidence = _verify_transfer(
        client.get_ad_transactions(ad.remote_ad_id, limit=100),
        amount=order.ton_allocation,
        claimed_at=claim.created_at,
    )
    return replace(prepared, remote=remote, evidence=evidence)


@transaction.atomic
def _commit_settlement(prepared: _SettlementPrepared, *, actor) -> AdvertisingOrder:
    campaign = Campaign.objects.select_for_update().get(pk=prepared.campaign_id)
    orders = list(AdvertisingOrder.objects.select_for_update().filter(campaign_id=campaign.pk)[:2])
    if len(orders) != 1 or orders[0].pk!=prepared.order_id or orders[0].customer_id!=campaign.customer_id:
        raise ValueError("سفارش یکتا یافت نشد.")
    order = orders[0]
    if order.status == AdvertisingOrder.Status.COMPLETED:
        if WalletLedgerEntry.objects.filter(
            wallet__customer=campaign.customer, related_order_id=order.pk,
            idempotency_key=f"settle-{order.pk}-allocation",
            entry_type=WalletLedgerEntry.EntryType.CREDIT_ALLOCATION,
        ).exists():
            return order
        raise ValueError("سفارش تکمیل‌شده فاقد سند تسویه است.")
    if order.status != AdvertisingOrder.Status.SUBMITTING or campaign.status not in {
            Campaign.Status.AWAITING_TELEGRAM,Campaign.Status.RECONCILIATION}:
        raise ValueError("سفارش در وضعیت قابل تسویه نیست.")
    if (order.total_irr != prepared.order_total_irr
            or order.ton_allocation != prepared.ton_allocation
            or order.advertising_budget_irr != prepared.cost
            or order.service_fee_irr != prepared.fee):
        raise ValueError("شرایط مالی سفارش از زمان تأیید تغییر کرده است.")

    if (campaign.customer_id != prepared.customer_id
            or campaign.destination != prepared.destination
            or campaign.telegram_connection_id != prepared.connection_id):
        raise ValueError("هویت کمپین از زمان تأیید تغییر کرده است.")
    if prepared.connection_id:
        connection = TelegramAdsConnection.objects.select_for_update().get(pk=prepared.connection_id)
        if _account_identity(connection) != prepared.account_identity:
            raise ValueError("هویت حساب از زمان تأیید تغییر کرده است.")
        from apps.finance.financial_recovery import assert_order_funding
        assert_order_funding(campaign,order,lock=True)
    quote = PriceQuote.objects.select_for_update().filter(order=order).first()
    if (not quote or quote.pk != prepared.quote_id
            or quote.locked_total_irr != prepared.order_total_irr
            or quote.payload.get("quote_status") != "locked"
            or quote.payload.get("buffer_disposition") != "return_after_confirmed_allocation"
            or quote.payload.get("advertising_budget_irr") != prepared.cost
            or quote.payload.get("service_fee_irr") != prepared.fee
            or quote.payload.get("risk_buffer_irr") != prepared.buffer
            or quote.payload.get("ton_allocation") != prepared.quote_ton_value):
        raise ValueError("پیش‌فاکتور از زمان تأیید تغییر کرده است.")

    # Evidence is only valid for the exact claim and receipt observed before the API read.
    claim = campaign.status_history.select_for_update().filter(
        to_status=Campaign.Status.SUBMITTING,
    ).first()
    receipt = APIRequestLog.objects.select_for_update().filter(
        pk=prepared.receipt_id, operation="create_ad_receipt", success=True,
        meta__campaign_id=str(campaign.pk), meta__order_id=str(order.pk),
        meta__remote_ad_id=prepared.remote_ad_id,
        meta__idempotency_key=f"tmads-create-{campaign.pk}",
    ).first()
    if (not claim or claim.pk != prepared.claim_id
            or claim.created_at != prepared.claim_created_at
            or not receipt or receipt.created_at < claim.created_at):
        raise ValueError("سند ایجاد تبلیغ از زمان تأیید تغییر کرده است.")
    ads = list(campaign.remote_ads.select_for_update().exclude(remote_ad_id="")[:2])
    if len(ads) != 1 or ads[0].pk != prepared.ad_pk:
        raise ValueError("شناسه معتبر و یکتای تبلیغ ثبت نشده است.")
    ad = ads[0]
    if ad.remote_ad_id != prepared.remote_ad_id or ad.remote_account_id != prepared.ad_account_id:
        raise ValueError("شناسه تبلیغ برای تسویه منطبق نیست.")

    wallet = Wallet.objects.select_for_update().get(pk=ensure_wallet(campaign.customer).pk)
    from apps.finance.order_cancellation import assert_full_reservation
    assert_full_reservation(order,wallet)

    _consume(wallet, order, prepared.cost, WalletLedgerEntry.EntryType.CREDIT_ALLOCATION, "allocation",
             "تخصیص تأییدشده اعتبار تلگرام (نه مصرف نمایش)")
    _consume(wallet, order, prepared.fee, WalletLedgerEntry.EntryType.SERVICE_FEE, "fee", "کارمزد سفارش تبلیغ")
    if prepared.buffer:
        release_reservation_for_order(
            wallet, prepared.buffer, order.pk, f"settle-{order.pk}-buffer",
            description="بازگشت ذخیره موقت ریسک نرخ",
        )
    order.status = AdvertisingOrder.Status.COMPLETED
    order.save(update_fields=["status", "updated_at"])
    ad.remote_status = str(prepared.remote.get("status") or "")
    ad.remote_status_raw = prepared.remote
    ad.save(update_fields=["remote_status", "remote_status_raw", "updated_at"])
    previous = campaign.status
    campaign.status = map_remote_status_to_campaign(prepared.remote)
    campaign.save(update_fields=["status", "updated_at"])
    CampaignStatusHistory.objects.create(
        campaign=campaign, from_status=previous,
        to_status=campaign.status, note="تخصیص اعتبار با سند تلگرام تطبیق و تسویه شد",
    )
    AuditLog.objects.create(
        actor=actor, action="order.allocation_settled", entity_type="order", entity_id=order.pk,
        new_state={
            "remote_ad_id": ad.remote_ad_id, "evidence": prepared.evidence,
            "allocation_cost_irr": prepared.cost, "service_fee_irr": prepared.fee,
            "returned_buffer_irr": prepared.buffer,
        },
    )
    notify_customer(
        campaign.customer, "تخصیص اعتبار تأیید شد",
        "اعتبار تبلیغاتی با تلگرام تطبیق داده شد و ذخیره موقت به کیف پول بازگشت.",
        level="success", related_campaign_id=campaign.pk,
    )
    if campaign.status==Campaign.Status.REJECTED and previous!=campaign.status:
        from apps.campaigns.rejection_recovery import notify_decline
        notify_decline(campaign,ad)
    return order


def settle_confirmed_allocation(campaign_id, *, actor):
    campaign, order, ad, prepared = _load_settlement_context(campaign_id)
    if prepared is None:
        return order
    claim = campaign.status_history.filter(to_status=Campaign.Status.SUBMITTING).first()
    if not claim or claim.pk != prepared.claim_id or claim.created_at != prepared.claim_created_at:
        raise ValueError("سند ایجاد تبلیغ ثبت نشده است؛ بررسی دستی لازم است.")
    prepared = _fetch_settlement_evidence(campaign, order, ad, claim, prepared)
    return _commit_settlement(prepared, actor=actor)