# Phase 13.2 — Independent test suite validation

Operator decision: do not use GitHub Actions failure status as a remediation
target. No workflow changes, skipped tests, relaxed checks or claim of CI success.
Repository visibility by itself does not establish the cause of a test failure.

## Confirmed production baseline

The supplied 2026-12-12 06:43 UTC deployment log confirms 131dd3e installed,
Django check and migration drift clean, all 22 scheduled entries present,
zero ready default-queue jobs, zero reported financial/ownership/duplicate
flags, 25 successful and zero failed API requests. The new direct maintenance
probe has no incidents and reports hourly task threshold 3900s. Its overall
status remains unknown until hourly execution is observed. An older cached
report can still show the prior warning. This does not prove all code paths.

## Source-level remediation

- Customer-owned campaign regression now uses the real transactional claim
  and finalization, mocking only independent policy/catalog and remote I/O.
  Assert repeated submission fails and provider mutation occurs only once;
  retain no order, wallet or ledger assertions.
- Telegram webhook regression isolates enqueue from execution, uses a private
  callback, reloads the stored row after processing, asserts wallet rendering,
  processed callback receipt, cleared payload, and no duplicate queue/render.
  This is not a fix for the stale-worker fencing risk identified in QA-06.

## Run without GitHub Actions

Use a development/test host with dependencies already installed, not a live
production environment. From the repository root after committing:

    python scripts/run_isolated_quality.py
    python scripts/run_isolated_quality.py --all

The runner archives HEAD into a disposable directory, refuses tracked runtime
files/symlinks, strips inherited environment/credentials, uses local Django
settings, SQLite, local-memory cache and memory broker, and blocks common
Python socket audit events. It returns pytest's real exit code. It does not
install dependencies, start services or alter GitHub workflows. It is not an
OS sandbox and cannot guarantee isolation from arbitrary native/subprocess
code. Do not run untrusted source. For the focused and full runs, failures
must be recorded rather than silently suppressed.

MySQL-specific transaction and named-lock tests require a separate disposable
MySQL instance, isolated Redis and fake provider credentials. SQLite is not
evidence for production concurrency. Do not use production DATABASE_URL or
Redis, production sessions or real provider keys for integration testing.
Browser rendering and fault simulation are separate later phases.

No gates are activated. No runtime code or database migrations are changed.
