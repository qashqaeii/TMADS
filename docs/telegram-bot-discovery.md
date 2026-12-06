# Telegram Ads web discovery

Configure a dedicated authorized operator session once in the service environment:
TELEGRAM_ADS_WEB_COOKIE (a valid Cookie header) and TELEGRAM_ADS_WEB_HASH.
Never commit or log either value. The adapter uses only searchBot and
getSimilarBots and a GET of the ad creation page; no write operations.

The current Cookie jar and hash are persisted atomically in
runtime/telegram_ads.session (private directory, mode 0700; file 0600 on Linux).
An optional TELEGRAM_ADS_WEB_SESSION_FILE absolute path overrides the location.
Both web and worker must share the same writable directory. On native deploy:
create /root/GramAds/runtime owned by gramads:gramads with mode 0700 and
allow /srv/gramads/runtime in the web and worker systemd ReadWritePaths.
The repository's unit examples include this path.

Celery Beat schedules a refresh every five minutes. It accepts new cookies
and an unambiguous API hash exposed by the authorized page. If no new hash is
found, it checks the existing hash instead. Every scheduled refresh validates
its candidate via the read-only searchBot response before persisting it.
TELEGRAM_ADS_WEB_PROBE_BOT optionally selects a known searchable bot (default
@BotFather); set it to a bot confirmed searchable in the operator account if
necessary. A failed validation raises a task failure, not a success. Discovery retries
once after an explicit session rejection. Rate limits and redirects are not
retried. A failed refresh does not overwrite the last saved session. The
verified catalog fallback remains available. No database migration or new
service is required.

The web endpoint is undocumented; confirm the page hash format and renewal
behavior on the actual authorized account. Refresh cannot recreate a revoked
session, extend a server-enforced absolute expiry, or bypass a login challenge.
If login is required, stop web and worker, replace the initial credentials
in .env, remove the private session file, and restart both services.
Never share the session file or its contents.
