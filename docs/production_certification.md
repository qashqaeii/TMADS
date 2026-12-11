# Phase 10 — Production certification runbook (private repository)

No GitHub Actions changes, no public repository requirement, no automated production mutations. Repository implementation is not production certification.

## 1. Maintenance and backup before schema changes
- Schedule a maintenance window. Stop incoming writes (including callbacks/webhooks) and wait for running financial and ad operations to finish or be reconciled; then stop web, worker and beat. Never kill a worker during a possible remote mutation. Keep MySQL available.
- Record the old code revision and migrations. Back up the database with a private MySQL client option file, mode 0600, using `bash deploy/backup-mysql.sh /absolute/private/client.cnf DB_NAME /absolute/private/backup-dir`. Do not paste credentials into chat or the command line.
- Also securely back up media, runtime session files, and deployment configuration/encryption keys separately. Encrypt backups and retain an off-host copy with restricted access. Keep files outside the web root. A gzip/checksum check proves file readability, not restoration.
- Restore into an isolated test MySQL instance/database first, with no production provider credentials, worker, callbacks or public access. Check counts, schema, payment/ledger integrity and restore time. No automatic restore into production is provided.
- Pull the new revision while services are stopped. Run `python manage.py gramads_release_audit --preflight`. If any duplicate group is reported, stop. Do not delete or merge records automatically.
- Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, `python manage.py migrate --plan`, then migrate first on the isolated copy. The five guard migrations add stored generated columns and unique indexes; MySQL may rebuild/lock tables and DDL is not transactionally reversible. On failure, inspect the exact schema before retrying; never fake migrations. No auto-cleanup occurs.
- After isolated migration/tests/restore succeed, repeat preflight and migration on production during maintenance. Collect static and restart services. Keep automatic financial and pause gates off until independently verified.

## 2. Database and tenant audit
`python manage.py gramads_release_audit` returns counts only: duplicate groups, missing/wrong unique indexes, cross-owner links, wallet/payment mismatch flags, scheduled task duplication/missing/disabled/interval drift and local health freshness. Nonzero exit means review. No credentials, identifiers or records are printed. The 12 original partial constraints become 11 ordinary unique guards (two remote-ad constraints combined, preserving legacy blank account scope). Each migration performs its own duplicate check. This does not prove every possible ownership relationship or full ledger history.

## 3. Local quality tests (not GitHub Actions)
Use a disposable environment, explicitly configure a separate test database, disable real provider writes, SMS and payment gateways; use local settings. Never run pytest against the production database.
    python -m pytest -q tests/test_portable_integrity_guards.py tests/test_automatic_budget.py tests/test_funding_reconciliation.py tests/test_remote_operation_recovery.py tests/test_campaign_smart_management.py tests/test_system_health.py
Repeat using MySQL 8 with a disposable test database and dedicated credentials. Browser QA: use the existing Playwright workspace suite with disposable local users (see tests/e2e/README.md); do not point the suite at production. For release, run the whole suite and independently inspect existing failures; CI billing/repository visibility is not a reason to ignore genuine application failures.

## 4. Operational measurements
After scheduled tasks have run, execute `bash deploy/check-release.sh https://gramads.ir` on the host. It reports service state, restart count, memory/disk, deployment checks, audit, and three public GET latency samples per path. It does not prove authenticated performance. Use browser DevTools Network with an authorized customer and manager to measure dashboard, detail, finance and admin pages (cold/warm, at least 10 measurements per path, record median/p95, no live mutation). Check system health for slow routes and logs; test under expected load in isolated staging. The existing single-concurrency worker can queue behind slow API calls. Do not raise concurrency until database locking and provider rate limits are tested. The optional setup_beat command now reads the current settings schedule; use --dry-run first. Existing disabled tasks remain disabled, and duplicate custom schedules are reported rather than removed.

## 5. Certification criteria
- No duplicate groups, missing uniqueness indexes or cross-owner flags; all financial flags reconciled.
- All four systemd services running, fresh health and scheduled heartbeat, no duplicate tasks; stable resource consumption.
- Isolated MySQL migration and restore completed; backup and key recovery verified.
- Local financial, permissions, recovery, payment and browser tests passed; known existing failures classified and resolved.
- Actual latency evidence, device QA, and provider tests verified by authorized operator.
- Verify real payment/refund and Telegram operations only with explicit limited test authorization. No automatic gate activation.
- Until evidence is collected, release remains NOT CERTIFIED.


### DatabaseScheduler expiry contract
The project uses django-celery-beat DatabaseScheduler. In CELERY_BEAT_SCHEDULE
use options.expire_seconds (not options.expires): ModelEntry imports the former
into the database and publishes it to Celery as expires. The old spelling was
silently lost when Beat reimported its settings at startup. setup_beat validates
the canonical spelling and the release audit compares the actual stored expiry;
do not suppress drift warnings. Run setup_beat, restart Beat, then rerun the audit.
No dependency upgrade or service unit change is required.
