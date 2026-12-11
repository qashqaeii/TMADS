"""Read-only financial oversight. Amounts are aggregated in IRR, never float."""
from datetime import datetime, time, timedelta
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Sum, Q, F, OuterRef, Subquery, Exists
from django.db.models.functions import Concat
from django.db.models import Value
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from apps.accounts.permissions import staff_ops_required
from apps.finance.models import Wallet, WalletLedgerEntry, Payment, RefundRequest, AccountFundingTransfer
from apps.operations.views import _telegram_ads_treasury


def _total(qs, field="amount_irr"):
    return qs.aggregate(total=Sum(field))["total"] or 0


@never_cache
@login_required
@staff_ops_required
@require_GET
def financial_center(request):
    raw_days = request.GET.get("days", "30")
    days = int(raw_days) if raw_days in {"7", "30", "90"} else 30
    today = timezone.localdate()
    start = today - timedelta(days=days)
    lower = timezone.make_aware(datetime.combine(start, time.min), timezone.get_current_timezone())
    upper = timezone.make_aware(datetime.combine(today, time.min), timezone.get_current_timezone())
    # All wallets, including manager-owned advertiser wallets, are obligations.
    wallets = Wallet.objects.all()
    balances = wallets.aggregate(available=Sum("available_irr"), reserved=Sum("reserved_irr"), count=Count("pk"))
    available = balances["available"] or 0
    reserved = balances["reserved"] or 0
    ledger = WalletLedgerEntry.objects.all()
    period_ledger = ledger.filter(created_at__gte=lower, created_at__lt=upper)
    kinds = WalletLedgerEntry.EntryType
    flows = {row["entry_type"]: row["total"] or 0 for row in
             period_ledger.order_by().values("entry_type").annotate(total=Sum("amount_irr"))}
    flow_rows = [{"label": label, "amount": flows.get(kind, 0)} for kind, label in kinds.choices]
    payments = Payment.objects.filter(status=Payment.Status.VERIFIED)
    # Current verified status grouped by creation date, not settlement date.
    verified = payments.exclude(gateway="fake").filter(created_at__gte=lower, created_at__lt=upper)
    sandbox = payments.filter(gateway="fake", created_at__gte=lower, created_at__lt=upper)
    refund_queue = RefundRequest.objects.filter(status__in=[RefundRequest.Status.OPEN, RefundRequest.Status.REVIEW])
    funding = AccountFundingTransfer.objects.filter(status=AccountFundingTransfer.Status.UNCERTAIN)
    from .reconciliation_queries import reconciliation_flags
    flagged_wallets, flagged_payments = reconciliation_flags()
    tab = request.GET.get("tab", "ledger")
    if tab not in {"ledger", "payments", "wallet_flags", "payment_flags", "payment_recovery","allocation_review"}:
        tab = "ledger"
    query = request.GET.get("q", "").strip()[:100]
    kind = request.GET.get("kind", "")
    if kind not in kinds.values:
        kind = ""
    if tab == "ledger":
        rows = period_ledger.select_related("wallet__customer__user").order_by("-created_at", "-pk")
        if kind:
            rows = rows.filter(entry_type=kind)
        if query:
            rows = rows.filter(Q(wallet__customer__user__username__icontains=query) | Q(wallet__customer__display_name__icontains=query))
    elif tab == "payments":
        rows = Payment.objects.filter(created_at__gte=lower, created_at__lt=upper).select_related("customer__user").order_by("-created_at", "-pk")
        if query:
            rows = rows.filter(Q(customer__user__username__icontains=query) | Q(customer__display_name__icontains=query))
    elif tab == "payment_recovery":
        from apps.finance.payment_recovery import needs_review
        rows = needs_review().select_related("customer__user").order_by("-updated_at","-pk")
        if query:
            rows = rows.filter(Q(customer__user__username__icontains=query) | Q(customer__display_name__icontains=query))
    elif tab == "allocation_review":
        from apps.finance.financial_recovery import allocation_review
        rows=allocation_review().select_related("customer__user").order_by("-updated_at","-pk")
        if query:
            rows=rows.filter(Q(customer__user__username__icontains=query)|Q(customer__display_name__icontains=query))
    elif tab == "wallet_flags":
        rows = flagged_wallets
        if query:
            rows = rows.filter(Q(customer__user__username__icontains=query) | Q(customer__display_name__icontains=query))
    else:
        rows = flagged_payments
        if query:
            rows = rows.filter(Q(customer__user__username__icontains=query) | Q(customer__display_name__icontains=query))
    from apps.finance.payment_recovery import summary, REASON_LABELS
    recovery = summary()
    from apps.finance.financial_recovery import summary as financial_summary
    financial_recovery=financial_summary()
    page_obj = Paginator(rows, 25).get_page(request.GET.get("page"))
    if tab == "payment_recovery":
        for row in page_obj:
            row.recovery_label=REASON_LABELS.get(row.recovery_reason,"وضعیت بررسی نیازمند تطبیق است")
    treasury = _telegram_ads_treasury()
    return render(request, "operations/financial_center.html", {
        "days": days, "periods": (7,30,90), "start": start, "last": today-timedelta(days=1),
        "available": available, "reserved": reserved, "liability": available+reserved,
        "wallet_count": balances["count"], "verified_amount": _total(verified), "verified_count": verified.count(),
        "sandbox_amount": _total(sandbox), "sandbox_count": sandbox.count(),
        "fee_amount": flows.get(kinds.SERVICE_FEE, 0), "deposit_amount": flows.get(kinds.DEPOSIT, 0),
        "allocation_amount": flows.get(kinds.CREDIT_ALLOCATION, 0), "flow_rows": flow_rows,
        "refund_count": refund_queue.count(), "refund_amount": _total(refund_queue),
        "funding_count": funding.count(), "wallet_flags": flagged_wallets.count(), "payment_flags": flagged_payments.count(),
        "treasury": treasury, "tab": tab, "query": query, "kind": kind, "kind_choices": kinds.choices,
        "page_obj": page_obj, "payment_recovery":recovery,"financial_recovery":financial_recovery,
    })
