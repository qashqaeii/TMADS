# Autonomous Operations 5.0 — Phase 07

The existing order settlement remains active and is now bounded to one candidate
per 300-second tick, up to five attempts with increasing delays (10, 30, 120,
360 minutes before successive attempts). A durable next-at timestamp survives
worker loss. An exhausted or stale order stays visible; no order is silently
cancelled. Both awaiting-Telegram and reconciliation campaigns with a linked ad
are candidates, but only exact claim, create receipt, quote, wallet reserve and
allocation history can settle. For managed accounts require a completed funding
receipt for that precise order and live account identity. Legacy null-connection
order settlement retains its old evidence path. No receipt implies no settlement.

New transfer task: every 180s, one uncertain main-to-related transfer older than
30 minutes with a recorded transaction ID, maximum five attempts. Confirm same
central account, exact provider transaction ID, amount, currency, source and
destination. A previously durable matching completed receipt can supply missing
endpoints in a subsequent status response, never override contradictory fields.
Unknown status, duplicate ID, missing source, mismatched identity or exhausted
attempts require review. Manager-triggered reconciliation uses the same strict
checks. Legacy receipts with inadequate binding are not force-confirmed.
No remote mutation, no replay. The automatic transfer gate is off by default.

Failed transfer: only a confirmed failure with explicit matching direction and
endpoints, no earlier successful receipt, matching signed managed-increase
request and durable funding_possible barrier without ad-write evidence can
release that operation's exact unused reserve. Check one original reservation,
owner, amount, absence of other operation ledger entries and wallet snapshot.
Release, operation closure, transfer outcome and audit commit atomically.
Otherwise keep the reserve and mark failed_review. Failed order transfers are
not automatically refunded. No bank refunds or generic ledger balance repair.

Historical acquisition report: financial_reconciliation_status --campaign UUID
lists verified historic order and increase cost lots with separate principal, fee
and released buffer; missing/legacy evidence is counted as unresolved. It is not
a current remaining-cost calculation. No assumed FIFO or current TON/IRR rate.
Automatic conversion of unused campaign/child-account credit to IRR remains
blocked until consumption provenance, purchase-lot allocation, refund terms and
verified related-to-main transfer are established. This is a deliberate scope
limit, not a completed refund feature.

New config: GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED=False.
New migration finance.0009, one new periodic task and expiry for existing
settlement task. No new paid API, dependencies or GitHub Actions change.
Manager financial center and funding queue show review counts; system health
and alerts report remaining exceptions. Use:
    python manage.py financial_reconciliation_status
    python manage.py financial_reconciliation_status --campaign UUID
Offline tests on a disposable database:
    python -m pytest -q tests/test_financial_recovery.py tests/test_funding_reconciliation.py tests/test_allocation_settlement.py tests/test_automatic_budget.py
No claim of provider schema compatibility or concurrency certification until
verified on staging. The existing manual settlement command/path remains.
