# Autonomous Operations 5.0 — Phase 03

Customer-confirmed immediate cancellation is limited to paid wallet-funded orders
in pending review or ready for submission, with exactly one order, intact full
reservation, consistent ownership, no linked advertisement (even an empty placeholder),
no past submission-state transition or create API evidence, no funding transfer,
no active payment and no contradictory ledger or refund record. An existing OPEN
refund can be completed; reviewed/rejected requests stay with the operator.
A cancellation is not a bank refund and does not contact Telegram or a payment gateway.

The campaign is locked before the auto-submission job, order, wallet and refund.
Both normal submission and autonomous submission claim the campaign lock before
entering SUBMITTING. An eligible cancellation closes the job and sets campaign
and order CANCELLED in the same transaction as the ledger release, refund receipt,
audit and notification. A replay returns the existing receipt only with matching
ledger evidence. The existing per-order refund-release key is reused across paths.
Manual and internal-rejection refund paths also enforce remote-history and reservation
checks. Unsafe orders need independent reconciliation, not manual force-release.

A new POST-only owner-scoped endpoint is accessible from the campaign detail and
refund page. The expected amount must match the current order. No data is deleted.
Eligibility displayed on GET is advisory; authoritative checks run under locks.
The first 30 recent candidates are checked on the refund page; other eligible orders
can be cancelled from campaign detail. No migration, periodic job, paid API or CI change.

Default: GRAMADS_AUTO_CANCEL_ENABLED=False.
Run in an isolated test database with mocked external APIs:
    python -m pytest -q tests/test_order_cancellation.py tests/test_refunds.py tests/test_internal_rejection_refunds.py
Verify the concurrent submission/cancellation case on MySQL staging before enabling.
Then explicitly set GRAMADS_AUTO_CANCEL_ENABLED=True in the production environment,
restart web, and verify the customer workflow. No old order is cancelled automatically.
