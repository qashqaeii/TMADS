"""Ads web recommendations with verified catalog persistence."""
import logging
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from django.db import transaction
from django.db.models import Q
from apps.telegram_ads.services.telegram_ads_web import TelegramAdsWebClient
from apps.telegram_ads.models import TargetBotCatalogEntry
from apps.telegram_ads.services.bot_recommendation import RecommendationCandidate, normalize_catalog_username, infer_signals_from_text

logger = logging.getLogger(__name__)

class _Markup(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.photo = ""
        self.feed(str(value or "")[:16000])
    def handle_data(self, data):
        self.parts.append(data)
    def handle_starttag(self, tag, attrs):
        if tag == "img":
            src = dict(attrs).get("src") or ""
            try:
                url = urlsplit(src)
                host = url.hostname or ""
                if url.scheme == "https" and (host == "telesco.pe" or host.endswith(".telesco.pe")) and not url.username and len(src) <= 500:
                    self.photo = src
            except ValueError:
                pass

def parse_response(payload):
    if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("bots"), list):
        return None
    rows, seen = [], set()
    for index, row in enumerate(payload["bots"][:100]):
        if not isinstance(row, dict):
            continue
        at = normalize_catalog_username(str(row.get("username") or ""))
        if not at or at.casefold() in seen:
            continue
        seen.add(at.casefold())
        title = " ".join("".join(_Markup(row.get("name")).parts).split())[:200]
        desc = " ".join(_Markup(row.get("cb_item")).parts)
        match = re.search(r"([0-9][0-9,]*)\s+monthly users", desc, re.I)
        monthly = int(match.group(1).replace(",", "")) if match and len(match.group(1)) < 14 else None
        rows.append(RecommendationCandidate(username=at, title=title or at, photo_url=_Markup(row.get("photo")).photo, monthly_users=monthly if monthly and monthly <= 2147483647 else None, score=1000-index, reasons=("telegram",)))
    return rows

def discover(seed):
    try:
        return parse_response(TelegramAdsWebClient().get_similar_bots(bot=seed))
    except Exception as exc:
        logger.info("Ads-native bot discovery unavailable: %s", type(exc).__name__)
        return None

@transaction.atomic
def remember_verified(seed, items):
    for item in items:
        if "telegram" not in item.reasons:
            continue
        category, tags = infer_signals_from_text(item.username, item.title)
        key = item.username.casefold()
        row = TargetBotCatalogEntry.objects.select_for_update().filter(Q(username__iexact=key) | Q(username__iexact=key.lstrip("@"))).first()
        if row is None:
            row, _ = TargetBotCatalogEntry.objects.get_or_create(username=key, defaults={"title": item.title, "photo_url": item.photo_url, "category": category, "tags": sorted(tags), "monthly_users": item.monthly_users})
        if not row.is_active:
            continue
        related = list(row.related_usernames or [])
        if seed.casefold() not in {str(x).casefold() for x in related}:
            row.related_usernames = (related + [seed.casefold()])[-200:]
            row.save(update_fields=["related_usernames"])
