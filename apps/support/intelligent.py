"""Deterministic support triage using local, tenant-scoped evidence only."""
import re
from datetime import timedelta
from uuid import UUID

from django.db.models import Q
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from apps.campaigns.models import Campaign
from apps.campaigns.ownership import get_customer_campaign
from apps.finance.models import AdvertisingOrder, Payment, Wallet, WalletLedgerEntry, RefundRequest, AccountFundingTransfer
from apps.telegram_ads.models import RelatedAccountRequest
from .models import SupportTicket

C=SupportTicket.Category
P=SupportTicket.Priority
TOPICS=C.choices
KEYWORDS={
    C.PAYMENT:("پرداخت","زیبال","درگاه","شارژ","تراکنش بانکی"),
    C.WALLET:("کیف پول","موجودی","رزرو","کسر اعتبار"),
    C.REFUND:("بازپرداخت","استرداد","لغو سفارش","برگشت پول"),
    C.REJECTION:("رد شده","رد شدن","ریجکت","رد تبلیغ","declined"),
    C.SETTINGS:("توقف","ادامه تبلیغ","cpm","سقف روزانه","تغییر بودجه"),
    C.ACCOUNT:("حساب تلگرام","اتصال حساب","توکن","حساب اختصاصی","ایجاد حساب"),
    C.CAMPAIGN:("کمپین","تبلیغ","انتشار","تأیید تلگرام"),
}
SPECIFIC=(C.PAYMENT,C.WALLET,C.REFUND,C.REJECTION,C.SETTINGS,C.ACCOUNT)


def classify(topic="",subject="",body="",*,campaign=None,payment=None):
    if topic in C.values and topic!=C.GENERAL:
        return topic
    if payment:
        return C.PAYMENT
    text=re.sub(r"\s+"," ",(subject+" "+body).replace("ي","ی").replace("ك","ک").replace("\u200c"," ")).casefold()
    text=text.replace("بازپرداخت","استرداد").replace("باز پرداخت","استرداد")
    matches=[key for key in SPECIFIC if any(word in text for word in KEYWORDS[key])]
    if len(matches)==1:
        return matches[0]
    if len(matches)>1:
        return C.GENERAL
    if campaign or any(word in text for word in KEYWORDS[C.CAMPAIGN]):
        return C.CAMPAIGN
    return C.GENERAL


def _uuid(value):
    try:
        return UUID(str(value))
    except (TypeError,ValueError,AttributeError):
        raise Http404("درخواست یافت نشد.") from None


def owned_payment(customer,value):
    payment=Payment.objects.filter(pk=_uuid(value),customer=customer).first()
    if not payment or (payment.order_id and payment.order.customer_id!=customer.pk):
        raise Http404("پرداخت یافت نشد.")
    return payment


def context(customer,campaign_id="",payment_id=""):
    campaign=get_customer_campaign(customer,campaign_id) if campaign_id else None
    payment=owned_payment(customer,payment_id) if payment_id else None
    if payment and payment.order_id:
        linked=get_customer_campaign(customer,payment.order.campaign_id)
        if campaign and campaign.pk!=linked.pk:
            raise Http404("سفارش با کمپین مطابقت ندارد.")
        campaign=linked
    return campaign,payment


def _result(title,body,code,*,priority=P.NORMAL,route="",args=(),observed=None):
    return {"title":title,"body":body,"code":code,"priority":priority,
            "url":reverse(route,args=args) if route else "","observed_at":observed,
            "action":"مشاهده و پیگیری" if route else ""}


def _wallet_issue(customer):
    wallet=Wallet.objects.filter(customer=customer).first()
    if not wallet:
        return False
    last=wallet.ledger_entries.order_by("-created_at","-pk").first()
    return ((wallet.available_irr,wallet.reserved_irr)!=(last.balance_after_available,last.balance_after_reserved)
            if last else bool(wallet.available_irr or wallet.reserved_irr))


