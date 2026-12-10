"""Business analytics from local records; no provider requests or financial writes."""
from datetime import datetime, time, timedelta
from decimal import Decimal
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum, Q
from django.db.models.functions import TruncDate
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from apps.accounts.models import User
from apps.accounts.permissions import staff_ops_required
from apps.finance.models import AdvertisingOrder, WalletLedgerEntry, RefundRequest

def _bounds(start, end):
    zone = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(start, time.min), zone),
            timezone.make_aware(datetime.combine(end, time.min), zone))

def _daily(query, field, start, end, amount=False):
    lo, hi = _bounds(start, end)
    qs = query.filter(**{field + "__gte": lo, field + "__lt": hi})
    aggregate = Sum("amount_irr") if amount else Count("pk")
    return {row["day"]: int(row["value"] or 0) for row in
            qs.order_by().annotate(day=TruncDate(field)).values("day").annotate(value=aggregate)}

def _metric(label, current, previous, money=False):
    change = None if previous == 0 else round(Decimal(current-previous)*100/abs(previous), 1)
    return dict(label=label, current=current, previous=previous, change=change, money=money)

@never_cache
@login_required
@staff_ops_required
@require_GET
def business_analytics(request):
    period = request.GET.get("days", "30")
    days = int(period) if period in {"7", "30", "90"} else 30
    # Compare complete local calendar days; exclude today's partial observations.
    end = timezone.localdate()
    start = end - timedelta(days=days)
    previous = start - timedelta(days=days)
    customers = User.objects.filter(role=User.Role.CUSTOMER, is_superuser=False)
    orders = AdvertisingOrder.objects.filter(customer__user__role=User.Role.CUSTOMER,
                                              customer__user__is_superuser=False)
    ledger = WalletLedgerEntry.objects.filter(wallet__customer__user__role=User.Role.CUSTOMER,
                                              wallet__customer__user__is_superuser=False)
    specs = [
        ("registrations", "ثبت‌نام مشتریان", customers, "date_joined", False),
        ("orders", "سفارش‌های ایجادشده", orders, "created_at", False),
        ("fees", "کارمزد ثبت‌شده در دفتر مالی", ledger.filter(entry_type=WalletLedgerEntry.EntryType.SERVICE_FEE), "created_at", True),
        ("deposits", "واریز ثبت‌شده به کیف پول", ledger.filter(entry_type=WalletLedgerEntry.EntryType.DEPOSIT), "created_at", True),
    ]
    series = {}
    metrics = []
    for key, label, qs, field, money in specs:
        values = _daily(qs, field, previous, end, money)
        current = sum(value for day, value in values.items() if day >= start)
        prior = sum(value for day, value in values.items() if day < start)
        metrics.append(_metric(label, current, prior, money))
        series[key] = values
    lo, hi = _bounds(start, end)
    cohort = customers.filter(date_joined__gte=lo, date_joined__lt=hi)
    converted = orders.filter(customer__user__in=cohort, created_at__gte=lo, created_at__lt=hi,
        status__in=[AdvertisingOrder.Status.PAID, AdvertisingOrder.Status.READY_FOR_SUBMISSION,
                    AdvertisingOrder.Status.SUBMITTING, AdvertisingOrder.Status.COMPLETED]).values("customer_id").distinct().count()
    registered = metrics[0]["current"]
    conversion = round(Decimal(converted)*100/registered, 1) if registered else None
    status_counts = orders.filter(created_at__gte=lo, created_at__lt=hi).order_by().values("status").annotate(count=Count("pk"))
    labels = dict(AdvertisingOrder.Status.choices)
    breakdown = [dict(label=labels.get(row["status"], row["status"]), count=row["count"]) for row in status_counts]
    chart = []
    for key, label, _, _, money in specs:
        points = [dict(day=start+timedelta(days=i), value=series[key].get(start+timedelta(days=i), 0)) for i in range(days)]
        peak = max((max(0, p["value"]) for p in points), default=0)
        for p in points:
            p["height"] = max(0, p["value"])*100//peak if peak else 0
        chart.append(dict(key=key, label=label, money=money, points=points))
    return render(request, "operations/business_analytics.html", dict(days=days, periods=(7,30,90),
        start=start, last=end-timedelta(days=1), previous_start=previous, previous_last=start-timedelta(days=1),
        metrics=metrics, charts=chart, breakdown=breakdown, registered=registered, converted=converted, conversion=conversion))
