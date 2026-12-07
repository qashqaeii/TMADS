"""Verified numerical narrative for the campaign advisor; no model arithmetic."""
from decimal import Decimal, InvalidOperation

DIGITS = str.maketrans("0123456789.,", "۰۱۲۳۴۵۶۷۸۹٫٬")


def _number(value, places=0):
    return format(value, f",.{places}f").translate(DIGITS)


def performance_narrative(metrics):
    parts = []
    impressions = metrics.get("impressions") if metrics.get("has_impressions") else None
    clicks = metrics.get("clicks") if metrics.get("has_clicks") else None
    actions = metrics.get("actions") if metrics.get("has_actions") and metrics.get("action_type") else None
    for value, label in ((impressions, "نمایش"), (clicks, "کلیک"), (actions, "اقدام")):
        if value is not None:
            parts.append(f"{_number(value)} {label}")
    result = "طبق آخرین آمار کل دوره، " + (" و ".join(parts) + " برای تبلیغت ثبت شده." if parts else "هنوز عدد قابل اتکایی برای نتیجه تبلیغ نداریم.")
    if impressions and clicks is not None:
        result += f" یعنی نرخ کلیک تبلیغت {_number(Decimal(clicks) * 100 / Decimal(impressions), 2)} درصده."
    if clicks and actions is not None:
        result += f" نسبت اقدام به کلیک {_number(Decimal(actions) * 100 / Decimal(clicks), 2)} درصده؛ اقدام لزوماً به معنی خرید نیست."
    if metrics.get("currency") == "TON":
        try:
            spent = Decimal(str(metrics.get("spent_ton")))
            if spent.is_finite() and spent >= 0:
                result += f" هزینه ثبت‌شده {_number(spent, 4)} گرام بوده."
                if clicks:
                    result += f" میانگین هزینه هر کلیک {_number(spent / Decimal(clicks), 4)} گرام"
                    if actions:
                        result += f" و هر اقدام {_number(spent / Decimal(actions), 4)} گرام"
                    result += " شده."
                elif actions:
                    result += f" میانگین هزینه هر اقدام {_number(spent / Decimal(actions), 4)} گرام شده."
        except (InvalidOperation, TypeError, ValueError):
            pass
    if actions is None:
        result += " آمار معتبر نوع اقدام در دسترس نیست؛ پس نمی‌شه درباره تعداد مشتری نتیجه گرفت."
    if metrics.get("stats_stale"):
        result += " این گزارش بر اساس آخرین آمار دریافتیه و ممکنه وضعیت فعلی تغییر کرده باشه."
    return result
