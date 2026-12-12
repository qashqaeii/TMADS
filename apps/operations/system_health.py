"""Bounded, read-only operational snapshot. No provider calls or financial writes."""
import logging
import os
import re
import stat
from collections import Counter
from datetime import timedelta, datetime
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q
from django.utils import timezone

from apps.ai.models import AiRun
from apps.campaigns.models import Campaign, CampaignAutoSubmission, RemoteAdOperation, TelegramAdvertisement
from apps.finance.models import AccountFundingTransfer
from apps.telegram_ads.models import APIRequestLog, TelegramAdsConnection, RelatedAccountRequest
from .reconciliation_queries import reconciliation_flags
from .treasury_cache import read_treasury

logger = logging.getLogger("gramads.diagnostics")
KEY = "ops:system-health:v1"
HEARTBEAT = "ops:system-health:heartbeat:v1"
MAX_AGE = timedelta(minutes=10)
TTL = 3600
LOG_BYTES = 256 * 1024
ROUTE = re.compile(r"^[a-zA-Z0-9_:-]{1,100}$")
LINE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (?:WARNING|ERROR|CRITICAL) gramads\.diagnostics event=(slow_request|http_error) ")
PROVIDER_ERRORS = ("provider_unavailable", "provider_auth", "rate_limited")


