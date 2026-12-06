"""Read-only discovery with a persistent, operator-authorized web session."""
import html
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.conf import settings

ORIGIN = "https://ads.telegram.org"
PAGE = ORIGIN + "/account/ad/new"
HOST = "ads.telegram.org"
HASH = re.compile(r"[a-fA-F0-9]{16,128}")
TIMEOUT = (4, 10)


class WebDiscoveryUnavailable(Exception):
    pass


class SessionRejected(WebDiscoveryUnavailable):
    pass


def _path():
    return Path(os.environ.get("TELEGRAM_ADS_WEB_SESSION_FILE") or
                settings.BASE_DIR / "runtime" / "telegram_ads.session")


@contextmanager
def _locked(path):
    # All processes share this file; never hold a database transaction over HTTP.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        if os.name == "nt":
            import msvcrt
            if os.fstat(lock.fileno()).st_size == 0:
                lock.write(b"\0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def _cookies(session):
    return [
        {"name": c.name, "value": c.value, "domain": c.domain,
         "path": c.path, "secure": c.secure, "expires": c.expires}
        for c in session.cookies
        if c.domain.lstrip(".") in {HOST, "telegram.org"} and not c.is_expired()
    ]


def _load(session, path):
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            api_hash = data["hash"]
            rows = data["cookies"]
            if not isinstance(api_hash, str) or not HASH.fullmatch(api_hash):
                raise ValueError
            if not isinstance(rows, list) or not rows:
                raise ValueError
            for row in rows:
                if row["domain"].lstrip(".") not in {HOST, "telegram.org"}:
                    raise ValueError
                session.cookies.set(**row)
            if not _cookies(session):
                raise ValueError
            return api_hash
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            raise WebDiscoveryUnavailable("stored web session invalid") from None
    raw = os.environ.get("TELEGRAM_ADS_WEB_COOKIE", "").strip()
    api_hash = os.environ.get("TELEGRAM_ADS_WEB_HASH", "").strip()
    if not raw or not HASH.fullmatch(api_hash):
        raise WebDiscoveryUnavailable("web session not configured")
    try:
        jar = SimpleCookie()
        jar.load(raw)
        for name, value in jar.items():
            session.cookies.set(name, value.value, domain=HOST, path="/", secure=True)
    except (CookieError, ValueError, TypeError):
        raise WebDiscoveryUnavailable("invalid initial cookie") from None
    if not _cookies(session):
        raise WebDiscoveryUnavailable("invalid initial cookie")
    return api_hash


def _save(session, path, api_hash):
    rows = _cookies(session)
    if not rows:
        raise WebDiscoveryUnavailable("no valid cookies returned")
    data = {"hash": api_hash, "cookies": rows,
            "updated_at": datetime.now(timezone.utc).isoformat()}
    fd, tmp = tempfile.mkstemp(prefix=".telegram_ads.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=True)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _page_hash(page):
    # Accept only explicitly identified web API URLs, never arbitrary hex strings.
    source = html.unescape(page).replace(r"\/", "/")
    values = set(re.findall(
        r"""(?:https://ads\.telegram\.org)?/api\?hash=([a-fA-F0-9]{16,128})(?![a-fA-F0-9])""",
        source,
    ))
    if len(values) != 1:
        raise WebDiscoveryUnavailable("web API hash not found or ambiguous")
    return values.pop()


def _refresh(session, previous_hash):
    response = session.get(PAGE, timeout=TIMEOUT, allow_redirects=False)
    if response.status_code in {401, 403}:
        raise SessionRejected("web session rejected")
    if response.status_code != 200 or urlsplit(response.url).hostname != HOST:
        raise WebDiscoveryUnavailable("web refresh rejected")
    try:
        return _page_hash(response.text)
    except WebDiscoveryUnavailable:
        # A page without an explicit hash is not proof of expiration.
        # The caller must validate the existing hash before saving anything.
        return previous_hash


def _probe(session, api_hash):
    # Use the same read-only API contract as real discovery, never a write.
    username = os.environ.get("TELEGRAM_ADS_WEB_PROBE_BOT", "@BotFather").strip()
    username = "@" + username.lstrip("@")
    if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", username):
        raise WebDiscoveryUnavailable("invalid web session probe configuration")
    payload = _call(session, api_hash, "searchBot", query=username, field="bots")
    target = payload.get("bot")
    if not isinstance(target, dict) or str(target.get("username", "")).lstrip("@").casefold() != username[1:].casefold():
        raise WebDiscoveryUnavailable("web session probe target not verified")
    value = target.get("val")
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value):
        raise WebDiscoveryUnavailable("web session probe response invalid")


def _call(session, api_hash, method, **fields):
    response = session.post(ORIGIN + "/api", params={"hash": api_hash},
                            data={**fields, "method": method}, timeout=TIMEOUT,
                            allow_redirects=False)
    if response.status_code in {401, 403}:
        raise SessionRejected("web session rejected")
    if response.status_code != 200:
        raise WebDiscoveryUnavailable("web request rejected")
    try:
        payload = response.json()
    except ValueError:
        raise WebDiscoveryUnavailable("invalid web response") from None
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        error = str(payload.get("error", "") if isinstance(payload, dict) else "")
        if error.strip().lower().replace(" ", "_") in {
            "invalid_hash", "hash_invalid", "session_expired", "unauthorized",
            "auth_required", "invalid_session", "session_invalid",
        }:
            raise SessionRejected("web session rejected")
        raise WebDiscoveryUnavailable("web request rejected")
    return payload


def _lookup(session, api_hash, username):
    target = _call(session, api_hash, "searchBot", query=username, field="bots").get("bot")
    if not isinstance(target, dict) or str(target.get("username", "")).lstrip("@").casefold() != username[1:].casefold():
        raise WebDiscoveryUnavailable("target mismatch")
    value = target.get("val")
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value):
        raise WebDiscoveryUnavailable("invalid target value")
    return _call(session, api_hash, "getSimilarBots", bots=value)


class TelegramAdsWebClient:
    def _run(self, username=None):
        path = _path()
        try:
            with _locked(path), requests.Session() as session:
                session.headers.update({
                    "Origin": ORIGIN, "Referer": PAGE,
                    "X-Requested-With": "XMLHttpRequest", "Accept": "application/json",
                })
                api_hash = _load(session, path)
                if username is None:
                    api_hash = _refresh(session, api_hash)
                    _probe(session, api_hash)
                    result = True
                else:
                    try:
                        result = _lookup(session, api_hash, username)
                    except SessionRejected:
                        api_hash = _refresh(session, api_hash)
                        result = _lookup(session, api_hash, username)
                _save(session, path, api_hash)
                return result
        except (requests.RequestException, OSError):
            # Requests exceptions may contain a URL with the session hash.
            raise WebDiscoveryUnavailable("web session transport or storage failure") from None

    def refresh_session(self):
        return self._run()

    def get_similar_bots(self, *, bot):
        username = "@" + str(bot).strip().lstrip("@")
        if not re.fullmatch(r"@[A-Za-z0-9_]{5,32}", username):
            raise WebDiscoveryUnavailable("invalid username")
        return self._run(username)
