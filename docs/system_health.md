# Phase 08 — operational health

Open Operations → System health. Only platform managers can read it. The web page uses a cached snapshot; it never contacts Telegram or invokes paid AI. Existing API status also uses the treasury snapshot.

The Celery task runs every three minutes (expires after 170 seconds, soft limit 30s, hard limit 40s). It observes local DB counts, recent API/AI records and a bounded tail of the private diagnostic log. A ten-minute-old snapshot or heartbeat is unknown, not healthy. Heartbeat proves recent scheduled delivery and cache write, not independently the health of Beat, Broker or every worker. Local DB checks include wallet/receipt flags, not full ledger audit. No repairs, retries, or financial changes are triggered.

The HTTP table contains slow requests (>=2s) and HTTP 5xx from the last hour within the last 256 KiB of the current log. It does not represent overall latency or a percentile, and rotation may omit older records. Only controlled route names/counts/durations are shown.

Commands:
    python manage.py gramads_health
    python manage.py gramads_health --local
    systemctl is-active gramads-web gramads-worker gramads-beat gramads-redis
    journalctl -u gramads-worker -u gramads-beat --since "15 minutes ago" --no-pager -n 100

The --local report does not write a heartbeat and cannot certify periodic execution. No active provider probes are added. Admin warnings are visible in the existing management alerts; no external alert delivery is configured.
