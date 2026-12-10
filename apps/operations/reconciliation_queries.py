"""Shared read-only reconciliation queries for finance and management alerts."""
from django.db.models import Q, F, OuterRef, Subquery, Exists, Value
from django.db.models.functions import Concat
from apps.finance.models import Wallet, WalletLedgerEntry, Payment


def reconciliation_flags():
    wallets = Wallet.objects.all()
    ledger = WalletLedgerEntry.objects.all()
    kinds = WalletLedgerEntry.EntryType
    payments = Payment.objects.filter(status=Payment.Status.VERIFIED)
    # Compare current balances to latest recorded balances, not sum of debit/credit kinds.
    latest = ledger.filter(wallet_id=OuterRef("pk")).order_by("-created_at", "-pk")
    flagged_wallets = wallets.annotate(
        last_available=Subquery(latest.values("balance_after_available")[:1]),
        last_reserved=Subquery(latest.values("balance_after_reserved")[:1]),
    ).filter(
        Q(last_available__isnull=False) & (~Q(available_irr=F("last_available")) | ~Q(reserved_irr=F("last_reserved")))
        | Q(last_available__isnull=True) & (Q(available_irr__gt=0) | Q(reserved_irr__gt=0))
    ).select_related("customer__user").order_by("pk")
    # Verify top-up receipt identity, wallet owner, kind and exact amount.
    receipt = ledger.filter(wallet__customer_id=OuterRef("customer_id"),
        idempotency_key=Concat(Value("payment-"), OuterRef("idempotency_key")),
        entry_type=kinds.DEPOSIT, amount_irr=OuterRef("amount_irr"), related_order_id__isnull=True)
    flagged_payments = payments.filter(order__isnull=True).annotate(receipt_ok=Exists(receipt)).filter(
        receipt_ok=False).select_related("customer__user").order_by("-created_at", "-pk")
    return flagged_wallets, flagged_payments
