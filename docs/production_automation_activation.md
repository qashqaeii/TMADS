# Phase 13.7 — Minimal production activation

Operator scope: finish production without new features. Baseline 07dccbe;
2026-12-12 10:19 UTC direct probe healthy, all 21 monitored tasks OK,
default queue empty, integrity audit clean, all four units enabled and
running, Apache syntax OK and six public HTTPS GETs returned 200.
CLI live Telegram write/submission gates already on; new autonomous gates
off, limits zero. Backup/restore and independent financial race evidence
not supplied. CLI configuration is not proof of live process settings.

## First activation: limited maintenance only

Keep existing live Telegram flags unchanged. Enable only
GRAMADS_AUTONOMOUS_MAINTENANCE_ENABLED=true after a fresh healthy probe.
Keep GRAMADS_MAINTENANCE_SESSION_CLEANUP_ENABLED=false.
The existing 180-second task can enqueue a missed read-only treasury
refresh or a missed previously verified web-session refresh, subject to
local safety checks, freshness conditions and 15-minute cooldown.
It does not restart services, create ads, credit wallets, transfer money,
or replay financial tasks. No new schedule or dependency.

Operator on the host:
1. Pull this documentation-only revision. Check release and confirm no
   in-flight remote or financial work before a graceful worker restart.
2. In the existing private .env, change only the maintenance flag to true,
   ensure cleanup false. Preserve permissions, ownership and all other
   flags. Do not share the file or its values other than boolean flags.
   Check unit environment/overrides for conflicting values locally.
3. Run Django check and verify CLI flags. Restart only gramads-worker
   gracefully (no kill, no Redis flush, no task purge). Beat schedule is
   unchanged; web does not need a restart for worker behavior. Its
   settings-based UI may still reflect the old value until its next normal
   restart. Do not restart an active financial worker merely for this change.
4. After the normal periodic cycle, run maintenance_status (cached report)
   and maintenance_status --probe, verify cached enabled=true, cleanup=false,
   fresh/healthy, no unexpected actions, and release audit clean.
   A CLI probe alone does not verify worker activation.
5. Rollback: set only the maintenance flag false in the same private file,
   gracefully restart worker when safe; verify the next cached report.
   Already queued read-only refreshes may finish; do not purge the broker.

## Deferred gates

Keep automatic submission, account provisioning, cancellation, payment
recovery, direct self-service, all automatic budget variants, financial
reconciliation, rejection recovery, treasury protection and smart auto-pause
unchanged/off. Keep monetary limits at zero. Customer-owned/asset gates also
remain unchanged. These gates have different dependencies and may affect real
money, external state or available manual purchase capacity. Treasury protection
is a preventive control but requires independent MySQL lock/coverage tests and
operator acceptance of admission blocking before activation. Do not enable it
merely because the last snapshot was healthy.

Backup and isolated restore, independent monetary safety evidence and
appropriate provider evidence are required before monetary automation. This
is an intentional deferred rollout, not full autonomous operation. No live
activation performed from the repository. Existing manual operations and
scheduled monitoring remain available. Final lockdown can record a stable
manual/limited-maintenance release, with deferred gates explicitly documented,
rather than forcing them on to meet a phase number.
