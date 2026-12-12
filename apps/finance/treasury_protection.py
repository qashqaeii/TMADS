"""Read-only central exposure and opt-in serialized treasury admission.

The dashboard cache is never a funding authorization. All enabled admission
paths share one MySQL session lock; existing receipts remain the source of truth.
"""
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from functools import wraps
import logging

from django.conf import settings
from django.db import connection
from django.db.models import Exists, OuterRef, Sum
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.core.models import AuditLog
from apps.finance.models import AccountFundingTransfer, AdvertisingOrder
from apps.telegram_ads.client import TelegramAdsClient

logger = logging.getLogger(__name__)
LOCK_NAME = "gramads:central-treasury:v1"
ZERO = Decimal("0")
UNIT = Decimal("0.000000001")
ORDER_STATES = ("paid", "ready", "submitting")
TRANSFER_STATES = ("executing", "uncertain", "completed")


class TreasuryBlocked(ValueError):
    """No new central debit was authorized by this gate."""


def enabled():
    return bool(getattr(settings, "GRAMADS_TREASURY_PROTECTION_ENABLED", False))


def _amount(raw, *, positive=False):
    if isinstance(raw, bool):
        raise ValueError("invalid amount")
    try:
        value = Decimal(str(raw))
        if not value.is_finite() or value < ZERO or (positive and value == ZERO):
            raise ValueError("invalid amount")
        return value
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("invalid amount") from None


def _reserve(balance):
    floor = _amount(getattr(settings, "GRAMADS_TREASURY_MIN_RESERVE_TON", "0.5"))
    percent = _amount(getattr(settings, "GRAMADS_TREASURY_RESERVE_PERCENT", "5"))
    if percent > 100:
        raise ValueError("invalid reserve")
    return max(floor, balance * percent / 100).quantize(UNIT, rounding=ROUND_CEILING)


def exposure(*, order_id=None, operation_id=None, campaign_id=None):
    """Count central obligations once, separately from ambiguous provider debits.

    Completed child-account funding already left the central balance. An order
    with a bound legacy ad is also already allocated. Pending budget proposals
    are informational; executing increases are potential committed liabilities.
    """
    central = Campaign.objects.exclude(telegram_connection__connection_type="customer_owned")
    legacy = central.filter(telegram_connection__isnull=True)
    bound = TelegramAdvertisement.objects.filter(
        campaign_id__in=legacy.values("pk"),
    ).exclude(remote_ad_id="").values("campaign_id")
    orders = AdvertisingOrder.objects.filter(
        status__in=ORDER_STATES, campaign_id__in=central.values("pk"),
    ).exclude(campaign_id__in=bound).exclude(account_funding_transfer__status__in=TRANSFER_STATES)
    if order_id is not None:
        orders = orders.exclude(pk=order_id)
    order_total = orders.filter(ton_allocation__gt=0).aggregate(total=Sum("ton_allocation"))["total"] or ZERO
    invalid = orders.filter(ton_allocation__lte=0).count()
    # Do not silently drop paid obligations with broken ownership or missing campaigns.
    invalid += AdvertisingOrder.objects.filter(status__in=ORDER_STATES).annotate(
        valid_campaign=Exists(Campaign.objects.filter(
            pk=OuterRef("campaign_id"), customer_id=OuterRef("customer_id"),
        )),
    ).filter(valid_campaign=False).count()
    increases = RemoteAdOperation.objects.filter(
        advertisement__campaign_id__in=central.values("pk"), action="increase_budget",
    )
    active = increases.filter(status__in=("executing", "uncertain")).exclude(
        account_funding_transfer__status__in=TRANSFER_STATES,
    )
    if operation_id is not None:
        active = active.exclude(pk=operation_id)
    budget_total = ZERO
    for payload in active.values_list("request_payload", flat=True).iterator():
        try:
            if not isinstance(payload, dict):
                raise ValueError
            quote = payload.get("quote") or {}
            amount = _amount(payload.get("amount_ton"), positive=True)
            if (not isinstance(quote, dict) or quote.get("quote_status") != "locked"
                    or _amount(quote.get("ton_allocation"), positive=True) != amount):
                raise ValueError
            budget_total += amount
        except (ValueError, TypeError):
            invalid += 1

    transfers = AccountFundingTransfer.objects.filter(
        direction=AccountFundingTransfer.Direction.MAIN_TO_RELATED,
        status__in=("executing", "uncertain"),
    )
    uncertain_total = transfers.filter(currency="TON", amount__gt=0).aggregate(total=Sum("amount"))["total"] or ZERO
    invalid += transfers.exclude(currency="TON", amount__gt=0).count()

    # Legacy writes have no transfer receipt. A claimed/unbound creation or
    # executing/uncertain increase can conceal a debit; do not retry or guess.
    legacy_claimed = legacy.filter(status__in=("submitting", "reconciliation")).exclude(pk__in=bound)
    if campaign_id is not None:
        legacy_claimed = legacy_claimed.exclude(pk=campaign_id)
    legacy_budget = increases.filter(
        advertisement__campaign_id__in=legacy.values("pk"), status__in=("executing", "uncertain"),
    )
    if operation_id is not None:
        legacy_budget = legacy_budget.exclude(pk=operation_id)
    return {
        "paid_order_ton": order_total,
        "paid_order_count": orders.count(),
        "active_budget_ton": budget_total,
        "active_budget_count": active.count(),
        "queued_budget_count": increases.filter(status="pending").count(),
        "unresolved_transfer_ton": uncertain_total,
        "unresolved_transfer_count": transfers.count(),
        "legacy_unresolved_count": legacy_claimed.count() + legacy_budget.count(),
        "invalid_commitments": invalid,
    }


