"""Optional authenticated Telegram MTProto discovery; no interactive login in web workers."""
import asyncio
import os
import logging
from asgiref.sync import async_to_sync
from apps.telegram_ads.services.bot_recommendation import RecommendationCandidate, normalize_catalog_username, infer_signals_from_text
from apps.telegram_ads.models import TargetBotCatalogEntry

logger = logging.getLogger(__name__)

async def _discover(seed):
    from telethon import TelegramClient, functions, types
    from telethon.sessions import StringSession
    client = TelegramClient(StringSession(os.environ["TELEGRAM_DISCOVERY_SESSION"]), int(os.environ["TELEGRAM_DISCOVERY_API_ID"]), os.environ["TELEGRAM_DISCOVERY_API_HASH"], request_retries=0, connection_retries=0, flood_sleep_threshold=0)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return []
        peer = await client.get_input_entity(seed)
        if not isinstance(peer, types.InputPeerUser):
            return []
        result = await client(functions.bots.GetBotRecommendationsRequest(bot=types.InputUser(peer.user_id, peer.access_hash)))
        return [RecommendationCandidate(username=at, title=str(getattr(user, "first_name", "") or at)[:200], score=1000-index, reasons=("telegram",)) for index, user in enumerate(result.users[:60]) if getattr(user, "bot", False) and (at := normalize_catalog_username(str(getattr(user, "username", "") or "")))]
    finally:
        await client.disconnect()

async def _bounded(seed):
    return await asyncio.wait_for(_discover(seed), timeout=12)

def discover(seed):
    if not all(os.environ.get(key) for key in ("TELEGRAM_DISCOVERY_SESSION", "TELEGRAM_DISCOVERY_API_ID", "TELEGRAM_DISCOVERY_API_HASH")):
        return None
    try:
        return async_to_sync(_bounded)(seed)
    except Exception as exc:
        logger.warning("Telegram bot discovery unavailable: %s", type(exc).__name__)
        return None

def remember_verified(seed, items):
    for item in items:
        if "telegram" not in item.reasons:
            continue
        category, tags = infer_signals_from_text(item.username, item.title)
        TargetBotCatalogEntry.objects.get_or_create(username=item.username.casefold(), defaults={"title": item.title, "photo_url": item.photo_url, "category": category, "tags": sorted(tags), "related_usernames": [seed.casefold()]})
