# Autonomous Operations 5.0 — Phase 01

The newly paid managed campaign checkout creates one durable queue job in the same database transaction (only while enabled and the checkout includes the disclosed automatic-submission consent). The scheduled task checks one job per tick, every 60 seconds, with a 12 minute hard limit; queued jobs older than 30 minutes and interrupted claims older than 30 minutes go to review. Existing paid orders are not backfilled. Direct customer-owned submission, media, websites, mini-apps, schedules and ambiguous cases remain separate/manual paths in this release.

Requirements: positive per-order and rolling 24-hour approval caps in IRR (not toman), both existing live Telegram write gates, one current documented commercial authorization, one active policy version, current customer acceptance, a verified managed TON child account, exact paid snapshot and reservation, no previous remote activity, valid simple Telegram destination and user confirmations, strict checks with no warnings/unknowns/manual findings. Live destination verification and existing catalog/treasury checks occur before the durable submission claim. Rules are heuristic: Telegram remains the final reviewer.

System approval is an independent evidence record, not a human OpsPolicyReview or fabricated staff identity. The existing human path can approve a manual exception. System approval is recognized by subsequent authorized campaign services only when campaign state/evidence permits it. The existing submission, funding, receipt and settlement services remain authoritative. Ambiguous writes keep funds reserved and require reconciliation. No automatic rejection, refund or new payment. No repeated submission after a claim. Rolling cap conservatively counts approvals even if later deferred.

Deployment: use production settings, back up MySQL, run check/migration drift, migrate, collectstatic, setup_beat --dry-run and setup_beat, restart web/worker/beat. Do not enable the feature until local tests and an authorized staging/limited live test pass. Defaults:
    GRAMADS_AUTO_SUBMISSION_ENABLED=False
    GRAMADS_AUTO_SUBMISSION_MAX_IRR=0
    GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR=0
Set limits explicitly and restart web/worker/beat after configuration changes. Disabling the gate prevents new queued jobs and sends outstanding unclaimed jobs to manual review on processing; a previously transmitted operation cannot be revoked. A claim interrupted after a possible remote write is never replayed. Do not manually rearm ambiguous cases.

    python manage.py autonomous_campaign_status
    python manage.py gramads_release_audit
    python manage.py gramads_health --local

Manager campaign queue defaults to "Needs my attention" and excludes queued/running cases; all statuses remain accessible. Existing health/alerts show auto queue exceptions. Customer detail explains automatic processing or manual review; no new navigation.

Test with a disposable database and mocked providers. No CI workflow or repository visibility changes. Actual processing capacity depends on the shared Celery worker and API latency; no delivery SLA or full compliance guarantee.