def _payment(customer,payment):
    if not payment:
        return _result("پرداخت موردنظر را انتخاب کنید","از فهرست پرداخت‌های اخیر همین فرم انتخاب کنید یا شناسه درخواست را برای پشتیبانی بفرستید. اگر پول کسر شده، پرداخت تازه انجام ندهید.",
            "payment_selection",route="finance:transactions")
    route="finance:payment_result" if payment.gateway=="zibal" and not payment.order_id else "finance:transactions"
    args=(payment.pk,) if route=="finance:payment_result" else ()
    if payment.status==Payment.Status.VERIFIED and not payment.order_id:
        receipt=WalletLedgerEntry.objects.filter(wallet__customer=customer,entry_type=WalletLedgerEntry.EntryType.DEPOSIT,
            idempotency_key="payment-"+payment.idempotency_key,amount_irr=payment.amount_irr,related_order_id__isnull=True).exists()
        if not receipt or payment.amount_irr<=0 or _wallet_issue(customer):
            return _result("پرداخت نیازمند تطبیق مالی","وضعیت پرداخت تأیید شده است، اما سند شارژ یا مانده کیف پول نیازمند بررسی است. دوباره پرداخت نکنید.",
                "payment_mismatch",priority=P.HIGH,route=route,args=args,observed=payment.updated_at)
        return _result("سند شارژ ثبت شده","پرداخت تأیید شده و سند واریز مطابق مبلغ آن ثبت شده است. این به معنی باقی‌ماندن تمام مبلغ در موجودی فعلی نیست؛ ممکن است بخشی از اعتبار مصرف یا رزرو شده باشد.",
            "payment_credited",route="finance:wallet",observed=payment.updated_at)
    if payment.status==Payment.Status.VERIFIED:
        return _result("پرداخت سفارش تأیید شده","وضعیت پرداخت ثبت شده است؛ تأیید پرداخت به معنی تسویه تبلیغ یا تأیید تلگرام نیست. وضعیت سفارش را جداگانه بررسی کنید.",
            "order_payment_verified",route=route,args=args,observed=payment.updated_at)
    from apps.finance.payment_recovery import needs_review, enabled, MAX_AGE, MAX_ATTEMPTS
    if needs_review().filter(pk=payment.pk).exists() or (payment.status==Payment.Status.REDIRECTED
            and payment.gateway=="zibal" and (payment.recovery_attempts>=MAX_ATTEMPTS
                or payment.created_at<timezone.now()-MAX_AGE)):
        return _result("پرداخت نیازمند بررسی تکمیلی","نتیجه پرداخت قطعی نیست. شناسه همین درخواست را نگه دارید و پرداخت مجدد انجام ندهید.",
            "payment_review",priority=P.HIGH,route=route,args=args,observed=payment.updated_at)
    if payment.status==Payment.Status.REDIRECTED:
        automatic=enabled() and payment.gateway=="zibal"
        return _result("در انتظار تأیید پرداخت",
            ("بازیابی خودکار پرداخت در تنظیمات فعال است؛ برای نتیجه همین درخواست را بررسی کنید. " if automatic else "نتیجه قطعی در سیستم ثبت نشده است. ")+
            "اگر مبلغی کسر شده، دوباره پرداخت نکنید. در صفحه نتیجه امکان پیگیری وجود دارد.",
            "payment_pending",route=route,args=args,observed=payment.updated_at)
    return _result("پرداخت تکمیل نشده","سند پرداخت تأییدشده برای این درخواست ثبت نشده است. اگر مبلغ از بانک کسر شده، با پشتیبانی پیگیری کنید؛ از تکرار پرداخت خودداری کنید.",
        "payment_unconfirmed",route=route,args=args,observed=payment.updated_at)


