"""Bounded, allowlisted campaign settings for the advisor. Never send raw payloads."""
import re

from apps.telegram_ads.targeting.normalize import parse_bot_peer_input


def campaign_analysis_context(campaign, clean):
    targeting = getattr(getattr(campaign, "targeting", None), "config", None)
    targeting = targeting if isinstance(targeting, dict) else {}
    settings = campaign.ad_settings if isinstance(campaign.ad_settings, dict) else {}
    result = {}
    for key in ("bot_ids", "channel_ids", "exclude_channel_ids"):
        values = targeting.get(key)
        if isinstance(values, list):
            names = []
            for value in values[:30]:
                if not isinstance(value, str):
                    continue
                peer, _ = parse_bot_peer_input(value)
                if peer and re.search("[A-Za-z]", peer):
                    names.append(peer.lstrip("@"))
            if values:
                result[key] = {"selected_count": len(values), "public_names_sample": names}
    for key in ("search_queries", "country_codes", "language_codes", "topic_ids",
                "exclude_topic_ids", "location_ids"):
        values = targeting.get(key)
        if isinstance(values, list) and values:
            result[key] = {"selected_count": len(values), "sample": [
                clean(value, 80) for value in values[:20] if isinstance(value, (str, int))
            ]}
    for key in ("channel_mode", "device", "intersect_topics", "exclude_political_channels", "political_channels_only"):
        value = targeting.get(key)
        if isinstance(value, (bool, str)):
            result[key] = clean(value, 40) if isinstance(value, str) else value
    delivery = {}
    for key in ("impression_frequency", "show_userpic"):
        value = settings.get(key)
        if isinstance(value, (bool, int)):
            delivery[key] = value
    schedule = settings.get("schedule")
    if isinstance(schedule, dict):
        delivery["custom_schedule_configured"] = bool(schedule)
    for key in ("cpm_bid", "budget_irr", "daily_cap_irr", "account_budget_amount", "account_daily_budget_limit", "budget_currency"):
        value = getattr(campaign, key, None)
        if value is not None:
            delivery[key] = str(value)
    for key in ("schedule_start", "schedule_end"):
        value = getattr(campaign, key, None)
        if value:
            delivery[key] = value.isoformat()
    creative = campaign.creatives.first()
    return {
        "targeting": result,
        "delivery_settings": delivery,
        "creative": {
            "title": clean(creative.title, 120) if creative else "",
            "cta": clean(creative.cta_label, 64) if creative else "",
            "has_media": bool(creative and creative.media),
        },
        "scope_note": "Stored campaign configuration, not verified historical placement-level results.",
    }
