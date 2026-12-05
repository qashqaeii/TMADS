"""Read-only Telegram Ads web discovery using an operator-provisioned session."""
import os
import re
import requests

ORIGIN = "https://ads.telegram.org"
PAGE = ORIGIN + "/account/ad/new"

class WebDiscoveryUnavailable(Exception):
    pass

class TelegramAdsWebClient:
    def get_similar_bots(self, *, bot):
        username = "@" + str(bot).strip().lstrip("@")
        if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", username):
            raise WebDiscoveryUnavailable("invalid username")
        cookie = os.environ.get("TELEGRAM_ADS_WEB_COOKIE", "").strip()
        api_hash = os.environ.get("TELEGRAM_ADS_WEB_HASH", "").strip()
        if not cookie or not re.fullmatch(r"[a-fA-F0-9]{16,128}", api_hash):
            raise WebDiscoveryUnavailable("web session not configured")
        with requests.Session() as session:
            session.headers.update({
                "Cookie": cookie, "Origin": ORIGIN, "Referer": PAGE,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json",
            })
            def call(method, **fields):
                response = session.post(ORIGIN + "/api", params={"hash": api_hash},
                    data={**fields, "method": method}, timeout=(4, 10),
                    allow_redirects=False)
                if response.status_code != 200:
                    raise WebDiscoveryUnavailable("web request rejected")
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("ok") is not True:
                    raise WebDiscoveryUnavailable("web session or request rejected")
                return payload
            target = call("searchBot", query=username, field="bots").get("bot")
            if not isinstance(target, dict) or str(target.get("username", "")).lstrip("@").casefold() != username[1:].casefold():
                raise WebDiscoveryUnavailable("target mismatch")
            value = target.get("val")
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value):
                raise WebDiscoveryUnavailable("invalid target value")
            return call("getSimilarBots", bots=value)
