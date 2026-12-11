import hashlib
import json
import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_GET

from apps.accounts.models import CustomerProfile
from apps.accounts.permissions import customer_required
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, Payment

from . import intelligent
from .models import SupportMessage, SupportTicket


@never_cache
@login_required
@customer_required
@require_GET
def ticket_list(request):
    tickets = SupportTicket.objects.filter(customer=request.user.customer_profile).order_by("-updated_at")
    return render(request, "support/list.html", {"tickets": tickets})


@never_cache
@login_required
@customer_required
@require_http_methods(["GET","POST"])
def ticket_create(request):
    customer=request.user.customer_profile
    posted=request.method=="POST"
    source=request.POST if posted else request.GET
    campaign,payment=intelligent.context(customer,source.get("campaign_id" if posted else "campaign"),
        source.get("payment_id" if posted else "payment"))
    pause=source.get("intent")=="pause" and campaign is not None
    subject=source.get("subject","").strip() if posted else (f"درخواست توقف کمپین {campaign.name}"[:120] if pause else "")
    body=source.get("body","").strip() if posted else ""
    topic=source.get("topic","")
    category=intelligent.classify(topic,subject[:120],body[:5000],campaign=campaign,payment=payment)
    if pause and not topic:
        category=SupportTicket.Category.SETTINGS
    report=intelligent.guide(customer,category,campaign=campaign,payment=payment)
    request_key=uuid.uuid4()
    valid_key=True
    if posted and source.get("request_key"):
        try:
            request_key=uuid.UUID(source["request_key"])
        except (ValueError,TypeError,AttributeError):
            valid_key=False
            messages.error(request,"شناسه فرم نامعتبر است؛ فرم را دوباره ارسال کنید.")
    if posted and source.get("action","create")=="create" and valid_key:
        if not subject or len(subject)>120 or not body or len(body)>5000:
            messages.error(request,"موضوع (حداکثر ۱۲۰) و شرح درخواست (حداکثر ۵۰۰۰ نویسه) الزامی هستند.")
        else:
            digest=hashlib.sha256(json.dumps([subject,body,str(campaign.pk) if campaign else "",
                str(payment.pk) if payment else "",category],ensure_ascii=False).encode()).hexdigest()
            with transaction.atomic():
                CustomerProfile.objects.select_for_update().get(pk=customer.pk)
                previous=SupportTicket.objects.filter(customer=customer,request_key=request_key).first()
                if previous:
                    if previous.request_digest==digest:
                        return redirect("support:detail",ticket_id=previous.pk)
                    messages.error(request,"این فرم قبلاً ثبت شده است؛ برای درخواست متفاوت فرم تازه باز کنید.")
                else:
                    # Recompute classification evidence, never accept client-provided priority.
                    report=intelligent.guide(customer,category,campaign=campaign,payment=payment)
                    order_ids=list(AdvertisingOrder.objects.filter(campaign_id=campaign.pk)[:2]) if campaign else []
                    order=order_ids[0] if len(order_ids)==1 and order_ids[0].customer_id==customer.pk else None
                    ticket=SupportTicket.objects.create(customer=customer,subject=subject,category=category,
                        related_campaign_id=campaign.pk if campaign else None,
                        related_payment_id=payment.pk if payment else None,
                        related_order_id=order.pk if order else None,priority=report["priority"],
                        triage_reason=report["code"],request_key=request_key,request_digest=digest)
                    SupportMessage.objects.create(ticket=ticket,author=request.user,body=body)
                    AuditLog.objects.create(actor=request.user,action="support.triaged",entity_type="support_ticket",
                        entity_id=ticket.pk,new_state={"category":category,"priority":ticket.priority,"reason":ticket.triage_reason})
                    messages.success(request,"تیکت ثبت شد؛ ثبت تیکت به معنی اجرای درخواست نیست.")
                    return redirect("support:detail",ticket_id=ticket.pk)
    elif posted and source.get("action") not in {"guide","create",None}:
        messages.error(request,"اقدام نامعتبر است.")
    existing=SupportTicket.objects.filter(customer=customer,status__in=["open","in_progress"],category=category)
    if campaign or payment:
        existing=existing.filter(related_campaign_id=campaign.pk if campaign else None,
            related_payment_id=payment.pk if payment else None)
    else:
        existing=existing.none()
    payment_choices=Payment.objects.filter(customer=customer,order__isnull=True).order_by("-created_at","-pk")[:10] if category==SupportTicket.Category.PAYMENT and not payment and not campaign else []
    return render(request,"support/create.html",{"campaign_id":campaign.pk if campaign else "",
        "payment_choices":payment_choices,
        "campaign":campaign,"payment":payment,"subject":subject,"body":body,"pause_request":pause,
        "topics":intelligent.TOPICS,"category":category,"guide":report,"request_key":str(request_key),
        "existing_tickets":existing.order_by("-updated_at")[:3]})


@never_cache
@login_required
@customer_required
@require_http_methods(["GET","POST"])
@transaction.atomic
def ticket_detail(request,ticket_id):
    tickets=SupportTicket.objects.filter(customer=request.user.customer_profile)
    if request.method=="POST":
        tickets=tickets.select_for_update()
    ticket=get_object_or_404(tickets,id=ticket_id)
    if request.method=="POST":
        action=request.POST.get("action","reply")
        body=request.POST.get("body","").strip()
        if action in {"resolve","reopen"}:
            target=SupportTicket.Status.RESOLVED if action=="resolve" else SupportTicket.Status.OPEN
            allowed=(ticket.status in {"open","in_progress"} if action=="resolve" else ticket.status=="resolved")
            if not allowed or request.POST.get("version")!=ticket.updated_at.isoformat():
                messages.error(request,"وضعیت گفتگو تغییر کرده است؛ دوباره بررسی کنید.")
            else:
                before=ticket.status
                if action=="reopen":
                    if not body or len(body)>5000:
                        messages.error(request,"برای بازگشایی، توضیح کوتاهی از مشکل باقی‌مانده بنویسید.")
                        return redirect("support:detail",ticket_id=ticket.pk)
                    SupportMessage.objects.create(ticket=ticket,author=request.user,body=body)
                ticket.status=target
                ticket.save(update_fields=["status","updated_at"])
                AuditLog.objects.create(actor=request.user,action="support.customer_"+action,entity_type="support_ticket",
                    entity_id=ticket.pk,previous_state={"status":before},new_state={"status":target})
                messages.success(request,"وضعیت گفتگو به‌روزرسانی شد.")
        elif action!="reply":
            messages.error(request,"اقدام نامعتبر است.")
        elif ticket.status in {SupportTicket.Status.CLOSED,SupportTicket.Status.RESOLVED}:
            messages.error(request,"این تیکت بسته است؛ برای ادامه از گزینه بازگشایی استفاده کنید.")
        elif not body or len(body)>5000:
            messages.error(request,"متن پیام (حداکثر ۵۰۰۰ نویسه) الزامی است.")
        elif request.POST.get("version") and request.POST["version"]!=ticket.updated_at.isoformat():
            messages.error(request,"گفتگو تغییر کرده است؛ پیش از ارسال دوباره پیام‌ها را بررسی کنید.")
        else:
            SupportMessage.objects.create(ticket=ticket,author=request.user,body=body)
            ticket.save(update_fields=["updated_at"])
        return redirect("support:detail",ticket_id=ticket.pk)
    return render(request,"support/detail.html",{"ticket":ticket,
        "guide":intelligent.ticket_guide(ticket),
        "thread_messages":ticket.messages.select_related("author").order_by("created_at","pk")})
