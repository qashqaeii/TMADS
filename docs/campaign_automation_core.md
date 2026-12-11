# Phase 06.01 — Automation Core Engine

Monitoring is opt-in at two levels: GRAMADS_CAMPAIGN_MONITORING_ENABLED (default false) and the individual rule (default disabled).
The owner-checked configure_rule service is the write boundary for rule configuration.
There is no live executor, no Telegram API call, no wallet adjustment, and no increase-budget permission in this phase.

Supported rules are lifetime CTR below threshold (minimum impressions), TON remaining at or below threshold, and no actions after minimum clicks (explicit action type required).
Unknown, invalid, future or >15-minute-old detail observations are skipped.
Ambiguous account/ad identity, open remote operations, financial locks, inactive/hidden campaigns and suspended customers are skipped.
Beat runs a bounded local evaluation every minute; a rule is due no sooner than five minutes after its last evaluation.
The per-rule interval is an eligibility threshold, not a scheduling guarantee.

Campaign row locks serialize rule edits/evaluation with campaign synchronization. An unconditional unique constraint on (campaign, kind) works on MySQL.
History records outcome/reason transitions with a configuration revision and evidence; the latest observation is stored on the rule.
No rules are pre-created. User-facing rule builder, alert delivery, scheduling, action execution, and strategy presets are subsequent phases.

Deployment:
- Run Django checks and migration drift check, apply campaigns.0011 before restarting web/worker/beat.
- Run tests/test_campaign_automation_core.py.
- Use python manage.py campaign_monitoring_status to inspect local totals.
- Leave the global gate off until the owner-facing configuration interface and operational verification are ready.