def evaluate(account, commitments, *, expected_account_id="", cached=False):
    """Pure conservative decision. Ambiguous debits are never assumed available."""
    result = {key: str(value) if isinstance(value, Decimal) else value
              for key, value in commitments.items()}
    result.update(status="unknown", reason="balance_unavailable", balance_ton=None,
                  reserve_ton=None, free_ton=None, shortfall_ton=None)
    try:
        if cached and (not account.get("ok") or account.get("stale") is not False):
            return result
        account_id = str(account.get("account_id") or "").strip()
        if (not account_id or str(account.get("currency") or "").upper() != "TON"
                or (expected_account_id and account_id != str(expected_account_id))):
            result["reason"] = "account_mismatch"
            return result
        balance = _amount(account.get("remaining" if cached else "remaining_budget"))
        reserve = _reserve(balance)
        total = commitments["paid_order_ton"] + commitments["active_budget_ton"]
        # An unresolved transfer may already be reflected in the live balance.
        # This is a conservative lower-bound estimate, not a confirmed debit.
        free = balance - reserve - total - commitments["unresolved_transfer_ton"]
        result.update(balance_ton=str(balance), reserve_ton=str(reserve),
                      free_ton=str(free), shortfall_ton=str(max(ZERO, -free)))
    except (ValueError, TypeError, AttributeError, KeyError, InvalidOperation):
        return result
    if commitments["invalid_commitments"]:
        result.update(status="blocked", reason="invalid_commitments")
    elif commitments["unresolved_transfer_count"] or commitments["legacy_unresolved_count"]:
        result.update(status="blocked", reason="unresolved_debit")
    elif free < ZERO:
        result.update(status="blocked", reason="coverage_shortfall")
    elif free <= reserve:
        result.update(status="caution", reason="low_headroom")
    else:
        result.update(status="healthy", reason="covered")
    return result


def _market_rate():
    """Only fresh cached market evidence, not the manual selling rate or UI estimate."""
    from apps.finance.services.ton_exchange_rate import get_cached_snapshot
    try:
        snapshot = get_cached_snapshot(allow_stale=False)
        if (snapshot is None or snapshot.source != "nobitex" or not snapshot.is_fresh
                or (timezone.now() - snapshot.fetched_at).total_seconds() < 0
                or (timezone.now() - snapshot.fetched_at).total_seconds()
                > settings.NOBITEX_MAX_RATE_AGE_SECONDS):
            return None
        return _amount(snapshot.best_ask_irr, positive=True)
    except Exception:
        return None


def summary():
    """Local-only report used by staff health checks; never refreshes providers."""
    from apps.operations.treasury_cache import read_treasury
    try:
        commitments = exposure()
        result = evaluate(read_treasury(), commitments, cached=True)
        rate = _market_rate()
        total = commitments["paid_order_ton"] + commitments["active_budget_ton"]
        result["market_rate_fresh"] = rate is not None
        result["market_irr_per_ton"] = str(rate) if rate is not None else None
        result["estimated_replacement_irr"] = (
            int((total * rate).to_integral_value(rounding=ROUND_CEILING)) if rate is not None else None
        )
    except Exception:
        logger.warning("treasury exposure report unavailable")
        result = {"status": "unknown", "reason": "exposure_unavailable"}
    result["enabled"] = enabled()
    return result


def _owned():
    with connection.cursor() as cursor:
        cursor.execute("SELECT IS_USED_LOCK(%s), CONNECTION_ID()", [LOCK_NAME])
        owner, current = cursor.fetchone()
    return owner is not None and owner == current


@contextmanager
def central_lock():
    """Serialize across web and workers on the production MySQL writer.

    Acquire before any admission transaction, and release after commit or
    provider attempt. No expiring Redis lease protects a monetary write.
    """
    if not enabled():
        yield
        return
    if connection.vendor != "mysql" or connection.in_atomic_block:
        raise TreasuryBlocked("بررسی ایمن خزانه در دسترس نیست؛ فعلاً دوباره پرداخت نکنید.")
    acquired = False
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT GET_LOCK(%s, %s)", [LOCK_NAME, 5])
            acquired = cursor.fetchone()[0] == 1
        if not acquired or not _owned():
            raise TreasuryBlocked("خزانه در حال بررسی است؛ کمی بعد دوباره تلاش کنید.")
    except TreasuryBlocked:
        if acquired:
            _release()
        raise
    except Exception as exc:
        if acquired:
            _release()
        raise TreasuryBlocked("بررسی ایمن خزانه در دسترس نیست.") from exc
    try:
        yield
    finally:
        _release()


