"""Conservative diagnostics: never persist arbitrary upstream response bodies."""
import re

from apps.telegram_ads.exceptions import TelegramAdsApiError


def safe_api_error_metadata(exc: Exception) -> dict:
    result = {"error": type(exc).__name__}
    if not isinstance(exc, TelegramAdsApiError):
        return result
    code = exc.api_code
    if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", code):
        result["api_code"] = code
    else:
        result["api_code"] = "UNRECOGNIZED"
    # Free-form descriptions may echo credentials, URLs or customer data.
    # Retain only the structured code, not the upstream description.
    result["retryable"] = bool(exc.retryable)
    if exc.method == "createAd":
        result["api_method"] = "createAd"
    return result
