# Autonomous Operations 5.0 — Phase 05: Direct Account Self-Service

For a campaign already prepared in the existing wizard with a connected customer-owned
account, the owner confirms the exact native-currency budget and current terms on
campaign detail. Signed confirmation expires after 15 minutes and binds the campaign,
content, targeting, account identity, token fingerprint, budget and policy version.
No new advertising order, wallet debit, reserve, funding transfer or central-account
fallback. Existing account connection and standard pause/resume/CPM/title controls remain.
Budget modification and other advanced operations are not expanded in this phase.

New direct job is durable and one per campaign. The owner can explicitly retry a
pre-write failure; no automatic replay after the committed write marker. Policy
warnings/unknowns and nonstandard destinations (website, mini-app, media, scheduling)
are excluded from this initial lane; resolve the issue or create a corrected draft.
The Worker checks one job per minute, 30-minute queue/claim limit, hard task limit
360 seconds. Existing policy and catalog checks, account-native balance and currency,
identity and exact token are checked before create. The same customer-token client
is used for the final account read and create; no guarantee of external balance
remaining unchanged between requests. An ambiguous outcome is fenced for review.
No automatic recovery of ambiguous remote IDs or force-link. A gate-off legacy
operator path is retained for old direct campaigns without a direct job; gate-on
requires explicit customer authorization, never staff impersonation.

Set GRAMADS_DIRECT_SELF_SERVICE_ENABLED=False (default) until isolated tests and
authorized live trial pass. Existing TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED and both
live write gates must also be enabled. No automatic sending of older prepared
campaigns. Run migration, setup_beat, restart web/worker/beat and check
python manage.py direct_submission_status. No GitHub Actions changes.
Offline tests: python -m pytest -q tests/test_direct_submission.py tests/test_telegram_ads_connections.py tests/test_submission_safety.py
