"""Wallet settlement for successful AI requests. Rates are verified operator configuration."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from django.conf import settings
from apps.finance.models import Wallet, WalletLedgerEntry
from .provider import AiError


def rates():
    try:
        model = settings.ARVAN_AI_MODEL
        if settings.ARVAN_AI_BILLING_MODEL != model:
            raise ValueError()
        values = tuple(Decimal(str(getattr(settings, key))) for key in (
            "ARVAN_AI_INPUT_IRR_PER_MILLION", "ARVAN_AI_OUTPUT_IRR_PER_MILLION"))
        if any(not v.is_finite() or v <= 0 or v > 10**12 for v in values):
            raise ValueError()
        return values
    except (AttributeError, InvalidOperation, ValueError, TypeError):
        raise AiError("pricing_unavailable") from None


def price(input_tokens, output_tokens, tariff):
    if any(type(n) is not int or n < 0 for n in (input_tokens, output_tokens)):
        raise AiError("usage_unavailable")
    cost = (input_tokens * tariff[0] + output_tokens * tariff[1]) / Decimal(1000000)
    # Round up to one toman so the displayed debit matches the ledger.
    return int((cost * 3 / 10).to_integral_value(rounding=ROUND_CEILING)) * 10


def lock_wallet(customer):
    wallet, _ = Wallet.objects.get_or_create(customer=customer)
    return Wallet.objects.select_for_update().get(pk=wallet.pk)


def settle(wallet, job, amount):
    key = f"ai-service:{job.pk}"
    existing = WalletLedgerEntry.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.wallet_id != wallet.pk or existing.amount_irr != amount:
            raise AiError("billing_conflict")
        return existing
    if wallet.available_irr < amount:
        raise AiError("insufficient_balance")
    if not amount:
        return None
    wallet.available_irr -= amount
    wallet.save(update_fields=["available_irr", "updated_at"])
    return WalletLedgerEntry.objects.create(
        wallet=wallet, entry_type=WalletLedgerEntry.EntryType.SERVICE_FEE,
        amount_irr=amount, balance_after_available=wallet.available_irr,
        balance_after_reserved=wallet.reserved_irr, idempotency_key=key,
        description="هزینه استفاده از هوش مصنوعی",
    )