def _campaign(c,topic):
    if not c:
        return _result("کمپین موردنظر را انتخاب کنید","جزئیات کمپین را باز کنید تا وضعیت و راهکار متناسب با همان تبلیغ نمایش داده شود.",
            "campaign_selection",route="campaigns:list")
    route="campaigns:detail"
    args=(c.pk,)
    def result(title,body,code,priority=P.NORMAL,observed=None):
        return _result(title,body,code,priority=priority,route=route,args=args,observed=observed or c.updated_at)
    orders=list(AdvertisingOrder.objects.filter(campaign_id=c.pk)[:2])
    if len(orders)>1 or any(o.customer_id!=c.customer_id for o in orders):
        return result("سابقه مالی نیازمند بررسی","سفارش جدید یا پرداخت مجدد ثبت نکنید.","order_mismatch",P.HIGH)
    funding=AccountFundingTransfer.objects.filter(Q(order__campaign_id=c.pk)|Q(operation__advertisement__campaign=c)).filter(
        Q(status__in=["uncertain","executing"])|Q(reconcile_reason="failed_review")).exists()
    if c.status==Campaign.Status.RECONCILIATION or funding or c.remote_ads.filter(operations__status="uncertain").exists():
        return result("نتیجه عملیات نیازمند تطبیق","نتیجه ارسال یا انتقال قطعی نیست. برای جلوگیری از تبلیغ یا برداشت تکراری، درخواست مشابه ثبت نکنید.",
            "campaign_reconciliation",P.HIGH)
    if topic==C.REFUND:
        order=orders[0] if orders else None
        refund=RefundRequest.objects.filter(order=order,customer=c.customer).order_by("-created_at","-pk").first() if order else None
        if refund and refund.status==RefundRequest.Status.PAID:
            receipt=WalletLedgerEntry.objects.filter(wallet__customer=c.customer,related_order_id=order.pk,
                idempotency_key=f"refund-release-order-{order.pk}",entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE,
                amount_irr=refund.amount_irr).exists()
            if receipt and refund.amount_irr>0 and order.status==AdvertisingOrder.Status.CANCELLED and not _wallet_issue(c.customer):
                return result("آزادسازی رزرو ثبت شده","سند آزادسازی رزرو این سفارش ثبت شده است. تاریخچه کیف پول را بررسی کنید؛ مبلغ فعلی ممکن است تغییر کرده باشد.","refund_recorded")
            return result("بازپرداخت نیازمند تطبیق","وضعیت بازپرداخت ثبت شده اما سند مالی منطبق احراز نشد.","refund_mismatch",P.HIGH)
        if refund and refund.status in {RefundRequest.Status.OPEN,RefundRequest.Status.REVIEW,RefundRequest.Status.APPROVED}:
            return result("درخواست بازپرداخت در جریان است","درخواست قبلی را پیگیری کنید؛ درخواست تکراری لازم نیست.","refund_pending")
        from apps.finance.order_cancellation import can_cancel
        if order and can_cancel(c,order):
            return result("امکان لغو پیش از ارسال","از گزینه لغو سفارش در جزئیات کمپین استفاده کنید. سیستم شرایط و مبلغ رزرو را هنگام تأیید دوباره کنترل می‌کند.","cancel_available")
        return result("بازپرداخت نیازمند بررسی شرایط","رد یا توقف تبلیغ به معنی بازگشت ریالی اعتبار نیست. در صورت نیاز، پشتیبانی مدارک را بررسی می‌کند.","refund_review")
    if c.status==Campaign.Status.REJECTED:
        from apps.campaigns.rejection_recovery import panel
        report=panel(c).get("rejection",{})
        return result(report.get("label","تبلیغ رد شده"),report.get("hint","دلیل رد را در جزئیات کمپین بررسی کنید.")+
            " از راهنمای رفع مشکل استفاده کنید؛ برای اصلاح تبلیغ واجد شرایط پرداخت جدید لازم نیست.",
            "rejection_guide",observed=report.get("observed_at"))
    if topic==C.SETTINGS:
        if c.remote_ads.filter(operations__status__in=["pending","executing"]).exists():
            return result("درخواست تغییر تبلیغ در جریان است","تاریخچه درخواست‌ها را بررسی کنید؛ نتیجه قطعی نشده و نباید درخواست مشابه ارسال شود.","settings_pending")
        if c.status in {Campaign.Status.ACTIVE,Campaign.Status.PAUSED}:
            return _result("مدیریت تبلیغ از پنل","توقف، ادامه، تغییر CPM یا سقف روزانه را از مدیریت تبلیغ انجام دهید. ثبت درخواست به معنی اجرای قطعی نیست.",
                "settings_guide",route="campaigns:remote_management",args=args,observed=c.updated_at)
    if c.status in {Campaign.Status.DRAFT,Campaign.Status.AWAITING_PAYMENT}:
        return _result("ساخت کمپین هنوز کامل نشده","ادامه ساخت و پیش‌نمایش را در استودیو بررسی کنید؛ راهنما هیچ پرداختی انجام نمی‌دهد.",
            "campaign_draft",route="campaigns:wizard",args=args,observed=c.updated_at)
    if c.status==Campaign.Status.READY_FOR_SUBMISSION and c.telegram_connection_id and c.telegram_connection.connection_type=="customer_owned":
        return result("آماده ارسال از حساب اختصاصی","در جزئیات کمپین وضعیت و گزینه تأیید ارسال مستقیم را بررسی کنید. ارسال یا مصرف اعتبار نیاز به تأیید خودتان دارد.","direct_ready")
    if c.status in {Campaign.Status.PENDING_REVIEW,Campaign.Status.READY_FOR_SUBMISSION,Campaign.Status.SUBMITTING,Campaign.Status.AWAITING_TELEGRAM}:
        return result("وضعیت ثبت‌شده: "+c.get_status_display(),"درخواست در مسیر بررسی یا ارسال است. نتیجه از صفحه کمپین قابل پیگیری است؛ ثبت سفارش مجدد لازم نیست.","campaign_pending")
    ads=list(c.remote_ads.exclude(remote_ad_id="")[:2])
    stamp=ads[0].detail_synced_at if len(ads)==1 else None
    if not stamp or stamp>timezone.now() or stamp<timezone.now()-timedelta(minutes=30):
        return result("آخرین وضعیت محلی: "+c.get_status_display(),"اطلاعات تازه تلگرام در دسترس این راهنما نیست؛ وضعیت زنده یا نمایش تبلیغ را تضمین نمی‌کنیم.","campaign_stale")
    return result("آخرین وضعیت ثبت‌شده: "+c.get_status_display(),"آمار و تاریخچه همان تبلیغ را در جزئیات مشاهده کنید. این پاسخ استعلام لحظه‌ای تلگرام نیست.","campaign_observed",observed=stamp)


