"""Verified, natural Persian numerical narrative; no model arithmetic."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

ONES = ("صفر", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه", "ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نوزده")
TENS = ("", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود")
HUNDREDS = ("", "صد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد")
SCALES = ("", "هزار", "میلیون", "میلیارد", "تریلیون", "کوادریلیون", "کوینتیلیون")


def number_words(value):
    n = int(value)
    if n == 0:
        return ONES[0]
    groups = []
    for scale in SCALES:
        n, group = divmod(n, 1000)
        if group:
            hundreds, rest = divmod(group, 100)
            parts = [HUNDREDS[hundreds]] if hundreds else []
            if rest >= 20:
                tens, units = divmod(rest, 10)
                parts.append(TENS[tens])
                if units:
                    parts.append(ONES[units])
            elif rest:
                parts.append(ONES[rest])
            groups.append(" و ".join(parts) + (" " + scale if scale else ""))
        if not n:
            return " و ".join(reversed(groups))
    return str(value)


def _decimal(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except (InvalidOperation, TypeError, ValueError):
        return None


def _amount(value, places=4):
    return format(value, f".{places}f").rstrip("0").rstrip(".").translate(str.maketrans("0123456789.", "۰۱۲۳۴۵۶۷۸۹٫")) or "۰"


def action_semantics(metrics, objective=""):
    """Never infer a completed purchase or a unique person from generic actions."""
    kind = str(metrics.get("action_type") or "").strip().lower()
    if kind in {"start", "starts", "bot_start", "bot_starts", "start_bot"}:
        return "شروع ربات", "بار ربات استارت شده"
    if kind in {"join", "joins", "channel_join", "channel_joins", "subscribe", "subscribers"}:
        if objective == "bot" and kind in {"join", "joins"}:
            return "شروع ربات", "بار ربات استارت شده"
        if objective == "channel" or kind in {"channel_join", "channel_joins", "subscribe", "subscribers"}:
            return "عضویت در کانال", "عضویت در کانال ثبت شده"
    if kind in {"mini_app_open", "mini_app_opens", "app_open", "app_opens"}:
        return "باز شدن مینی‌اپ", "بار مینی‌اپ باز شده"
    return "اقدام ثبت‌شده", "اقدام ثبت شده"


def performance_narrative(metrics, *, objective="", irr_per_ton=None):
    impressions = metrics.get("impressions") if metrics.get("has_impressions") else None
    clicks = metrics.get("clicks") if metrics.get("has_clicks") else None
    actions = metrics.get("actions") if metrics.get("has_actions") and metrics.get("action_type") else None
    action_label, action_phrase = action_semantics(metrics, objective)
    spent = _decimal(metrics.get("spent_ton")) if metrics.get("currency") == "TON" else None
    rate = _decimal(irr_per_ton)

    def cost(amount):
        if rate and amount:
            toman = amount * rate / 10
            step = Decimal(1000 if toman >= 100000 else 100 if toman >= 10000 else 1)
            rounded = int((toman / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step)
            if rounded:
                return "حدود " + number_words(rounded) + " تومان"
        return _amount(amount) + " گرام"

    parts = []
    if impressions is not None:
        parts.append(number_words(impressions) + " بار دیده شده")
    if clicks is not None:
        parts.append(number_words(clicks) + " کلیک گرفته")
    if actions is not None:
        parts.append(number_words(actions) + " " + action_phrase)
    if not parts:
        return "هنوز آمار قابل اتکایی برای نتیجه تبلیغت نداریم."
    result = ("با هزینه " + cost(spent) + "، " if spent is not None else "طبق آخرین آمار، ") + "تبلیغت " + "، ".join(parts[:-1]) + (" و " if len(parts) > 1 else "") + parts[-1] + "."
    costs = []
    if spent is not None and clicks:
        costs.append("هر کلیک " + cost(spent / Decimal(clicks)))
    if spent is not None and actions:
        costs.append("هر " + action_label + " " + cost(spent / Decimal(actions)))
    if costs:
        result += " به‌طور میانگین، " + " و ".join(costs) + " برات تموم شده."
    if impressions and clicks is not None:
        result += " نرخ کلیک تبلیغت " + _amount(Decimal(clicks) * 100 / Decimal(impressions), 2) + " درصد بوده"
        if clicks and actions is not None:
            result += " و نسبت " + action_label + " به کلیک " + _amount(Decimal(actions) * 100 / Decimal(clicks), 2) + " درصد."
        else:
            result += "."
    if actions is not None:
        result += " این نتیجه لزوماً به معنی خرید یا تعداد مشتری‌های یکتا نیست."
    else:
        result += " هنوز نمی‌شه درباره نتیجه بعد از کلیک نظر قطعی داد."
    if rate and spent is not None:
        result += " مبلغ‌های تومانی با نرخ نمایشی گرام برآورد شدن، نه مبلغ قطعی پرداخت تاریخی."
    if metrics.get("stats_stale"):
        result += " این تحلیل بر اساس آخرین آمار دریافتیه."
    return result
