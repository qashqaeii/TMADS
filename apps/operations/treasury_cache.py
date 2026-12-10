"""Read-only cached central account overview; never used for funding decisions."""
import hashlib
import logging
from django.core.cache import cache
from django.utils import timezone
from apps.telegram_ads.services.platform_credentials import active_platform_token

logger = logging.getLogger(__name__)
MAX_AGE = 120
RETENTION = 3600


def _key():
    token = active_platform_token()
    if not token:
        return None
    return "ops:treasury:v2:" + hashlib.sha256(token.encode()).hexdigest()


def read_treasury():
    try:
        key = _key()
        value = cache.get(key) if key else None
        if isinstance(value, dict) and value.get("ok") and value.get("fetched_at"):
            age = max(0, (timezone.now() - value["fetched_at"]).total_seconds())
            if age <= RETENTION:
                return {**value, "stale": age > MAX_AGE}
    except Exception:
        logger.warning("treasury snapshot unavailable")
    return {"ok": False, "error": "هنوز موجودی معتبر ذخیره نشده است؛ به‌روزرسانی خودکار انجام می‌شود."}


def refresh_treasury():
    from apps.operations.views import _fetch_telegram_ads_treasury
    try:
        key = _key()
        if not key:
            return False
        value = _fetch_telegram_ads_treasury()
        if value.get("ok") and value.get("account_id") and value.get("currency"):
            cache.set(key, {**value, "fetched_at": timezone.now()}, timeout=RETENTION)
            return True
    except Exception:
        logger.warning("treasury refresh failed", exc_info=False)
    return False
