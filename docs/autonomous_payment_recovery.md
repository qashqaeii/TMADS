# Autonomous Operations 5.0 — Phase 04: payment recovery

Scope: Zibal wallet top-ups in REDIRECTED state, without an order, with original
stored track ID and integer IRR amount. No new gateway request, bank refund,
campaign payment, new charge or customer action is initiated. Existing Zarinpal
and fake flows are unchanged. The gate is OFF by default.

The existing callback, owner recheck and explicit reconcile_zibal command call
the same verification service as the Worker. A five-minute database lease with a
unique token prevents concurrent verification under normal operation; stale
leases may be reclaimed and late results are fenced. The provider call is outside
DB locks. Only authenticated adapter evidence (100 or 201 with required proof,
matching track, exact IRR amount, valid bank reference) permits settlement.
The original atomic wallet deposit/invoice/notification service and unique ledger
key remain authoritative. Contradictory local evidence stays in review. Successful
verification and settlement are committed together; if invoice creation fails,
nothing is credited and a later verification can recover. No raw gateway body or
merchant secret is recorded.

Worker: one payment every 120 seconds, soft 45s/hard 60s; first eligible five
minutes after creation, recent seven days only; max six automatic attempts with
increasing delay (5, 20, 60, 240, 720 minutes). The final attempt is counted before
HTTP, including interrupted attempts. An unconfirmed payment is not marked
permanently failed. Automatic attempts stop for mismatched receipts or local
data, or exhausted budget. Customers can explicitly recheck original payment;
older redirected payments remain available for explicit reconciliation, not
silently cancelled. Unconfirmed exhausted payments are counted separately from
critical mismatches. The manager financial center lists exceptions and IDs; no
force-credit action. There is no guarantee of instant recovery under worker load.

Deploy after backup and isolated tests:
    python manage.py check
    python manage.py makemigrations --check --dry-run
    python manage.py migrate
    python manage.py collectstatic --noinput
    python manage.py setup_beat
    python manage.py payment_recovery_status
    python manage.py gramads_release_audit

Keep GRAMADS_PAYMENT_RECOVERY_ENABLED=False until isolated testing, then enable
explicitly with the existing production Zibal merchant and restart web/worker/beat.
A successful report is not a real-gateway test. Test using a disposable DB:
    python -m pytest -q tests/test_zibal_flow.py tests/test_zibal_gateway.py tests/test_payment_integrity.py tests/test_payment_recovery.py

No GitHub Actions changes, no new dependencies or paid API.
