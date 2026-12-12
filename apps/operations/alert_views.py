"""Computed management alerts; no messages, external calls or financial writes."""
from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Min, OuterRef, Subquery
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from apps.accounts.permissions import staff_ops_required
from apps.campaigns.models import Campaign, CampaignAutoSubmission, RemoteAdOperation
from apps.finance.models import AccountFundingTransfer, RefundRequest
from apps.finance.services.ton_exchange_rate import get_cached_snapshot, resolve_manual_snapshot
from apps.notifications.models import SmsOutbox
from apps.support.models import SupportTicket, SupportMessage
from apps.telegram_ads.models import RelatedAccountRequest, APIRequestLog
from .reconciliation_queries import reconciliation_flags


def collect_alerts(now=None, *, exclude=(), health=None, maintenance=None):
    now = now or timezone.now()
    rows = []

    def add(key, title, group, severity, count, route, query="", note="", since=None):
        if count and key not in exclude:
            rows.append(dict(key=key, title=title, group=group, severity=severity, count=count,
                             url=reverse("operations:"+route)+query, note=note, since=since))

    def queue(key, title, group, severity, qs, route, query, note):
        if key in exclude:
            return
        result = qs.aggregate(count=Count("pk"), oldest=Min("updated_at"))
        add(key, title, group, severity, result["count"], route, query, note, result["oldest"])

    wallet_flags, payment_flags = reconciliation_flags()
    add("wallet", "اختلاف احتمالی مانده کیف پول", "finance", "critical", wallet_flags.count(),
        "financial_center", "?tab=wallet_flags#financial-records", "مانده فعلی را با آخرین سند بررسی کنید؛ اصلاح خودکار انجام نمی‌شود.")
    add("payment", "شارژ تأییدشده بدون سند منطبق", "finance", "critical", payment_flags.count(),
        "financial_center", "?tab=payment_flags#financial-records", "مالک، مبلغ و شناسه سند واریز را تطبیق دهید.")
    for key, title, model, route, group in [
        ("funding", "انتقال اعتبار نامطمئن", AccountFundingTransfer, "funding_transfers", "finance"),
        ("remote", "عملیات تبلیغ نامطمئن", RemoteAdOperation, "remote_operations", "operations"),
        ("account", "ایجاد حساب نامطمئن", RelatedAccountRequest, "related_accounts", "operations"),
    ]:
        qs = model.objects.filter(status=model.Status.UNCERTAIN)
        if model is AccountFundingTransfer:
            from apps.finance.financial_recovery import transfer_review
            queue(key,title,group,"critical",transfer_review(),route,"?status=attention",
                "نتیجه انتقال یا رزرو نیازمند بررسی است؛ اجرای مجدد ممنوع.")
            continue
        if model is RelatedAccountRequest:
            qs = qs.exclude(auto_state="recovery")
        queue(key, title, group, "critical", qs,
              route, "?status=uncertain", "ابتدا نتیجه عملیات را تطبیق دهید؛ اجرای دوباره توصیه نمی‌شود.")
    queue("auto_submission_review", "پردازش سیستمی نیازمند بررسی", "operations", "attention",
          CampaignAutoSubmission.objects.filter(state="manual", campaign__status__in=["pending_review","ready_for_submission"]),
          "campaigns", "?status=attention", "علت توقف در پرونده کمپین ثبت شده است.")
    queue("auto_submission_uncertain", "ارسال خودکار نیازمند تطبیق", "operations", "critical",
          CampaignAutoSubmission.objects.filter(state="uncertain", campaign__status="reconciliation"),
          "campaigns", "?status=reconciliation", "ارسال مجدد ممنوع تا تطبیق.")
    queue("auto_submission_stale", "پردازش سیستمی معطل", "operations", "attention",
          CampaignAutoSubmission.objects.filter(state__in=["queued","running"], updated_at__lt=now-timedelta(minutes=30)),
          "campaigns", "?status=all", "وضعیت Worker و صف پردازش را بررسی کنید.")
    queue("auto_account_review", "درخواست حساب نیازمند بررسی", "operations", "attention",
          RelatedAccountRequest.objects.filter(status="pending",auto_state="manual"),
          "related_accounts", "?status=attention", "علت بررسی در پرونده درخواست ثبت شده است.")
    queue("auto_account_stale", "پردازش خودکار حساب معطل", "operations", "attention",
          RelatedAccountRequest.objects.filter(auto_state__in=["queued","running","recovery"], updated_at__lt=now-timedelta(minutes=30)),
          "related_accounts", "?status=all", "وضعیت پردازش و اتصال بررسی شود؛ ایجاد مجدد ممنوع است.")
    from apps.finance.payment_recovery import needs_review
    queue("payment_recovery", "پرداخت زیبال نیازمند تطبیق", "finance", "critical",
          needs_review(), "financial_center", "?tab=payment_recovery#financial-records",
          "رسید درگاه و مبلغ را بررسی کنید؛ پرداخت تازه یا شارژ دستی تکراری انجام ندهید.")
    from apps.campaigns.models import DirectCampaignSubmission
    queue("direct_submission_review","ارسال مستقیم نیازمند بررسی","operations","attention",
          DirectCampaignSubmission.objects.filter(state="review"),"campaigns","?status=attention","اعتبارسنجی یا اتصال حساب نیازمند بررسی است.")
    queue("direct_submission_uncertain","ارسال مستقیم نامطمئن","operations","critical",
          DirectCampaignSubmission.objects.filter(state="uncertain"),"campaigns","?status=reconciliation","ارسال دوباره انجام نشود.")
    from apps.finance.financial_recovery import allocation_review
    queue("allocation_review","سفارش نیازمند تطبیق تخصیص","finance","attention",allocation_review(),
          "financial_center","?tab=allocation_review#financial-records","سند تخصیص و رزرو سفارش بررسی شود.")
    from apps.campaigns.rejection_recovery import review_candidates, ready_review
    queue("rejection_reason_review","تبلیغ رد شده نیازمند بررسی علت","operations","attention",
          review_candidates(),"campaigns","?status=rejected","علت دقیق یا شرایط اصلاح مستقیم نیازمند بررسی است.")
    queue("rejection_ready_review","متن اصلاح شده؛ آماده بررسی تلگرام","operations","attention",
          ready_review(),"remote_operations","?status=completed","وضعیت آماده بررسی را کنترل کنید؛ ارسال دوم خودکار انجام نشده است.")
    cutoff = now-timedelta(hours=24)
    queue("campaign", "کمپین معطل بررسی", "operations", "attention",
          Campaign.objects.filter(status=Campaign.Status.PENDING_REVIEW, updated_at__lte=cutoff),
          "campaigns", "?status=pending_review", "حداقل ۲۴ ساعت از آخرین تغییر گذشته؛ صف کامل بررسی باز می‌شود.")
    for status in (RefundRequest.Status.OPEN, RefundRequest.Status.REVIEW):
        queue("refund_"+status, "بازپرداخت معطل ("+status.label+")", "finance", "attention",
              RefundRequest.objects.filter(status=status, updated_at__lte=now-timedelta(hours=48)),
              "refunds", "?status="+status, "حداقل ۴۸ ساعت بدون تغییر؛ صف همان وضعیت باز می‌شود.")
    latest = SupportMessage.objects.filter(ticket_id=OuterRef("pk")).order_by("-created_at", "-pk")
    overdue = SupportTicket.objects.filter(status__in=[SupportTicket.Status.OPEN, SupportTicket.Status.IN_PROGRESS]).annotate(
        last_staff=Subquery(latest.values("is_staff")[:1]), last_message_at=Subquery(latest.values("created_at")[:1])
    ).filter(last_staff=False, last_message_at__lte=cutoff)
    add("support", "تیکت منتظر پاسخ بیش از ۲۴ ساعت", "support", "attention", 0 if "support" in exclude else overdue.count(),
        "support_inbox", "?queue=overdue", "به گفتگوهای منتظر پاسخ رسیدگی کنید.")
    queue("sms", "پیامک با نتیجه نامشخص", "services", "attention",
          SmsOutbox.objects.filter(status=SmsOutbox.Status.UNKNOWN), "sms", "?status=unknown",
          "نتیجه ارسال نامشخص است؛ ارسال مجدد خودکار انجام نمی‌شود.")
    last = APIRequestLog.objects.filter(operation="get_account").order_by("-created_at", "-pk").first()
    if last is None or last.created_at <= cutoff:
        add("api_unknown", "بررسی تازه حساب تلگرام ثبت نشده", "services", "attention", 1,
            "api_status", note="آخرین استعلام ثبت نشده یا بیش از ۲۴ ساعت گذشته است؛ این نشانه قطع اتصال نیست.",
            since=last.created_at if last else None)
    elif not last.success:
        add("api_failed", "آخرین استعلام ثبت‌شده حساب ناموفق", "services", "attention", 1,
            "api_status", note="آخرین درخواست get_account ناموفق بوده؛ برای بررسی اتصال فعلی به سلامت API بروید.", since=last.created_at)
    if not resolve_manual_snapshot():
        rate = get_cached_snapshot(allow_stale=False)
        if not rate or not rate.is_fresh:
            add("rate", "نرخ معتبر قیمت‌گذاری در داده محلی موجود نیست", "services", "attention", 1,
                "exchange_rates", note="نرخ دستی فعال یا نرخ تازه ذخیره‌شده یافت نشد؛ وضعیت منبع نرخ را بررسی کنید.")
    from .system_health import read
    if health is None:
        health = read(now=now)
    if not health["fresh"]:
        add("system_health_unknown", "گزارش تازه سلامت سیستم موجود نیست", "services", "attention", 1,
            "system_health", note="اجرای دوره‌ای، کش و صف پردازش را بررسی کنید؛ این وضعیت به‌تنهایی نشانه قطعی خرابی نیست.")
    else:
        snapshot = health["snapshot"]
        for key, title, count, route, query, note in (
            ("remote_stuck", "عملیات تبلیغ معطل", snapshot["ops"]["queued_old"]+snapshot["ops"]["executing_old"],
             "system_health", "", "حداقل ۳۰ دقیقه بدون تغییر؛ پیش از اقدام مجدد وضعیت را بررسی کنید."),
            ("funding_stuck", "انتقال اعتبار معطل", snapshot["funding"]["executing_old"],
             "funding_transfers", "?status=executing", "حداقل ۳۰ دقیقه در حال اجرا؛ ارسال مجدد انجام ندهید."),
            ("sync_old", "جزئیات تبلیغات فعال قدیمی", snapshot["sync"]["detail_stale"],
             "system_health", "", "جزئیات تبلیغات فعال بیش از ۱۵ دقیقه قدیمی یا فاقد زمان تأیید است."),
            ("ai_provider", "خطای اخیر سرویس هوش مصنوعی", snapshot["ai"]["provider_failed"],
             "system_health", "", "خطاهای سرویس در یک ساعت گزارش؛ بدون درخواست آزمایشی پولی."),
        ):
            add(key, title, "services", "attention", count, route, query, note, snapshot["collected_at"])
    from .maintenance import read as read_maintenance
    if maintenance is None:
        maintenance = read_maintenance(now=now)
    if maintenance.get("fresh"):
        critical = sum(item["severity"] == "critical" for item in maintenance.get("incidents", []))
        attention = len(maintenance.get("incidents", [])) - critical
        add("maintenance_critical", "اختلال زیرساخت یا نگهداری نیازمند اقدام", "services", "critical",
            critical, "system_health", note="جزئیات گزارش نگهداری را بررسی کنید؛ هیچ عملیات مالی تکرار نشده است.",
            since=maintenance.get("collected_at"))
        add("maintenance_attention", "هشدارهای نگهداری خودکار", "services", "attention",
            attention, "system_health", note="وظایف، صف، سشن و وضعیت سرویس‌ها نیازمند بررسی هستند.",
            since=maintenance.get("collected_at"))
    return sorted(rows, key=lambda row: (row["severity"] != "critical", row["group"], row["key"]))


@never_cache
@login_required
@staff_ops_required
@require_GET
def alerts(request):
    now = timezone.now()
    rows = collect_alerts(now)
    group = request.GET.get("group", "")
    groups = [("", "همه"), ("finance", "مالی"), ("operations", "عملیات"), ("support", "پشتیبانی"), ("services", "سرویس‌ها")]
    if group not in dict(groups):
        group = ""
    return render(request, "operations/alerts.html", dict(
        alerts=[row for row in rows if not group or row["group"] == group],
        groups=groups, group=group, checked_at=now,
        critical=sum(row["severity"] == "critical" for row in rows), total=len(rows)))
