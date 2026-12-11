"""Free, deterministic advisor based only on verified local campaign observations."""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.campaigns.models import Campaign
from apps.campaigns.advisor_narrative import action_semantics, performance_narrative

MAX_AGE = timedelta(minutes=15)
HISTORICAL = {Campaign.Status.PAUSED, Campaign.Status.COMPLETED, Campaign.Status.CANCELLED,
              Campaign.Status.FAILED, Campaign.Status.REJECTED}


def observation_state(campaign, metrics, *, now=None):
    now = now or timezone.now()
    stamp = metrics.get("last_updated")
    if campaign.customer_hidden_at or not metrics.get("has_stats") or not stamp or stamp > now:
        return "unknown"
    if metrics.get("has_impressions") and metrics.get("has_clicks") and metrics["clicks"] > metrics["impressions"]:
        return "inconsistent"
    if campaign.status in HISTORICAL:
        return "historical"
    if campaign.status != Campaign.Status.ACTIVE:
        return "unknown"
    if metrics.get("stats_stale") or now - stamp > MAX_AGE:
        return "stale"
    return "fresh"


def local_report(campaign, metrics, *, linked=None):
    """Never call a provider, mutate a campaign, or estimate financial results."""
    if linked is None:
        linked = campaign.remote_ads.exclude(remote_ad_id="").count() == 1
    state = observation_state(campaign, metrics) if linked else "unknown"
    result = {"state": state, "summary": "", "opening": "", "actions": [],
              "metrics": [], "as_of": metrics.get("last_updated") if linked else None}
    if state in {"unknown", "inconsistent", "stale"}:
        result["summary"] = {
            "unknown": "برای تحلیل، هنوز آمار تأییدشده کافی نداریم.",
            "inconsistent": "آمار دریافتی با هم سازگار نیست؛ فعلاً تصمیم نگیرید.",
            "stale": "آمار تازه در دسترس نیست؛ بهتر است فعلاً تغییری ندهید.",
        }[state]
        result["actions"] = [{"id": "observe", "title": "مشاهده آخرین آمار",
            "body": "پس از همگام‌سازی بعدی، نتیجه تبلیغ را دوباره بررسی کنید."}]
        return result
    safe = dict(metrics)
    if not safe.get("action_type"):
        safe.update(has_actions=False, has_conversion=False)
    result["opening"] = performance_narrative(safe, objective=campaign.objective)
    for key, flag, title in (
        ("impressions", "has_impressions", "نمایش"),
        ("clicks", "has_clicks", "کلیک"),
        ("actions", "has_actions", action_semantics(safe, campaign.objective)[0]),
        ("ctr", "has_ctr", "نرخ کلیک"),
    ):
        result["metrics"].append({"title": title, "value": safe.get(key) if safe.get(flag) else None,
                                  "percent": key == "ctr"})
    actions = result["actions"]

    def add(key, title, body):
        if len(actions) < 3:
            actions.append({"id": key, "title": title, "body": body})

    if campaign.status == Campaign.Status.REJECTED:
        add("policy_review", "دلیل رد تبلیغ را بررسی کنید", "قبل از ارسال دوباره، علت رد را با متن و مقصد تطبیق دهید.")
    remaining, spent = safe.get("remaining_ton"), safe.get("spent_ton")
    budget_low = (safe.get("currency") == "TON" and isinstance(remaining, Decimal)
        and (remaining == 0 or (isinstance(spent, Decimal) and spent + remaining > 0
            and remaining / (spent + remaining) <= Decimal("0.1"))))
    clicks = safe.get("clicks") if safe.get("has_clicks") else None
    impressions = safe.get("impressions") if safe.get("has_impressions") else None
    count = safe.get("actions") if safe.get("has_actions") else None
    if count == 0 and clicks is not None and clicks >= 30:
        add("destination_review", "مسیر پس از کلیک را بررسی کنید",
            "با وجود کلیک، اقدامی ثبت نشده است؛ مقصد و روش ثبت نتیجه را امتحان کنید. این به تنهایی ثابت نمی‌کند که تبلیغ ضعیف است.")
    if budget_low:
        add("budget_review", "مانده اعتبار را بررسی کنید",
            "قبل از افزایش اعتبار، ارزش نتیجه ثبت‌شده را با هزینه مقایسه کنید.")
    if impressions is not None and impressions >= 2000 and safe.get("has_ctr") and safe["ctr"] < 0.5:
        add("creative_test", "یک متن متفاوت آزمایش کنید",
            "فقط شروع متن یا پیشنهاد اصلی را عوض کنید و نتیجه را در شرایط مشابه مقایسه کنید؛ این نرخ معیار قطعی موفقیت نیست.")
    if state == "historical":
        add("review_paused", "نتیجه دوره قبلی را مرور کنید", "این آمار تاریخی است و نشانه عملکرد جاری تبلیغ نیست.")
    elif clicks and count is None:
        add("outcome_review", "نتیجه واقعی را مشخص کنید", "نوع اقدام یا آمار آن مشخص نیست؛ کلیک را با نتیجه واقعی کسب‌وکار تطبیق دهید.")
    if not actions:
        add("observe", "فعلاً پایش را ادامه دهید", "داده فعلی دلیل کافی برای تغییر قیمت یا بودجه فراهم نمی‌کند.")
    result["summary"] = actions[0]["title"]
    return result
