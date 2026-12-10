"""Explainable lifetime diagnostics. No provider calls or campaign mutations."""
from decimal import Decimal
from apps.campaigns.models import Campaign

HISTORICAL = {Campaign.Status.PAUSED, Campaign.Status.COMPLETED,
              Campaign.Status.CANCELLED, Campaign.Status.FAILED, Campaign.Status.REJECTED}


def campaign_advice(campaign, metrics):
    if not campaign.remote_ads.exclude(remote_ad_id="").exists():
        return []
    historical = campaign.status in HISTORICAL
    suggestions = []

    def add(tone, title, body, next_step, target="analytics"):
        suggestions.append(dict(tone=tone, title=title, body=body,
                                next_step=next_step, target=target))

    if campaign.status == Campaign.Status.REJECTED:
        add("warning", "بررسی علت رد تبلیغ", "قبل از هزینه دوباره، بهتره دلیل رد شدن رو مشخص کنی.",
            "دلیل ثبت‌شده در تلگرام رو با قوانین، متن و مقصد تطبیق بده.", "management")
    if metrics.get("stats_stale"):
        add("muted", "آمار به‌روز نیست", "این اعداد مربوط به آخرین دریافت آمار هستن، نه لزوماً وضعیت امروز.",
            "قبل از تصمیم مالی، آخرین آمار و موجودی رو بررسی کن.")
        if not historical:
            return suggestions
    if not metrics.get("has_stats"):
        add("muted", "هنوز آمار قابل تحلیل نداریم", "بدون آمار نمی‌شه گفت تبلیغ چه نتیجه‌ای داشته.",
            "اتصال تبلیغ و دریافت آمار از تلگرام رو بررسی کن.", "management")
        return suggestions

    impressions = metrics.get("impressions") if metrics.get("has_impressions") or metrics.get("has_ctr") else None
    clicks = metrics.get("clicks") if metrics.get("has_clicks") else None
    actions = metrics.get("actions") if metrics.get("has_actions") and metrics.get("action_type") else None
    ctr = metrics.get("ctr") if metrics.get("has_ctr") else None
    spent, remaining = metrics.get("spent_ton"), metrics.get("remaining_ton")
    ton = metrics.get("currency") == "TON"
    exhausted = ton and remaining == 0
    if exhausted:
        add("warning", "بودجه تمام شده؛ مانده گزارش‌شده صفر است",
            "تا شروع مجدد، نتیجه این دوره رو بررسی کن؛ شارژ دوباره به معنی بهتر شدن نتیجه نیست.",
            "اگر بعد از بررسی نتیجه تصمیم به ادامه گرفتی، مبلغ آزمایش بعدی رو در مدیریت بودجه بررسی کن.", "budget")
    if historical:
        add("info", "قبل از اجرای بعدی، نتیجه این دوره رو مرور کن",
            "توقف یا پایان تبلیغ به‌تنهایی نشون نمی‌ده که تبلیغ موفق یا ناموفق بوده.",
            "نتیجه ثبت‌شده رو با هدفی که اول کمپین داشتی مقایسه کن.")
    if impressions is not None and impressions >= 2000 and ctr is not None and ctr < 0.5:
        add("info", "متن تبلیغ رو دوباره امتحان کن",
            "با وجود حداقل ۲۰۰۰ نمایش، نرخ کلیک زیر نیم درصد ثبت شده. این فقط یک علامت برای بررسیه، نه معیار قطعی موفقیت.",
            "برای اجرای بعدی فقط شروع متن یا پیشنهاد اصلی رو تغییر بده و نتیجه رو در شرایط مشابه مقایسه کن.", "creative")
    elif impressions and clicks is not None:
        add("info", "از کلیک‌ها برای اجرای بعدی یاد بگیر",
            "آمار نمایش و کلیک مشخصه؛ اما کلیک به‌تنهایی به معنی فروش یا جذب مشتری نیست.",
            "متن فعلی رو به‌عنوان نسخه پایه نگه دار و نتیجه نسخه بعدی رو با همین آمار مقایسه کن.", "creative")
    if actions == 0 and clicks is not None and clicks >= 30:
        add("warning", "کنترل مسیر تبدیل", "با وجود حداقل ۳۰ کلیک، اقدامی ثبت نشده. ممکنه مسئله در مقصد یا ثبت رویداد باشه.",
            "لینک، تجربه ورود به مقصد و ثبت رویداد رو خودت از ابتدا تا انتها امتحان کن.", "creative")
    elif actions is not None and actions > 0:
        add("info", "ارزش اقدام‌های ثبت‌شده رو بررسی کن",
            "تلگرام اقدام ثبت کرده؛ برای سنجش ارزش واقعی باید ببینی این اقدام‌ها به هدف کسب‌وکارت رسیده‌ان یا نه.",
            "تعداد مشتری یا فروش واقعی رو با اقدام‌های ثبت‌شده تطبیق بده.")
    elif clicks is not None and clicks > 0 and actions is None:
        add("muted", "نتیجه بعد از کلیک هنوز مشخص نیست",
            "آمار معتبر اقدام یا نوع اقدام در دسترس نیست؛ نمی‌شه نتیجه گرفت که هیچ تبدیلی اتفاق نیفتاده.",
            "قبل از اجرای بعدی، روش ثبت نتیجه در مقصد رو مشخص کن.", "creative")
    if isinstance(spent, Decimal) and spent.is_finite() and spent > 0 and ton:
        if clicks is not None and clicks > 0:
            add("info", "هزینه هر کلیک رو با ارزش نتیجه مقایسه کن",
                "میانگین هزینه هر کلیک در این دوره حدود " + format(spent / Decimal(clicks), ".4f").translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")) + " گرام بوده.",
                "قبل از افزایش اعتبار، ببین هزینه جذب مشتری با ارزش واقعی اون هماهنگه یا نه.")
    if (not exhausted and ton and isinstance(spent, Decimal) and isinstance(remaining, Decimal)
          and spent.is_finite() and remaining.is_finite() and spent >= 0 and remaining >= 0
          and spent + remaining > 0 and remaining / (spent + remaining) <= Decimal(".10")):
        add("warning", "مانده بودجه کم است", "حداکثر ده درصد اعتبار گزارش‌شده باقی مونده.",
            "قبل از افزایش بودجه، نتیجه واقعی کمپین و سقف هزینه قابل قبولت رو مرور کن.", "budget")
    if not suggestions:
        add("info", "فعلاً تغییرهای زیاد نده", "آمار فعلی برای نتیجه‌گیری قطعی کافی نیست.",
            "هدف کمپین رو مشخص کن و هر بار فقط یک متغیر رو برای مقایسه تغییر بده.")
    return suggestions[:6]
