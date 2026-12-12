# Phase 11 — Autonomous Maintenance

The existing systemd restart-on-failure policy and domain-specific reconciliation
engines remain authoritative. This phase never resets financial or advertising
claims, restarts services, purges the broker, deletes financial records, or
replays provider mutations.

## Operation

* Celery observes allowlisted scheduled task start, finish and successful delivery
  in shared cache (48-hour retention). No args, credentials, provider response or
  customer IDs are captured. A successful task execution is not proof that a
  provider operation succeeded; business uncertainty is read from domain state.
* The maintenance tick (180 seconds, expires at 170 seconds, hard limit 60)
  inspects database, cache, Redis broker, default queue ready depth (all default
  priority buckets), disk space, schedule flags, worker heartbeat, cached
  financial/advertising health, rate and treasury freshness, and session file
  metadata. Ready depth excludes reserved/unacknowledged work and custom routes.
  A recent private session file is not evidence of valid authentication; the
  existing session task verifies it with Telegram.
* The existing treasury and web-session read jobs gain expiration/time limits
  to bound stale work. An old running marker means possible interruption, never
  permission to replay. A provider timeout can still need operator review.
* Stable incident keys are reported in the current health/alert screens and
  deduplicated in private diagnostic logs for 24 hours. No external alert
  transport is added. If the worker or Redis fails the cached report can become
  stale; use the independent probe below.
* Optional recovery requeues a **missed read-only treasury refresh** when
  its execution marker is late, its last scheduled dispatch is at least five
  minutes old, the shared Redis cache/DB/heartbeat are healthy, the default
  queue has fewer than five ready tasks, and no critical incident or schedule
  drift is present. At most one extra publish per 15 minutes. A normal provider
  failure is not retried by this mechanism. A missed web-session refresh is
  also eligible only when its last observed execution succeeded, the private
  session file is stale, and scheduled dispatch is at least 15 minutes old.
  Both recovery paths share one 15-minute cooldown. Known rejection or missing
  session files require review. Rate refresh follows the existing schedule.
  No credential rotation or authentication retry is introduced. Audit records
  request/publish, not provider success.
* Optional housekeeping removes only Django database sessions already expired
  for seven days (max 200/day), rechecking expiry in the deletion query. It is
  separately gated and audited; no customer records or session files are deleted.
  Redis locks here are bounded cooldowns for non-financial maintenance only.
  Shared-cache loss disables corrective actions.

## Rollout

Both flags default false. Observation remains on after setup_beat.

```
GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED=false
GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED=false
```

Run `python manage.py maintenance_status` for the cached worker report or
`python manage.py maintenance_status --probe` for an independent local check.
Both are read-only with respect to application records, queue and providers.
`--strict` returns nonzero on critical/unknown status.

The optional systemd probe is independent of Celery; it does not restart
anything and is not automatically installed. After checking the installed
service account, bind paths, logs permissions and production environment match:

```bash
sudo install -m 0644 deploy/systemd/gramads-maintenance-probe.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gramads-maintenance-probe.timer
sudo systemctl start gramads-maintenance-probe.service
sudo journalctl -u gramads-maintenance-probe.service -n 40 --no-pager
```

A failing probe is recorded by systemd/journald; external paging is not included.
Disable the optional timer with `systemctl disable --now gramads-maintenance-probe.timer`.
Never install or enable automated recovery before verifying MySQL CI, live
read-only probes and the real service environment. Existing pending/uncertain
orders, payments and ad operations must use the existing reconciliation tools.
