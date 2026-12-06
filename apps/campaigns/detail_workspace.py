"""Read-only presentation facts for the campaign workspace."""
from urllib.parse import urlsplit


def campaign_preview(campaign, creative, remote_ads):
    # The internal campaign title is not the public advertiser name.
    linked = [ad for ad in remote_ads if ad.remote_ad_id]
    raw = linked[0].remote_status_raw if len(linked) == 1 else {}
    raw = raw if isinstance(raw, dict) else {}
    remote_text = raw.get("text")
    text = remote_text if isinstance(remote_text, str) else (creative.ad_text if creative else "")
    source = "آخرین محتوای دریافتی از تلگرام" if isinstance(remote_text, str) else "محتوای ثبت‌شده در گرام ادز"
    destination = campaign.destination or ""
    try:
        parts = urlsplit(destination if "://" in destination else "https://" + destination)
        label = parts.path.strip("/").split("/")[0] if parts.hostname in {"t.me", "telegram.me"} else parts.hostname
    except ValueError:
        label = ""
    mode = campaign.placement
    if mode not in {"search_result", "bot_banner", "channel_post", "video_banner"}:
        mode = {"search": "search_result", "bots": "bot_banner"}.get(campaign.target_type, "channel_post")
    return {"text": text, "destination_label": label or "", "mode": mode,
            "source": source, "multiple": len(linked) > 1}
