"""Explicit customer-initiated AI calls; no campaign changes or Telegram writes."""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.accounts.permissions import customer_required
from apps.ai.provider import AiError, available
from apps.ai.features import (
    analyze_campaign,
    creative_variants,
    optimize_campaign,
    plan_campaign,
)
from .ownership import get_customer_campaign
from .studio import ensure_studio_step

ERRORS = {
    "insufficient_balance": ("موجودی کیف پول برای این درخواست کافی نیست؛ کیف پولت رو شارژ کن.", 402),
    "pricing_unavailable": ("تعرفه هوش مصنوعی هنوز تنظیم نشده؛ مبلغی کسر نشد.", 503),
    "usage_unavailable": ("هزینه مصرف قابل محاسبه نبود؛ مبلغی کسر نشد.", 503),
    "billing_conflict": ("ثبت هزینه نیازمند بررسی است.", 409),
    "insufficient_data": ("برای تحلیل، باید کمپین اجرا شده باشد و آمار معتبر از تلگرام داشته باشیم.", 409),
    "unverified_analysis": ("آمار تازه یا قابل تأیید نیست؛ تحلیل پولی انجام نشد. پس از همگام‌سازی دوباره بررسی کنید.", 409),
    "disabled": ("دستیار هوشمند فعلاً در دسترس نیست.", 503),
    "missing_input": ("یک توضیح کوتاه از محصول یا متن فعلی بنویسید تا پیشنهاد ساخته شود.", 400),
    "quota": ("سهمیه روزانه دستیار تمام شده است؛ فردا دوباره امتحان کنید.", 429),
    "feature_quota": ("سهمیه امروز این قابلیت تمام شده است؛ کمی بعد یا فردا برگردید.", 429),
    "busy": ("یک درخواست دیگر در حال پردازش است؛ چند لحظه صبر کنید.", 429),
    "rate_limited": ("سرویس هوش مصنوعی موقتاً شلوغ است؛ کمی بعد دوباره تلاش کنید.", 429),
    "provider_auth": ("دسترسی سرویس هوش مصنوعی نیاز به بررسی تنظیمات دارد.", 503),
    "creative_quality_output": ("پیشنهادها به استاندارد ۱۳۰ تا ۱۶۰ نویسه و ۲ تا ۳ ایموجی مرتبط نرسیدند. توضیح محصول را کامل‌تر کنید و دوباره تلاش کنید؛ مبلغی کسر نشد.", 422),
    "no_safe_output": ("مدل پیشنهاد قابل استفاده‌ای برنگرداند. دوباره تلاش کنید یا توضیح محصول را دقیق‌تر کنید.", 422),
    "policy_review_output": ("پیشنهادهای تولیدشده از بررسی قوانین تبلیغ عبور نکردند. قوانین و محتوای مقصد را بررسی کنید.", 422),
    "invalid_input": ("ورودی معتبر نیست؛ متن را کوتاه و روشن‌تر کنید.", 400),
    "invalid_output": ("پاسخ قابل اتکا نبود؛ چیزی در پیش‌نویس شما تغییر نکرد.", 502),
    "provider_unavailable": ("دستیار موقتاً در دسترس نیست؛ می‌توانید بدون آن ادامه دهید.", 503),
}


def fail(exc):
    message, status = ERRORS.get(str(exc), ERRORS["provider_unavailable"])
    return JsonResponse({"ok": False, "message": message, "code": str(exc) if str(exc) in ERRORS else "provider_unavailable"}, status=status)


@never_cache
@login_required
@customer_required
@require_POST
def plan(request, campaign_id):
    campaign = get_customer_campaign(request.user.customer_profile, campaign_id)
    if not available():
        return fail(AiError("disabled"))
    from .views import _campaign_editable
    if not _campaign_editable(campaign) or ensure_studio_step(campaign) != 1:
        return JsonResponse(
            {"ok": False, "message": "برنامه‌ریزی هوشمند فقط در مرحله اول پیش‌نویس قابل استفاده است."},
            status=409,
        )
    try:
        result, cached = plan_campaign(
            campaign.customer,
            campaign,
            request.POST.get("brief", ""),
            audience=request.POST.get("audience", ""),
            goal=request.POST.get("goal", ""),
        )
    except AiError as exc:
        return fail(exc)
    return JsonResponse({"ok": True, "plan": result, "cached": cached, "billing": result.get("billing")})


@never_cache
@login_required
@customer_required
@require_POST
def creative(request, campaign_id):
    from .views import _campaign_editable
    campaign = get_customer_campaign(request.user.customer_profile, campaign_id)
    if not available():
        return fail(AiError("disabled"))
    if not _campaign_editable(campaign) or ensure_studio_step(campaign) != 3 or campaign.target_type not in {"channels", "users", "bots"}:
        return JsonResponse({"ok": False, "message": "پیشنهاد متن فقط در مرحله محتوای پیش‌نویس فعال است."}, status=409)
    try:
        result, cached = creative_variants(
            campaign.customer,
            campaign,
            request.POST.get("brief", ""),
            request.POST.get("current", ""),
            field=request.POST.get("field", "ad_text"),
            style=request.POST.get("style", "professional"),
        )
    except AiError as exc:
        return fail(exc)
    return JsonResponse({"ok": True, **result, "cached": cached})


@never_cache
@login_required
@customer_required
@require_POST
def analysis(request, campaign_id):
    campaign = get_customer_campaign(request.user.customer_profile, campaign_id)
    if campaign.customer_hidden_at:
        from django.http import Http404
        raise Http404
    if not available():
        return fail(AiError("disabled"))
    try:
        result, cached = analyze_campaign(campaign.customer, campaign)
    except AiError as exc:
        return fail(exc)
    return JsonResponse({"ok": True, **result, "cached": cached})


@never_cache
@login_required
@customer_required
@require_POST
def optimization(request, campaign_id):
    campaign = get_customer_campaign(request.user.customer_profile, campaign_id)
    if not available():
        return fail(AiError("disabled"))
    try:
        result, cached = optimize_campaign(campaign.customer, campaign)
    except AiError as exc:
        return fail(exc)
    return JsonResponse({"ok": True, **result, "cached": cached})
