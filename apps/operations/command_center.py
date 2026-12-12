"""Read-only exception-oriented operator overview.

Counts are per queue/alert category, not unique affected objects. No provider
calls, credentials, payloads, automatic approval or financial side effects.
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db.models import Count, Min, Q, Sum
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomerProfile
from apps.campaigns.models import Campaign, RemoteAdOperation
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, RefundRequest, Wallet
from apps.telegram_ads.models import RelatedAccountRequest
from .alert_views import collect_alerts
from .exception_queries import account_attention, campaign_attention, remote_attention

GROUPS = (("", "همه"), ("finance", "مالی"), ("operations", "تبلیغات و حساب‌ها"),
          ("support", "پشتیبانی"), ("services", "زیرساخت"))
GROUP_NAMES = dict(GROUPS)

# Specific underlying queues take precedence over overlapping broad health summaries.
# Separate categories can still refer to the same case; never sum as unique cases.
COVERED = {"auto_submission_review", "campaign", "auto_account_review", "account",
           "remote", "refund_open", "refund_review", "support"}
PRIORITY = {"critical": 0, "attention": 1, "review": 2}


def _url(route, query=""):
    return reverse("operations:" + route) + query


def _row(key, title, group, severity, count, route, query="", note="", since=None):
    return dict(key=key, title=title, group=group, severity=severity, count=count,
                url=_url(route, query), note=note, since=since)


def _queue(key, title, group, severity, qs, route, query, note):
    data = qs.aggregate(count=Count("pk"), since=Min("updated_at"))
    return _row(key, title, group, severity, data["count"], route, query, note, data["since"])


def _sort(rows):
    # Severity first, then age (oldest first), then stable identifier.
    return sorted((r for r in rows if r["count"]), key=lambda r: (
        PRIORITY[r["severity"]], r["since"] is None,
        r["since"].timestamp() if r["since"] else 0, r["key"]))


def exceptions(now, treasury, maintenance, support, *, health=None):
    alerts = collect_alerts(now, exclude=COVERED, health=health, maintenance=maintenance)
    rows = [r for r in alerts if r["key"] not in COVERED]
    campaigns = campaign_attention(Campaign.objects.all())
    accounts = account_attention(RelatedAccountRequest.objects.all())
    remote = remote_attention(RemoteAdOperation.objects.all())
    rows.extend([
        _queue("campaign_reconciliation", "کمپین نیازمند تطبیق", "operations", "critical",
               campaigns.filter(status=Campaign.Status.RECONCILIATION), "campaigns", "?status=reconciliation",
               "ابتدا نتیجه ارسال را تطبیق دهید؛ ارسال مجدد ممنوع است."),
        _queue("campaign_review", "کمپین نیازمند بررسی انسانی", "operations", "review",
               campaigns.exclude(status=Campaign.Status.RECONCILIATION), "campaigns", "?status=attention",
               "پرونده کمپین و پیش‌شرط‌های ارسال را بررسی کنید."),
        _queue("account_uncertain", "ایجاد حساب نامطمئن", "operations", "critical",
               accounts.filter(status="uncertain"), "related_accounts", "?status=uncertain",
               "حساب ایجادشده را تطبیق دهید؛ درخواست تازه ایجاد نکنید."),
        _queue("account_review", "حساب تبلیغاتی نیازمند بررسی", "operations", "review",
               accounts.exclude(status="uncertain"), "related_accounts", "?status=attention",
               "درخواست یا اتصال حساب را بررسی کنید."),
        _queue("remote_uncertain", "عملیات تبلیغ نامطمئن", "operations", "critical",
               remote.filter(status="uncertain"), "remote_operations", "?status=uncertain",
               "نتیجه عملیات را با تلگرام تطبیق دهید."),
        _queue("remote_review", "تغییر تبلیغ نیازمند تصمیم", "operations", "review",
               remote.filter(status="pending"), "remote_operations", "?status=attention",
               "درخواست تغییر را بررسی کنید؛ عملیات خودکار در این شمارش نیست."),
    ])
    for status in (RefundRequest.Status.OPEN, RefundRequest.Status.REVIEW):
        rows.append(_queue("refund_" + status, "بازپرداخت: " + status.label, "finance", "review",
                           RefundRequest.objects.filter(status=status), "refunds", "?status=" + status,
                           "درخواست را با سند و مانده کیف پول تطبیق دهید."))
    for row in rows:
        if row["since"] and ((row["key"] == "campaign_review" and row["since"] <= now-timedelta(hours=24)) or (row["key"].startswith("refund_") and row["since"] <= now-timedelta(hours=48))):
            row["severity"] = "attention"
    # The high and overdue support lanes overlap, so show high and waiting
    # as distinct categories (not summed into a customer total).
    rows.extend([
        _row("support_high", "تیکت با اولویت بالا", "support", "attention", support["high"],
             "support_inbox", "?queue=high", "تیکت‌های اولویت بالا را بررسی کنید."),
        _row("support_overdue", "پاسخ پشتیبانی با تأخیر", "support", "attention", support["overdue"],
             "support_inbox", "?queue=overdue", "بیش از ۲۴ ساعت در انتظار پاسخ مشتری."),
        _row("support_waiting", "گفتگوهای منتظر پاسخ", "support", "review", support["waiting"],
             "support_inbox", "?queue=waiting", "صندوق گفتگوها را بررسی کنید."),
    ])
    state = treasury.get("status")
    if state != "healthy":
        rows.append(_row("treasury", "پوشش خزانه نیازمند بررسی", "finance",
                         "critical" if state == "blocked" else "attention", 1,
                         "api_status", note=treasury["reason_label"]))
    if not treasury.get("market_rate_fresh"):
        rows.append(_row("treasury_market", "نرخ بازار مورد نیاز خزانه تأیید نشده", "finance",
                         "attention", 1, "exchange_rates", note="پیش از تخصیص جدید نرخ معتبر را بررسی کنید."))
    if not maintenance.get("fresh"):
        rows.append(_row("maintenance_unknown", "گزارش تازه نگهداری در دسترس نیست", "services",
                         "attention", 1, "system_health", note="نبود گزارش به معنی خرابی قطعی نیست."))
    elif maintenance.get("status") == "unknown":
        rows.append(_row("maintenance_unobserved", "برخی اجراهای دوره‌ای هنوز مشاهده نشده‌اند", "services",
                         "review", 1, "system_health", note="برای تأیید اجرا، زمان آخرین وظایف را بررسی کنید."))
    return _sort(rows)


TREASURY_REASONS = {
    "balance_unavailable": "موجودی تازه و معتبر در دسترس نیست.",
    "account_mismatch": "ارز یا هویت حساب مرکزی نیازمند بررسی است.",
    "invalid_commitments": "تعهدات نامعتبر نیازمند بررسی است.",
    "unresolved_debit": "نتیجه انتقال یا تخصیص نامطمئن است؛ تکرار ممنوع.",
    "coverage_shortfall": "موجودی برای پوشش تعهدات و ذخیره کافی نیست.",
    "low_headroom": "ظرفیت آزاد خزانه محدود است.",
    "covered": "تعهدات فعلی و ذخیره احتیاطی پوشش داده می‌شوند.",
    "exposure_unavailable": "محاسبه تعهدات در دسترس نیست.",
}


def treasury_context(raw):
    result = dict(raw)
    result["reason_label"] = TREASURY_REASONS.get(raw.get("reason"), "وضعیت خزانه تأیید نشده است.")
    result["bars"] = []
    try:
        balance = Decimal(str(raw["balance_ton"]))
        if not balance.is_finite() or balance <= 0:
            return result
        values = [("ذخیره احتیاطی", "reserve", Decimal(str(raw["reserve_ton"]))),
                  ("تعهدات ثبت‌شده", "committed", Decimal(str(raw["paid_order_ton"])) + Decimal(str(raw["active_budget_ton"]))),
                  ("انتقال نامطمئن", "uncertain", Decimal(str(raw["unresolved_transfer_ton"]))),
                  ("ظرفیت آزاد", "free", Decimal(str(raw["free_ton"])))]
        if not all(v.is_finite() for _, _, v in values):
            return result
        # Cap the displayed components at the available width; numeric deficits
        # are shown separately rather than inventing a negative chart.
        remaining = 100
        for label, key, value in values:
            width = min(remaining, max(0, int(value * 100 / balance)))
            result["bars"].append(dict(label=label, key=key, value=str(value), width=width))
            remaining -= width
    except (KeyError, ValueError, InvalidOperation, OverflowError):
        pass
    return result


def engines():
    from apps.operations.autonomous_submission import enabled as campaign_enabled
    from apps.telegram_ads.services.auto_provisioning import enabled as account_enabled
    from apps.finance.order_cancellation import enabled as cancel_enabled
    from apps.finance.payment_recovery import enabled as payment_enabled
    from apps.campaigns.direct_submission import enabled as direct_enabled
    from apps.finance.financial_recovery import enabled as reconcile_enabled
    from apps.campaigns.rejection_recovery import enabled as rejection_enabled
    live = settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED
    specs = [
        ("01", "ارسال خودکار کمپین", "GRAMADS_AUTO_SUBMISSION_ENABLED", campaign_enabled(), "campaigns"),
        ("02", "ایجاد خودکار حساب", "GRAMADS_AUTO_ACCOUNT_ENABLED", account_enabled(), "related_accounts"),
        ("03", "لغو خودکار سفارش", "GRAMADS_AUTO_CANCEL_ENABLED", cancel_enabled(), "financial_center"),
        ("04", "بازیابی پرداخت", "GRAMADS_PAYMENT_RECOVERY_ENABLED", payment_enabled(), "financial_center"),
        ("05", "ارسال حساب اختصاصی", "GRAMADS_DIRECT_SELF_SERVICE_ENABLED", direct_enabled(), "campaigns"),
        ("06a", "افزایش بودجه مدیریت‌شده", "GRAMADS_AUTO_BUDGET_ENABLED",
         live and settings.GRAMADS_AUTO_BUDGET_MAX_IRR > 0, "remote_operations"),
        ("06b", "بودجه حساب اختصاصی", "GRAMADS_NATIVE_BUDGET_ENABLED",
         live and settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED, "remote_operations"),
        ("06c", "کاهش بودجه مدیریت‌شده", "GRAMADS_AUTO_MANAGED_DECREASE_ENABLED",
         live, "remote_operations"),
        ("07", "تطبیق مالی خودکار", "GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED", reconcile_enabled(), "financial_center"),
        ("08", "اصلاح تبلیغ ردشده", "GRAMADS_REJECTION_RECOVERY_ENABLED", rejection_enabled(), "remote_operations"),
        ("10", "حفاظت خزانه", "GRAMADS_TREASURY_PROTECTION_ENABLED", True, "api_status"),
        ("11", "بازیابی نگهداری", "GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED", True, "system_health"),
    ]
    rows = []
    for number, title, flag, effective, route in specs:
        configured = bool(getattr(settings, flag, False))
        rows.append(dict(number=number, title=title,
                         status="configured" if configured and effective else "blocked" if configured else "off",
                         url=_url(route)))
    rows.insert(10, dict(number="09", title="دسته‌بندی هوشمند پشتیبانی",
                         status="monitor", url=_url("support_inbox")))
    return rows


def context(group="", *, now=None):
    from .system_health import read as read_health
    from .maintenance import read as read_maintenance
    from apps.finance.treasury_protection import summary as treasury_summary
    from apps.support.intelligent import summary as support_summary

    now = now or timezone.now()
    group = group if group in GROUP_NAMES else ""
    health = read_health(now=now)
    maintenance = read_maintenance(now=now)
    treasury = treasury_context(treasury_summary())
    support = support_summary()
    rows = exceptions(now, treasury, maintenance, support, health=health)
    groups = [dict(key=key, label=label, count=sum(1 for row in rows if not key or row["group"] == key))
              for key, label in GROUPS]
    selected = [r for r in rows if not group or r["group"] == group]
    counts = {severity: sum(r["severity"] == severity for r in rows) for severity in PRIORITY}
    active = Campaign.objects.filter(status=Campaign.Status.ACTIVE).count()
    today = timezone.localdate(now)
    orders = AdvertisingOrder.objects.filter(customer__user__role="customer", customer__user__is_superuser=False)
    order_counts = orders.aggregate(total=Count("pk"), today=Count("pk", filter=Q(created_at__date=today)))
    balances = Wallet.objects.aggregate(available=Sum("available_irr"), reserved=Sum("reserved_irr"))
    motors = engines()
    return dict(today=today, checked_at=now, group=group, groups=groups, exceptions=selected,
                exception_total=len(rows), counts=counts, health=health, maintenance=maintenance,
                treasury=treasury, support=support, engines=motors,
                configured_count=sum(m["status"] == "configured" for m in motors),
                gated_count=sum(m["status"] != "monitor" for m in motors),
                customer_count=CustomerProfile.objects.filter(user__role="customer", user__is_superuser=False).count(),
                today_orders=order_counts['today'], order_count=order_counts['total'],
                active_campaigns=active, wallet_liabilities=balances,
                recent_events=AuditLog.objects.select_related("actor").only(
                    "action", "entity_type", "created_at", "actor__username").order_by("-created_at", "-pk")[:5])