def _account(customer,campaign=None):
    if campaign and campaign.telegram_connection_id and campaign.telegram_connection.connection_type=="customer_owned":
        conn=campaign.telegram_connection
        return _result("وضعیت ثبت‌شده اتصال: "+conn.get_status_display(),"اتصال حساب اختصاصی را بررسی کنید؛ توکن یا رمز عبور را ارسال نکنید.",
            "account_connection",route="accounts:telegram_connection",observed=conn.last_checked_at)
    related=RelatedAccountRequest.objects.filter(customer=customer).first()
    if related and (related.status==RelatedAccountRequest.Status.UNCERTAIN or related.auto_state=="uncertain"):
        return _result("ایجاد حساب نیازمند تطبیق","درخواست جدید ایجاد نکنید؛ نتیجه درخواست قبلی باید بررسی شود.",
            "account_uncertain",priority=P.HIGH,route="accounts:related_account",observed=related.updated_at)
    if campaign and campaign.telegram_connection_id:
        conn=campaign.telegram_connection
        return _result("وضعیت ثبت‌شده اتصال: "+conn.get_status_display(),"وضعیت ثبت‌شده اتصال را بررسی کنید. هیچ توکن یا رمز عبوری برای پشتیبانی ارسال نکنید.",
            "account_connection",route="accounts:telegram_connection",observed=conn.last_checked_at)
    if not related:
        return _result("حساب تبلیغاتی را بررسی کنید","برای ایجاد حساب مرتبط یا اتصال حساب اختصاصی از تنظیمات حساب استفاده کنید.",
            "account_setup",route="accounts:telegram_connection")
    return _result("وضعیت درخواست حساب: "+related.get_status_display(),"جزئیات درخواست و اتصال حساب را در بخش حساب تبلیغاتی مشاهده کنید.",
        "account_status",route="accounts:related_account",observed=related.updated_at)


def guide(customer,topic,*,campaign=None,payment=None):
    if campaign:
        campaign=get_customer_campaign(customer,campaign.pk)
    if payment:
        payment=owned_payment(customer,payment.pk)
        if payment.order_id and (not campaign or payment.order.campaign_id!=campaign.pk):
            raise Http404("سفارش با کمپین مطابقت ندارد.")
    if topic==C.PAYMENT:
        return _payment(customer,payment)
    if topic==C.WALLET:
        if _wallet_issue(customer):
            return _result("مانده کیف پول نیازمند تطبیق","اختلاف احتمالی با آخرین سند مالی وجود دارد. هیچ اصلاح حدسی یا پرداخت مجدد انجام ندهید.",
                "wallet_mismatch",priority=P.HIGH,route="finance:wallet")
        return _result("موجودی و رزرو دو بخش متفاوت‌اند","مبلغ قابل استفاده و مبلغ رزرو سفارش‌ها را در کیف پول بررسی کنید. رزرو به معنی هزینه قطعی تبلیغ نیست.",
            "wallet_guide",route="finance:wallet")
    if topic==C.ACCOUNT:
        return _account(customer,campaign)
    if topic in {C.CAMPAIGN,C.REFUND,C.REJECTION,C.SETTINGS}:
        return _campaign(campaign,topic)
    return _result("راهنمای پشتیبانی","موضوع را انتخاب کنید تا راهنمای متناسب نمایش داده شود. در هر صورت امکان ثبت درخواست انسانی وجود دارد.","general")


def ticket_context(ticket):
    try:
        return context(ticket.customer,ticket.related_campaign_id,ticket.related_payment_id)
    except Http404:
        return None,None


def ticket_guide(ticket):
    campaign,payment=ticket_context(ticket)
    return guide(ticket.customer,ticket.category,campaign=campaign,payment=payment)


def summary():
    from django.db.models import Count, OuterRef, Subquery
    from .models import SupportMessage
    latest=SupportMessage.objects.filter(ticket_id=OuterRef("pk")).order_by("-created_at","-pk")
    open_rows=SupportTicket.objects.filter(status__in=["open","in_progress"]).annotate(
        last_staff=Subquery(latest.values("is_staff")[:1]),last_message_at=Subquery(latest.values("created_at")[:1]))
    waiting=open_rows.filter(last_staff=False)
    return {"waiting":waiting.count(),"overdue":waiting.filter(last_message_at__lte=timezone.now()-timedelta(hours=24)).count(),
        "high":open_rows.filter(priority=P.HIGH).count(),
        "classified":SupportTicket.objects.exclude(triage_reason="").count(),
        "open_by_category":{row["category"]:row["n"] for row in open_rows.values("category").annotate(n=Count("pk"))}}
