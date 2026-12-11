# Autonomous Operations 5.0 — Phase 02

New customer requests disclose automatic processing alongside existing consent to transfer business information to Telegram. Only requests with this consent and the active gate enter the automation lane. Existing requests are not backfilled. Registration alone is not proof of phone ownership: the existing SmsContact OTP enrollment must match the user's saved mobile. This is phone verification, not full legal business identity verification. Unverified customers can use the existing mobile settings and resume the same consented request without re-entering details.

Auto provisioning checks existing Telegram create/write gates, documented current commercial authorization, active non-suspended customer, verified contact, validated business form, exact request fingerprint, no previous managed connection or remote activity, verified central TON account, and positive rolling 24-hour creation cap. No manager impersonation. The durable write marker is committed before create. No account-create retry after that marker, even if the worker crashes before sending; the cap conservatively counts attempts. The provider receipt ID is persisted before subsequent reads. Known IDs can be recovered with at most five read-only checks at least five minutes apart, verifying central identity, child identity and title, and linking only the matching account through the existing connector. Missing/contradictory receipt requires human review; no title-only discovery. Recovery does not reactivate disconnected accounts or override unrelated connections. No funding, wallet changes, advertising submission or re-routing of existing campaigns.

Every 120 seconds the task processes up to one receipt and one new request, soft 180s/hard 240s. A claim older than 30 minutes is fenced, pre-write goes to review, post-write goes uncertain. A request older than 30 minutes is not auto-created. Recovery may finish after create gate disabled because it performs only reads and a local link. Existing manual paths remain available; running automation blocks manual execution/rejection. No automatic cleanup of legacy ambiguous account requests.

Defaults (keep off until isolated tests and explicitly authorized live test):
    GRAMADS_AUTO_ACCOUNT_ENABLED=False
    GRAMADS_AUTO_ACCOUNT_DAILY_MAX=0

Production setup: back up, pull, check, migration drift, migrate, collectstatic, setup_beat --dry-run, setup_beat, restart web/worker/beat.
    python manage.py autonomous_account_status
    python manage.py gramads_release_audit
    python manage.py gramads_health --local

Test with isolated database and mocked providers:
    python -m pytest -q tests/test_related_account.py tests/test_auto_account_provisioning.py

No GitHub Actions or visibility changes; no new external services. No claim of verified actual API capacity until staging/live tests.
