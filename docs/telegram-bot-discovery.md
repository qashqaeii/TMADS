# Telegram Ads web discovery

The web endpoint differs from promoteapi. Configure a dedicated, authorized
operator session using TELEGRAM_ADS_WEB_COOKIE and TELEGRAM_ADS_WEB_HASH in
the service environment (never commit these). Rotate any exposed session.
The adapter performs searchBot with query and field=bots, validates the returned
username, then sends its opaque val to getSimilarBots. Only read operations
are used; redirects are disabled and requests have bounded timeouts.
The existing verified catalog fallback remains available.
Session provisioning and renewal require operator action; automatic login and
hash refresh are not implemented. The endpoint is undocumented and live
compatibility must be checked after provisioning.
