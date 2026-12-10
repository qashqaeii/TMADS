"""Read-only customer directory and dossier for platform managers."""
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.models import CustomerProfile, User
from apps.accounts.permissions import staff_ops_required
from apps.campaigns.models import Campaign
from apps.finance.models import AdvertisingOrder, WalletLedgerEntry, RefundRequest
from apps.support.models import SupportTicket


def _customers():
    # Manager-owned advertiser profiles must not appear in the customer directory.
    return CustomerProfile.objects.filter(user__role=User.Role.CUSTOMER,
                                          user__is_superuser=False).select_related("user", "wallet")


@never_cache
@login_required
@staff_ops_required
@require_GET
def customer_directory(request):
    base = _customers()
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    if status not in {"active", "suspended", "inactive"}:
        status = ""
    summary = base.aggregate(total=Count("pk"),
        active=Count("pk", filter=Q(user__is_active=True, is_suspended=False)),
        suspended=Count("pk", filter=Q(is_suspended=True)),
        inactive=Count("pk", filter=Q(user__is_active=False, is_suspended=False)))
    rows = base
    if query:
        rows = rows.filter(Q(display_name__icontains=query) | Q(company_name__icontains=query)
                           | Q(user__username__icontains=query) | Q(user__mobile__icontains=query))
    if status == "active":
        rows = rows.filter(user__is_active=True, is_suspended=False)
    elif status == "suspended":
        rows = rows.filter(is_suspended=True)
    elif status == "inactive":
        rows = rows.filter(user__is_active=False, is_suspended=False)
    rows = rows.annotate(campaign_count=Count("campaigns", distinct=True)).order_by("-created_at", "-pk")
    page = Paginator(rows, 25).get_page(request.GET.get("page"))
    return render(request, "operations/customers.html", {"page_obj": page, "summary": summary,
                  "query": query, "status": status})


@never_cache
@login_required
@staff_ops_required
@require_GET
def customer_detail(request, customer_id):
    customer = get_object_or_404(_customers(), pk=customer_id)
    tab = request.GET.get("tab", "campaigns")
    if tab not in {"campaigns", "orders", "ledger", "refunds", "tickets"}:
        tab = "campaigns"
    wallet = getattr(customer, "wallet", None)
    sources = {
        "campaigns": Campaign.objects.filter(customer=customer),
        "orders": AdvertisingOrder.objects.filter(customer=customer),
        "ledger": WalletLedgerEntry.objects.filter(wallet__customer=customer),
        "refunds": RefundRequest.objects.filter(customer=customer),
        "tickets": SupportTicket.objects.filter(customer=customer),
    }
    counts = {key: qs.count() for key, qs in sources.items()}
    page = Paginator(sources[tab].order_by("-created_at", "-pk"), 20).get_page(request.GET.get("page"))
    tabs = [(key, label, counts[key]) for key, label in [
        ("campaigns", "کمپین‌ها"), ("orders", "سفارش‌ها"), ("ledger", "گردش کیف پول"),
        ("refunds", "بازپرداخت‌ها"), ("tickets", "تیکت‌ها")]]
    return render(request, "operations/customer_detail.html", {"customer": customer, "wallet": wallet,
                  "tab": tab, "tabs": tabs, "page_obj": page, "counts": counts})
