"""Manager-only support inbox and conversation actions."""
from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, OuterRef, Subquery, Case, When, Value, IntegerField
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from apps.accounts.permissions import staff_ops_required
from apps.core.models import AuditLog
from apps.notifications.services import notify_customer
from apps.support.models import SupportTicket, SupportMessage

OPEN = (SupportTicket.Status.OPEN, SupportTicket.Status.IN_PROGRESS)

@never_cache
@login_required
@staff_ops_required
@require_GET
def inbox(request):
    base = SupportTicket.objects.select_related("customer__user")
    latest = SupportMessage.objects.filter(ticket_id=OuterRef("pk")).order_by("-created_at", "-pk")
    rows = base.annotate(last_staff=Subquery(latest.values("is_staff")[:1]),
                         last_message_at=Subquery(latest.values("created_at")[:1]))
    waiting = Q(status__in=OPEN, last_staff=False)
    summary = rows.aggregate(open=Count("pk", filter=Q(status__in=OPEN)),
        waiting=Count("pk", filter=waiting),
        high=Count("pk", filter=Q(status__in=OPEN, priority=SupportTicket.Priority.HIGH)),
        resolved=Count("pk", filter=Q(status=SupportTicket.Status.RESOLVED)))
    queue = request.GET.get("queue", "waiting")
    if queue not in {"waiting", "overdue", "open", "high", "resolved", "all"}:
        queue = "waiting"
    filters = {"waiting": waiting, "overdue": waiting & Q(last_message_at__lte=timezone.now()-timedelta(hours=24)), "open": Q(status__in=OPEN),
               "high": Q(status__in=OPEN, priority=SupportTicket.Priority.HIGH),
               "resolved": Q(status=SupportTicket.Status.RESOLVED), "all": Q()}
    rows = rows.filter(filters[queue])
    category=request.GET.get("category","")
    if category not in SupportTicket.Category.values:
        category=""
    if category:
        rows=rows.filter(category=category)
    query = request.GET.get("q", "").strip()[:100]
    if query:
        rows = rows.filter(Q(subject__icontains=query) | Q(customer__user__username__icontains=query)
                           | Q(customer__display_name__icontains=query))
    rows = rows.annotate(rank=Case(When(priority=SupportTicket.Priority.HIGH, then=Value(0)),
        default=Value(1), output_field=IntegerField()))
    rows = rows.order_by("rank", "last_message_at", "created_at", "pk") if queue != "all" else rows.order_by("-updated_at", "-pk")
    return render(request, "operations/support_inbox.html", dict(summary=summary, queue=queue, query=query,
        category=category,topics=SupportTicket.Category.choices,
        page_obj=Paginator(rows, 25).get_page(request.GET.get("page"))))

@never_cache
@login_required
@staff_ops_required
@require_http_methods(["GET", "POST"])
def conversation(request, ticket_id):
    if request.method == "POST":
        with transaction.atomic():
            ticket = get_object_or_404(SupportTicket.objects.select_for_update(), pk=ticket_id)
            action = request.POST.get("action")
            body = request.POST.get("body", "").strip()
            priority = request.POST.get("priority")
            before = {"status": ticket.status, "priority": ticket.priority}
            if action == "reply":
                if ticket.status not in OPEN or not body or len(body) > 5000:
                    messages.error(request, "پاسخ معتبر فقط برای تیکت باز قابل ثبت است.")
                    return redirect("operations:support_detail", ticket_id=ticket.pk)
                # Reject stale browser submissions (also prevents duplicate retries).
                if request.POST.get("version") != ticket.updated_at.isoformat():
                    messages.error(request, "گفتگو تغییر کرده است؛ پیش از ارسال دوباره، پیام‌ها را بررسی کنید.")
                    return redirect("operations:support_detail", ticket_id=ticket.pk)
                SupportMessage.objects.create(ticket=ticket, author=request.user, body=body, is_staff=True)
                ticket.status = SupportTicket.Status.IN_PROGRESS
                notify_customer(ticket.customer, "پاسخ جدید پشتیبانی", "پاسخ جدید در تیکت شما ثبت شد.")
            elif action == "priority" and priority in SupportTicket.Priority.values and ticket.status in OPEN:
                ticket.priority = priority
            elif action == "resolve" and ticket.status in OPEN:
                ticket.status = SupportTicket.Status.RESOLVED
                notify_customer(ticket.customer, "تیکت حل شد", "درخواست پشتیبانی شما به وضعیت حل‌شده تغییر کرد.")
            elif action == "reopen" and ticket.status == SupportTicket.Status.RESOLVED:
                ticket.status = SupportTicket.Status.OPEN
            else:
                messages.error(request, "این اقدام برای وضعیت فعلی مجاز نیست.")
                return redirect("operations:support_detail", ticket_id=ticket.pk)
            ticket.save(update_fields=["status", "priority", "updated_at"])
            AuditLog.objects.create(actor=request.user, action="support."+action, entity_type="support_ticket",
                entity_id=ticket.pk, previous_state=before, new_state={"status": ticket.status, "priority": ticket.priority})
        messages.success(request, "تغییر ثبت شد.")
        return redirect("operations:support_detail", ticket_id=ticket.pk)
    ticket = get_object_or_404(SupportTicket.objects.select_related("customer__user"), pk=ticket_id)
    thread = Paginator(ticket.messages.select_related("author").order_by("-created_at", "-pk"), 50)
    page = thread.get_page(request.GET.get("page"))
    first_reply = ticket.messages.filter(is_staff=True).order_by("created_at").first()
    first_customer = ticket.messages.filter(is_staff=False).order_by("created_at").first()
    response_minutes = None
    if first_reply and first_customer and first_reply.created_at >= first_customer.created_at:
        response_minutes = int((first_reply.created_at-first_customer.created_at).total_seconds()//60)
    from apps.support.intelligent import ticket_guide,ticket_context
    campaign,payment=ticket_context(ticket)
    return render(request, "operations/support_conversation.html", dict(ticket=ticket, page_obj=page,
        guide=ticket_guide(ticket),related_campaign=campaign,related_payment=payment,
        thread_messages=list(reversed(page.object_list)), priority_choices=SupportTicket.Priority.choices,
        can_reply=ticket.status in OPEN, response_minutes=response_minutes))
