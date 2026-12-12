# Phase 13.6 — Essential Production Readiness

Scope reduced at operator request. Reuse current tools, no feature work,
schema change, infrastructure redesign or automatic gate activation.
Baseline 585d71e: operator report 2026-12-12 09:34 UTC shows clean Django
checks, no migration drift, four active systemd services, 21 monitored tasks
OK, no reported ownership/payment/wallet flags, and adequate current resources.
No authenticated latency samples yet; performance tuning is not a release task
unless a real bottleneck appears.

## Essential operator checks

From /root/GramAds, after pulling this revision:

    bash deploy/check-release.sh https://gramads.ir

Existing checker now also runs the direct maintenance probe, reports configured
feature gates and non-secret monetary limits, checks enabled-at-boot services
and Apache configuration, and requires HTTP 200 for each public page with
normal TLS certificate validation. No insecure curl flags or redirects followed.
A nonzero result requires review; do not automatically change configuration.
CLI settings may differ from running service environments; operator must confirm
unit overrides and restart only when intentionally changing configuration.
A successful exit is NOT launch certification. Attention-level maintenance
incidents, pending items, or a missing optional backup still need review.

## Backup — mandatory before activating monetary automation

Use the existing deploy/backup-mysql.sh with a private MySQL client option
file (0600), actual database name and private directory (0700).
Do not paste passwords or keys. Existing backup produces a consistent InnoDB
dump, gzip validation and SHA256SUMS. Then run:

    bash deploy/check-release.sh https://gramads.ir /absolute/private/backup/gramads-actual-directory

The second argument verifies the existing archive and private modes without
restoring or changing files. Confirm age, secure off-host copy and recovery
of deployment config, encryption keys, media and Telegram sessions separately.
A checksum is not proof of restore. One successful restore to a disposable,
isolated MySQL instance plus integrity checks is essential before enabling
financial automation; do not restore into production. Confirm a regular
backup schedule and retention policy rather than blindly creating another job.

## Minimal launch evidence

- Production check, migration check, live maintenance report and release audit
  clean; public HTTPS/login smoke test; authenticated customer and manager GET
  smoke test by operator. No production stress testing.
- All services active and configured for boot; current config protected;
  backup/restore evidence as above. Check installed logrotate policy for
  private diagnostics and regular backup scheduling.
- Independent financial concurrency tests and named-lock checks on disposable
  MySQL for monetary automation; fake-provider fault tests for affected paths.
  No real money or provider writes in the preflight.
- Payment/SMS/Telegram configuration is not proof of live delivery; confirm
  existing real receipts or explicitly authorized minimal test before the
  corresponding gate is enabled.
- Keep all currently disabled gates unchanged. Phase 13.7 may enable only
  individually validated gates with bounded limits and rollback instructions.
  Unknown or failed checks remain blockers for the affected automation,
  not reasons to add unnecessary features or to turn off existing services.

Phase 13.8: record deployed revision, operator evidence and enabled flags;
freeze feature development and retain ordinary backups, security updates and
monitoring. Do not claim permanent zero-maintenance or full certification
from a point-in-time health report. GitHub Actions status is not used as
acceptance criterion at operator request.