def _release():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT RELEASE_LOCK(%s)", [LOCK_NAME])
            cursor.fetchone()
    except Exception:
        # Closing the session also releases its named lock; never mask the
        # original provider outcome with a lock-cleanup exception.
        logger.warning("treasury lock cleanup failed")
        try:
            connection.close()
        except Exception:
            logger.warning("treasury database session cleanup failed")


def _audit(reason, *, accepted, order_id=None, operation_id=None, campaign_id=None, data=None):
    entity_type = "order" if order_id else "remote_ad_operation" if operation_id else "campaign"
    AuditLog.objects.create(
        action="treasury.admitted" if accepted else "treasury.blocked",
        entity_type=entity_type, entity_id=order_id or operation_id or campaign_id,
        new_state={"reason": reason, **(data or {})},
    )


def require_capacity(amount, *, expected_account_id="", order_id=None,
                     operation_id=None, campaign_id=None, client=None):
    """Fresh provider read under the shared lock, excluding the current source once."""
    if not enabled():
        return
    requested = _amount(amount, positive=True)
    ids = dict(order_id=order_id, operation_id=operation_id, campaign_id=campaign_id)
    try:
        if connection.vendor != "mysql" or not _owned():
            raise ValueError("lock missing")
        account = (client if client is not None else TelegramAdsClient()).get_account()
        result = evaluate(account, exposure(**ids), expected_account_id=expected_account_id)
        allowed = (result["status"] in ("healthy", "caution")
                   and _amount(result["free_ton"]) >= requested and _owned())
        reason = "covered" if allowed else (
            "insufficient_headroom" if result["status"] in ("healthy", "caution") else result["reason"]
        )
    except Exception:
        allowed, reason, result = False, "verification_unavailable", {}
    _audit(reason, accepted=allowed, **ids, data={
        "requested_ton": str(requested),
        "balance_ton": result.get("balance_ton"),
        "reserve_ton": result.get("reserve_ton"),
        "free_ton": result.get("free_ton"),
    })
    if not allowed:
        raise TreasuryBlocked("ظرفیت مالی گرام‌ادز در حال بررسی است؛ تخصیص اعتبار جدید انجام نشد.")


def require_quote_coverage(amount, covered_irr, *, order_id=None, operation_id=None):
    """Protect NEW commitments against replacement-cost movement; never reprice paid orders."""
    if not enabled() or not getattr(settings, "GRAMADS_TREASURY_REQUIRE_FRESH_RATE", True):
        return
    rate = _market_rate()
    required = _amount(amount, positive=True)
    covered = _amount(covered_irr, positive=True)
    if rate is None or required * rate > covered:
        reason = "market_rate_unavailable" if rate is None else "quote_replacement_shortfall"
        _audit(reason, accepted=False, order_id=order_id, operation_id=operation_id,
               data={"requested_ton": str(required)})
        raise TreasuryBlocked("نرخ اعتبار نیازمند بررسی است؛ پیش‌فاکتور را به‌روزرسانی کنید.")


@contextmanager
def central_debit_guard(amount, *, expected_account_id="", order_id=None,
                        operation_id=None, campaign_id=None, client=None, quote_coverage_irr=None):
    if not enabled():
        yield
        return
    with central_lock():
        if quote_coverage_irr is not None:
            require_quote_coverage(amount, quote_coverage_irr, operation_id=operation_id)
        require_capacity(amount, expected_account_id=expected_account_id, order_id=order_id,
                         operation_id=operation_id, campaign_id=campaign_id, client=client)
        yield


def expected_account(campaign):
    if not campaign.telegram_connection_id:
        return ""
    related = campaign.telegram_connection.related_account
    if (campaign.telegram_connection.connection_type != "platform_managed"
            or related is None or not related.main_account_id):
        raise TreasuryBlocked("حساب مرکزی این سفارش قابل تأیید نیست.")
    return related.main_account_id


def checkout_lock(view):
    """Enclose the existing wizard atomic transaction; never lock draft/GET/direct routes."""
    @wraps(view)
    def wrapped(request, campaign_id=None):
        if (not enabled() or request.method != "POST" or campaign_id is None
                or request.POST.get("action") != "pay" or request.POST.get("goto_step")):
            return view(request, campaign_id=campaign_id)
        campaign = Campaign.objects.filter(
            pk=campaign_id, customer=request.user.customer_profile,
        ).select_related("telegram_connection").first()
        if campaign is None or (campaign.telegram_connection_id
                and campaign.telegram_connection.connection_type == "customer_owned"):
            return view(request, campaign_id=campaign_id)
        from django.contrib import messages
        from django.shortcuts import redirect
        try:
            with central_lock():
                return view(request, campaign_id=campaign_id)
        except TreasuryBlocked as exc:
            messages.error(request, str(exc))
            return redirect("campaigns:wizard", campaign_id=campaign_id)
    return wrapped
