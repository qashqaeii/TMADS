# Phase 13.4 — Financial and security stress testing

Baseline c82f317cd4496b70f2ddaf509718e4ed4958aab7.
Production report 2026-12-12 06:58 UTC: Django check clean, 21 successful
API events and 0 failed, wallet/payment flags 0, default queue 0,
maintenance fresh with zero incidents, hourly budget job unobserved,
treasury 1.65348 TON, reserve 0.5, free 1.15348. This is a snapshot only.

## Changes
Strict whole-toman parsing rejects signs, decimal points, mixed separators,
letters and excessively long input instead of silently changing the amount.
Sandbox payment callback verifies ownership, active/non-suspended customer,
gateway and redirected state under the existing lock. Real payment callback
remains session-independent and unchanged.

## Independent tests
tests/test_financial_stress.py adds seven MySQL races with 6–8 separate
connections: duplicate credit, independent credits, competing reserves,
competing releases, payment completion, cancellation and funding claim.
Assertions cover exact balances, one receipt/invoice, no negative or duplicate
spend, provider invocation count. Lock timeouts and unexpected DB exceptions
fail tests. Four simulated funding faults (timeout, destination mismatch,
amount mismatch, follow-up read failure) must leave uncertain and prohibit
replay. Foreign funding binding, invoice read and cancellation tests check
tenant separation. tests/test_payment_integrity.py adds strict amount and
fake callback ownership tests. SQLite skips only MySQL-specific cases.

Use a separate disposable development machine/database, not production.
For offline subset with sanitized environment:
    python scripts/run_isolated_quality.py

For actual races use an isolated MySQL 8 instance, a dedicated QA user with
rights to create/drop ONLY a uniquely named test database, local cache, memory
broker, synthetic data and fake payment gateway; ensure no .env or real tokens.
Explicitly point DATABASE_URL at that instance and confirm no production
credentials or mounts. Run from a clean test checkout:
    python -m pytest tests/test_financial_stress.py tests/test_treasury_protection.py tests/test_payment_integrity.py -ra --tb=short
Require seven new race tests and existing treasury named-lock cases to run
without skipping. Repeat on the same isolated host and retain real results.
No test invocation against live servers or real providers.

## Residual risk / acceptance blockers
- MySQL session lock serializes cooperating writers only; loss of session,
  external/manual spending and stale provider balance after a completed debit
  need additional failure simulation. Do not equate lock acquisition with
  external exactly-once semantics.
- Durable funding claim protects retries when committed before I/O. Verify
  every caller and crash boundary; never wrap external mutations inside an
  outer rollbackable transaction. Current tests do not simulate process death.
- Receipt uniqueness across unrelated funding rows and provider balance
  consistency require further contract validation; do not infer from synthetic
  response. Webhook stale-worker fencing also remains open.
- No production gate change, no migration, no new API. GitHub Actions status
  not used as acceptance criterion per operator. Actual independent MySQL
  runs and real browser validation remain outstanding. Not a security
  certification or a complete penetration test.
