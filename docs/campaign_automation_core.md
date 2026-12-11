# Phase 06.01 — Automation Core Engine

Phase 06.01 originally used two opt-in levels. See simplified product direction below for the current defaults.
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
- For the original core-only rollout, leave the gate off until the owner-facing interface is available.


## Simplified product direction (06.02–06.04)
The campaign overview now has one inline setting: off, suggestions, or automatic management. No separate navigation or rule builder.
Local monitoring defaults on at the server level, but every campaign defaults off. Explicit environment settings still override this default.
Suggestions and in-app alerts use three fixed conservative presets. Performance suggestions open the existing advisor; budget suggestions open existing budget management. The advisor remains user-triggered.
GRAMADS_SMART_AUTO_PAUSE_ENABLED defaults false. With that gate enabled, explicit owner consent permits at most one queued pause per consent revision when 100 additional clicks relative to the verified baseline have produced no additional recorded action. Fresh synchronized and live remote evidence are required; no auto-resume, CPM or budget mutation is permitted. If the user changes modes, unclaimed queued pauses are revoked. Already transmitted actions may complete and are reconciled using the existing operation engine.
No paid AI or wallet calls are added. Time-window pacing, CPM optimization and text editing are not automatic in this release.
