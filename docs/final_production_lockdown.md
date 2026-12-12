# Phase 13.8 — Final Production Lockdown

Date: 2026-12-12. Stable operational baseline:
a1a61fc18849d9d35a0e7c2ed4c2c5e1364864e0 (documentation-only activation
record; executable baseline 585d71e7f9144aaf556edccb34ceca64b08327cd).
This final handoff closes the planned infrastructure development programme
at the operator's request. It is not full financial/security certification.

## Observed production evidence

- 10:19 UTC: operator ran deploy/check-release.sh. MySQL/Redis available,
  release audit clean, four GramAds systemd units active and enabled,
  NRestarts=0 for each, Apache syntax OK, six public HTTPS reads returned
  HTTP 200. No pending migrations. Django deploy check reported only
  security.W021 (HSTS preload not opted into). One login sample took 5.37s;
  the other five public samples were 0.27–0.54s. No capacity change justified.
- 10:25 UTC: operator updated private configuration and gracefully
  restarted Worker; Django check clean, worker active. Direct probe
  maintenance enabled=true, cleanup=false; financial and ownership audit
  flags zero, no missing unique indexes or schedule drift.
- 10:29:01 UTC: subsequent cached Worker maintenance report confirmed
  enabled=true, cleanup_enabled=false, fresh=true, status=healthy.
  All 21 monitored tasks OK, default queue depth zero, no incidents,
  no reported uncertain finance, stuck operations or stale sync.
  Disk free 62.2%. Both recovery actions skipped because no repair was
  needed; zero sessions deleted. This confirms the worker-side flag,
  not execution of a recovery under failure or live web-process settings.

## Operational policy

Maintain existing manual campaign/payment flows and scheduled monitoring.
Last full CLI gate inventory (10:19 UTC) recorded Telegram write and paid
submission on, customer-owned and customer-assets off, all new autonomous
financial gates off, all automatic submission/account/budget limits zero.
Only the maintenance flag was subsequently enabled in the operator's
reported procedure. No evidence of other gate changes; verify actual
settings locally before future changes. Do not enable deferred gates to
satisfy a progress indicator.

Keep GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED=true and
GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED=false. Maintenance is limited
to guarded missed treasury/read and session-refresh recovery; no automatic
restart, payment, ad submission or monetary replay.

Deferred: automatic submission, account creation, cancellation, payment
recovery, direct self-service, automatic budget variants, financial
reconciliation, rejection recovery, treasury enforcement, smart auto-pause.
Independent MySQL financial races, provider/crash boundaries, backup
restoration, complete browser QA and authenticated latency remain unverified.
A clean production audit is not a substitute. Do not activate monetary
automation without the required safety evidence. No GitHub Actions result
is used as acceptance evidence at operator request.

## Essential ongoing operations

- Verify a recent private MySQL backup, recurring backup schedule, secure
  off-host copy, and one isolated restore with integrity checks. Preserve
  deployment configuration, encryption keys, media and session recovery
  material securely. Backup/restore evidence has NOT been supplied.
  Use existing deploy/backup-mysql.sh and deploy/check-release.sh with
  the archive directory; never restore into the production database.
  This is an outstanding operational safeguard even in manual mode.
- Keep systemd services, TLS renewal, private log rotation, disk capacity,
  and security updates under normal operational monitoring.
- Use the existing command center for exceptions. For a release or real
  incident: bash deploy/check-release.sh https://gramads.ir
  (optional second argument is an existing private backup directory).
  No routine manual restart or schema change is required.
- For a maintenance regression, revert only the maintenance flag in the
  private configuration and gracefully restart the worker when no sensitive
  operation is running. Never purge queues or replay uncertain payments/
  transfers. For code rollback, use a reviewed compatible revision and
  validate schema; do not roll back the database blindly.

## Closure

No new features, dependency updates, migrations, service-unit edits,
production credentials, code changes or automatic activations in this
final revision. Pulling this record requires no service restart.
Development freeze means no further planned infrastructure phases, not
a technical branch protection change or a permanent maintenance guarantee.
Operational release: limited maintenance + existing manual flows, healthy
at last observation. Full autonomous financial release: not certified.
