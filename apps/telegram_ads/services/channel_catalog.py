"""Privacy-preserving public channel discovery."""
import logging
import re

from apps.telegram_ads.targeting.normalize import parse_bot_peer_input
from apps.telegram_ads.services.bot_recommendation import infer_signals_from_text

logger = logging.getLogger(__name__)


def remember_channel(metadata):
    from apps.telegram_ads.models import TargetChannelCatalogEntry

    # Require an official public username, never an invite or a private ID.
    at, _ = parse_bot_peer_input(str(metadata.get("username") or ""))
    if not at or type(metadata.get("channel_id")) is not int or not metadata["channel_id"]:
        return
    title = re.sub(r"<[^>]*>", "", str(metadata.get("title") or "")).strip()[:200]
    category, _ = infer_signals_from_text(at, title)
    try:
        TargetChannelCatalogEntry.objects.get_or_create(
            username=at.casefold(), defaults={"title": title, "category": category}
        )
    except Exception:
        logger.exception("public channel catalog learning failed")


def related_channels(seed, title, blocked, limit=28):
    from apps.telegram_ads.models import TargetChannelCatalogEntry

    category, _ = infer_signals_from_text(seed, title)
    if not category:
        return []
    try:
        rows = TargetChannelCatalogEntry.objects.filter(
            is_active=True, category=category
        ).order_by("-updated_at", "username")[:200]
        return [
            {"username": row.username, "title": row.title, "score": 55,
             "reasons": ["catalog_category"]}
            for row in rows if row.username.casefold().lstrip("@") not in blocked
        ][:limit]
    except Exception:
        logger.exception("public channel catalog lookup failed")
        return []