def request_log_summary(path=None, *, now=None):
    """Read a capped tail from the private diagnostic log; return only aggregates."""
    now = now or timezone.now()
    path = Path(path or settings.LOG_DIR / "django.log")
    rows = {}
    samples = {}
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return {"available": False, "routes": [], "truncated": False}
            start = max(0, info.st_size - LOG_BYTES)
            stream.seek(start)
            raw = stream.read(LOG_BYTES)
        if start:
            raw = raw.partition(b"\n")[2]
        for line in raw.decode("utf-8", errors="replace").splitlines():
            match = LINE.match(line)
            sample = re.match(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) INFO gramads\.performance event=http_sample ", line)
            if not match and not sample:
                continue
            stamp_match = match or sample
            # logging.Formatter uses the process local timezone, matching fromtimestamp.
            stamp = datetime.strptime(stamp_match[1], "%Y-%m-%d %H:%M:%S").timestamp()
            if not now.timestamp()-3600 <= stamp <= now.timestamp()+5:
                continue
            route = re.search(r"(?:^| )route=([^ ]+)", line)
            duration = re.search(r"(?:^| )duration_ms=(\d{1,9})(?: |$)", line)
            if not route or not ROUTE.fullmatch(route[1]) or not duration:
                continue
            name = route[1]
            if sample:
                if name in samples or len(samples) < 100:
                    samples.setdefault(name, []).append(int(duration[1]))
                continue
            if name not in rows and len(rows) >= 100:
                continue
            row = rows.setdefault(name, {"route": name, "slow": 0, "errors": 0, "max_ms": 0})
            ms = int(duration[1])
            row["slow"] += int(ms >= 2000)
            row["errors"] += int(match[2] == "http_error")
            row["max_ms"] = max(row["max_ms"], ms)
        latency = []
        for route, values in samples.items():
            values.sort()
            n = len(values)
            latency.append({"route": route, "samples": n, "p50_ms": values[(n-1)//2],
                            "p95_ms": values[(95*n+99)//100-1] if n >= 20 else None,
                            "max_ms": values[-1]})
        return {"available": True, "routes": sorted(rows.values(), key=lambda r: (-r["errors"], -r["max_ms"]))[:10],
                "sampled_routes": sorted(latency, key=lambda r: (-r["max_ms"], r["route"]))[:20],
                "truncated": bool(start)}
    except (OSError, ValueError, OverflowError):
        return {"available": False, "routes": [], "truncated": False}


def collect(*, now=None):
    now = now or timezone.now()
    hour = now-timedelta(hours=1)
    stuck = now-timedelta(minutes=30)
    ops = RemoteAdOperation.objects.aggregate(
        queued=Count("pk", filter=Q(status="pending", result_payload__dispatch__in=["self_service_v1","financial_v1","native_budget_v1","rejection_recovery_v1"])),
        queued_old=Count("pk", filter=Q(status="pending", updated_at__lte=stuck, result_payload__dispatch__in=["self_service_v1","financial_v1","native_budget_v1","rejection_recovery_v1"])),
        executing_old=Count("pk", filter=Q(status="executing", updated_at__lte=stuck)),
        uncertain=Count("pk", filter=Q(status="uncertain")),
    )
    auto_submission = CampaignAutoSubmission.objects.aggregate(
        queued=Count("pk", filter=Q(state="queued")),
        running=Count("pk", filter=Q(state="running")),
        stale=Count("pk", filter=Q(state__in=["queued","running"], updated_at__lt=stuck)),
        manual=Count("pk", filter=Q(state="manual", campaign__status__in=["pending_review","ready_for_submission"])),
        uncertain=Count("pk", filter=Q(state="uncertain", campaign__status="reconciliation")),
    )
    auto_accounts = RelatedAccountRequest.objects.aggregate(
        queued=Count("pk",filter=Q(auto_state="queued")),
        running=Count("pk",filter=Q(auto_state="running")),
        recovery=Count("pk",filter=Q(auto_state="recovery")),
        manual=Count("pk",filter=Q(auto_state="manual",status="pending")),
        uncertain=Count("pk",filter=Q(auto_state="uncertain",status="uncertain")),
        stale=Count("pk",filter=Q(auto_state__in=["queued","running","recovery"],updated_at__lt=stuck)),
    )
    from apps.campaigns.direct_submission import enabled as direct_enabled
    from apps.campaigns.models import DirectCampaignSubmission
    direct=DirectCampaignSubmission.objects.aggregate(
        queued=Count("pk",filter=Q(state="queued")),
        running=Count("pk",filter=Q(state="running")),
        review=Count("pk",filter=Q(state="review")),
        uncertain=Count("pk",filter=Q(state="uncertain")),
        stale=Count("pk",filter=Q(state__in=["queued","running"],updated_at__lt=stuck)),
        sent=Count("pk",filter=Q(state="sent")),
    )
    direct["enabled"]=direct_enabled()
    funding = AccountFundingTransfer.objects.aggregate(
        uncertain=Count("pk", filter=Q(status="uncertain")),
        executing_old=Count("pk", filter=Q(status="executing", updated_at__lte=stuck)),
    )
    linked = TelegramAdvertisement.objects.exclude(remote_ad_id="").filter(
        campaign__status=Campaign.Status.ACTIVE, campaign__customer_hidden_at__isnull=True)
    sync = linked.aggregate(
        total=Count("pk"),
        detail_stale=Count("pk", filter=Q(detail_synced_at__isnull=True) | Q(detail_synced_at__lt=now-timedelta(minutes=15)) | Q(detail_synced_at__gt=now)),
        stats_stale=Count("pk", filter=Q(stats_synced_at__isnull=True) | Q(stats_synced_at__lt=now-timedelta(hours=2)) | Q(stats_synced_at__gt=now)),
    )
    api = APIRequestLog.objects.filter(created_at__gte=hour).aggregate(
        ok=Count("pk", filter=Q(success=True)), failed=Count("pk", filter=Q(success=False)))
    ai = AiRun.objects.filter(created_at__gte=hour).aggregate(
        ok=Count("pk", filter=Q(state="ok")),
        provider_failed=Count("pk", filter=Q(state="failed", error__in=PROVIDER_ERRORS)),
        other_failed=Count("pk", filter=Q(state="failed") & ~Q(error__in=PROVIDER_ERRORS)),
        pending_old=Count("pk", filter=Q(state="pending", created_at__lt=now-timedelta(minutes=2))),
    )
    # Pending older than an hour also matter.
    ai["pending_old"] = AiRun.objects.filter(state="pending", created_at__lt=now-timedelta(minutes=2)).count()
    from apps.ai.provider import available
    wallet, payment = reconciliation_flags()
    treasury = read_treasury()
    from apps.finance.payment_recovery import summary as payment_recovery_summary
    recovery = payment_recovery_summary(now)
    from apps.finance.financial_recovery import summary as financial_summary
    from apps.campaigns.rejection_recovery import summary as rejection_summary
    from apps.support.intelligent import summary as support_summary
    from apps.finance.treasury_protection import summary as treasury_protection_summary
    from .maintenance import read as maintenance_read
    return {"maintenance": maintenance_read(now=now), "treasury_protection": treasury_protection_summary(), "support":support_summary(),"rejection_recovery":rejection_summary(),"financial_recovery":financial_summary(),"direct_submission":direct,"payment_recovery":recovery,"collected_at": now, "ops": ops, "funding": funding, "sync": sync, "auto_submission": auto_submission, "auto_accounts":auto_accounts,
            "api": api, "ai": ai, "ai_configured": available(),
            "connection_errors": TelegramAdsConnection.objects.filter(status="error").count(),
            "wallet_flags": wallet.count(), "payment_flags": payment.count(),
            "treasury_at": treasury.get("fetched_at") if treasury.get("ok") else None,
            "treasury_stale": not treasury.get("ok") or bool(treasury.get("stale")),
            "http": request_log_summary(now=now)}


def refresh():
    """A completed heartbeat proves scheduled delivery and cache access, not all services."""
    now = timezone.now()
    try:
        cache.set(HEARTBEAT, now, timeout=TTL)
        snapshot = collect(now=now)
        cache.set(KEY, snapshot, timeout=TTL)
        if any((snapshot["ops"]["uncertain"], snapshot["ops"]["executing_old"],
                snapshot["ops"]["queued_old"], snapshot["funding"]["uncertain"],
                snapshot["funding"]["executing_old"], snapshot["wallet_flags"], snapshot["payment_flags"])):
            # Existing private diagnostics capture the event; no customer alerts or automatic repairs.
            logger.warning("health issues detected", extra={"event": "system_health_attention"})
        return True
    except Exception:
        logger.exception("health snapshot failed", extra={"event": "system_health_snapshot_failed"})
        return False


def read(*, now=None):
    now = now or timezone.now()
    def fresh(stamp):
        return bool(stamp and timedelta(0) <= now-stamp <= MAX_AGE)
    try:
        snapshot = cache.get(KEY)
        heartbeat = cache.get(HEARTBEAT)
        return {"snapshot": snapshot if isinstance(snapshot, dict) else None,
                "fresh": isinstance(snapshot, dict) and fresh(snapshot.get("collected_at")),
                "heartbeat": heartbeat, "heartbeat_fresh": fresh(heartbeat), "cache_ok": True}
    except Exception:
        return {"snapshot": None, "fresh": False, "heartbeat": None, "heartbeat_fresh": False, "cache_ok": False}


def checks(state):
    """Build human-readable statuses; unknown/stale never looks healthy."""
    s = state["snapshot"]
    result = []
    def add(label, status, detail, route=None):
        result.append({"label": label, "status": status, "detail": detail, "route": route})
    add("Redis (کش)", "ok" if state["cache_ok"] else "unknown",
        "خواندن کش موفق بود." if state["cache_ok"] else "خواندن کش ممکن نبود.")
    add("صف Celery و زمان‌بندی", "ok" if state["heartbeat_fresh"] else "unknown",
        "اجرای اخیر وظیفه دوره‌ای ثبت شد." if state["heartbeat_fresh"] else "اجرای تازه ثبت نشده؛ وضعیت Beat، Worker و Broker را بررسی کنید.")
    if not state["fresh"]:
        add("گزارش پایگاه داده", "unknown", "گزارش تازه موجود نیست؛ نتیجه آخرین بررسی را سلامت فعلی تلقی نکنید.")
        return result
    add("پایگاه داده", "ok", "پرس‌وجوهای گزارش محلی موفق بودند.")
    add("حساب مرکزی تلگرام", "unknown" if s["treasury_stale"] else "ok",
        "موجودی تازه ثبت نشده." if s["treasury_stale"] else "آخرین گزارش حساب مرکزی تازه است.", "api_status")
    maintenance = s.get("maintenance")
    if maintenance:
        fresh_maintenance = maintenance.get("fresh") and maintenance.get("status") != "unknown"
        detail = "گزارش نگهداری تازه در دسترس نیست."
        if maintenance.get("fresh"):
            detail = "رخدادهای باز: %s | بازیابی محدود: %s" % (
                len(maintenance.get("incidents", [])), "فعال" if maintenance.get("enabled") else "فقط پایش")
        add("نگهداری خودکار", "warn" if fresh_maintenance and maintenance.get("incidents") else
            "ok" if fresh_maintenance else "unknown", detail, "alerts")
    protection = s.get("treasury_protection")
    if protection:
        reason_labels = {
            "balance_unavailable": "موجودی معتبر و تازه در دسترس نیست.",
            "account_mismatch": "ارز یا هویت حساب مرکزی نیازمند بررسی است.",
            "invalid_commitments": "تعهدات مالی نامعتبر نیازمند بررسی هستند.",
            "unresolved_debit": "انتقال یا تخصیص نامطمئن نیازمند تطبیق است.",
            "coverage_shortfall": "پوشش موجودی برای تعهدات و ذخیره کافی نیست.",
            "low_headroom": "ظرفیت آزاد خزانه محدود است.",
            "covered": "موجودی فعلی تعهدات ثبت‌شده و ذخیره احتیاطی را پوشش می‌دهد.",
            "exposure_unavailable": "محاسبه تعهدات در دسترس نیست.",
        }
        treasury_state = protection.get("status")
        detail = reason_labels.get(protection.get("reason"), "وضعیت خزانه نامشخص است.")
        if protection.get("free_ton") is not None:
            detail += " ظرفیت آزاد: %s TON." % protection["free_ton"]
        detail += " کنترل اجرایی: " + ("فعال" if protection.get("enabled") else "فقط پایش")
        if not protection.get("market_rate_fresh"):
            detail += " نرخ تازه بازار در دسترس نیست."
        add("حفاظت خزانه", "warn" if treasury_state in ("blocked", "caution") or
            (treasury_state == "healthy" and not protection.get("market_rate_fresh")) else
            "ok" if treasury_state == "healthy" else "unknown", detail, "api_status")
    add("ارتباطات تلگرام در یک ساعت", "warn" if s["api"]["failed"] or s["connection_errors"] else "ok" if s["api"]["ok"] else "unknown",
        "موفق: %s | ناموفق: %s | اتصال نیازمند بررسی: %s" % (s["api"]["ok"], s["api"]["failed"], s["connection_errors"]), "api_status")
    add("هوش مصنوعی", "warn" if s["ai"]["provider_failed"] else "ok" if s["ai_configured"] and s["ai"]["ok"] else "unknown",
        "موفق: %s | خطای سرویس: %s | سایر خطاها: %s | درخواست معطل: %s" % (s["ai"]["ok"], s["ai"]["provider_failed"], s["ai"]["other_failed"], s["ai"]["pending_old"]))
    add("صف عملیات تبلیغات", "warn" if s["ops"]["uncertain"] or s["ops"]["executing_old"] or s["ops"]["queued_old"] else "ok",
        "در صف: %s | معطل در صف: %s | اجرای معطل: %s | نامطمئن: %s" % (s["ops"]["queued"], s["ops"]["queued_old"], s["ops"]["executing_old"], s["ops"]["uncertain"]), "remote_operations")
    if "auto_submission" in s:
        auto = s["auto_submission"]
        add("ارسال خودکار کمپین", "warn" if auto["stale"] or auto["manual"] or auto["uncertain"] else "ok",
            "در صف: %s | در حال پردازش: %s | معطل: %s | بررسی انسانی: %s | نامطمئن: %s" %
            (auto["queued"], auto["running"], auto["stale"], auto["manual"], auto["uncertain"]), "campaigns")
    if "auto_accounts" in s:
        accounts=s["auto_accounts"]
        add("ایجاد خودکار حساب", "warn" if accounts["manual"] or accounts["uncertain"] or accounts["stale"] else "ok",
            "در صف: %s | پردازش: %s | اتصال: %s | بررسی انسانی: %s | نامطمئن: %s | معطل: %s" %
            (accounts["queued"],accounts["running"],accounts["recovery"],accounts["manual"],accounts["uncertain"],accounts["stale"]), "related_accounts")
    if "direct_submission" in s:
        direct=s["direct_submission"]
        add("ارسال حساب اختصاصی","warn" if direct["review"] or direct["uncertain"] or direct["stale"] else "ok" if direct["enabled"] else "unknown",
            "در صف: %s | پردازش: %s | بررسی: %s | نامطمئن: %s | ارسال‌شده: %s" %
            (direct["queued"],direct["running"],direct["review"],direct["uncertain"],direct["sent"]),"campaigns")
    if "rejection_recovery" in s:
        rejection=s["rejection_recovery"]
        add("اصلاح تبلیغات رد شده","warn" if rejection["counts"].get("uncertain") or rejection["ready_for_review"] or rejection["reason_review"] else "ok" if rejection["enabled"] else "unknown",
            "رد شده: %s | در صف: %s | نامطمئن: %s | نیازمند ارسال جداگانه: %s" %
            (rejection["declined_ads"],rejection["counts"].get("pending",0),rejection["counts"].get("uncertain",0),rejection["ready_for_review"]),"remote_operations")
    if "support" in s:
        support=s["support"]
        add("پشتیبانی مشتریان","warn" if support["overdue"] or support["high"] else "ok",
            "منتظر پاسخ: %s | بیش از ۲۴ ساعت: %s | اولویت بالا: %s" %
            (support["waiting"],support["overdue"],support["high"]),"support_inbox")
    add("انتقال اعتبار", "warn" if any(s["funding"].values()) else "ok",
        "نامطمئن: %s | معطل: %s" % (s["funding"]["uncertain"], s["funding"]["executing_old"]), "funding_transfers")
    if "payment_recovery" in s:
        recovery=s["payment_recovery"]
        add("بازیابی پرداخت زیبال", "warn" if recovery["review"] or recovery["stale_claims"] else "ok" if recovery["enabled"] else "unknown",
            "%s | آماده استعلام: %s | بررسی مدیر: %s | بازیابی‌شده: %s" %
            ("فعال" if recovery["enabled"] else "غیرفعال",recovery["due"],recovery["review"],recovery["recovered"]), "financial_center")
    if "financial_recovery" in s:
        finance=s["financial_recovery"]
        add("تطبیق خودکار انتقال و سفارش","warn" if finance["transfer_review"] or finance["allocation_review"] else "ok" if finance["enabled"] else "unknown",
            "انتقال آماده: %s | انتقال نیازمند بررسی: %s | سفارش نیازمند بررسی: %s | رزرو آزادشده: %s" %
            (finance["transfer_due"],finance["transfer_review"],finance["allocation_review"],finance["reserves_released"]),"financial_center")
    add("تطبیق مالی", "warn" if s["wallet_flags"] or s["payment_flags"] else "ok",
        "کیف پول نیازمند بررسی: %s | پرداخت بدون سند منطبق: %s" % (s["wallet_flags"], s["payment_flags"]), "financial_center")
    add("همگام‌سازی تبلیغات فعال", "warn" if s["sync"]["detail_stale"] or s["sync"]["stats_stale"] else "ok" if s["sync"]["total"] else "unknown",
        "تبلیغ متصل: %s | جزئیات قدیمی: %s | آمار قدیمی: %s" % (s["sync"]["total"], s["sync"]["detail_stale"], s["sync"]["stats_stale"]), "campaigns")
    return result
