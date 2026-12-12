# Phase 13.1 — Production quality audit

Baseline: c8964fe4efaa9f0e215ebf5b18b772d3af57647f, 2026-12-12.
Inventory: 985 blobs, 500 Python files, 132 Python test modules under tests/.
This is a targeted source/CI/production-log audit, not a line-by-line review
or penetration test of every file. No live provider writes or server changes.

## Verified evidence

- MySQL CI run 48942084910, job 150529208976: 987 passed, 39 failed, 1 skipped.
  Phase 11 job 150522590694: 980 passed, 39 failed, 1 skipped. The failed
  node-ID sets are identical; seven Phase 12 tests passed.
- Browser run 48942084925, job 150529208956: 51 passed, 11 failed.
- Operator log 2026-12-12 06:34 UTC: local release audit no duplicate groups,
  missing unique indexes, cross-owner flags, wallet/payment flags or schedule
  drift. Redis queue ready=0; 20 of 21 observed jobs successful; fresh
  maintenance snapshot; hourly budget alerts unobserved at 1172 seconds.
  Treasury balance 1.65348, reserve 0.5, free 1.15348 TON, no shortfall.
  These are point-in-time reports, not certification. Automation remains gated.

## Findings and remediation register

| ID | Priority | Finding / evidence | Disposition |
|---|---|---|---|
| QA-01 | P1 | maintenance._incidents used fixed 900s for unobserved hourly tasks | Fix: max(900, interval+300), expose threshold; regression tests |
| QA-02 | P1 | Zarinpal verify releases payment row during HTTP, finalizer formerly checked status/reference but not original amount/owner/key/order binding | Recheck binding under lock; mismatched reference receipt not successful; tests |
| QA-03 | P1 | treasury_cache clamps future timestamps to zero age | Reject future timestamps; tests |
| QA-04 | P0 rollout blocker | Treasury named lock is session-scoped; external/manual central spending and provider eventual consistency not controlled by it | Phase 13.4 concurrent MySQL and provider-stub fault tests; verify all write call sites |
| QA-05 | P0 rollout blocker | Worker crash between external side effect and local commit; existing claims/reconciliation guard many paths but coverage not proved | Phase 13.4/13.6 fault injection around funding/create/increase/settlement |
| QA-06 | P1 | Webhook resets PROCESSING after 5 min without a durable owner token on final save; stale worker may overlap | Phase 13.2/13.6 design fenced claims; verify handlers' idempotency before changing replay |
| QA-07 | P1 | Customer-owned submission test mock claim lacks direct_job_id kwarg; production path now uses that argument | Phase 13.2 restore explicit contract test; cover real claim and no wallet/order writes |
| QA-08 | P1 | Webhook test reads previously fetched ORM object after task updates another instance | Phase 13.2 re-read DB and assert delivery, duplicate replay, secret rejection; do not weaken semantics |
| QA-09 | P1 | Browser customer responsive sweep width 476 vs allowed 322 | Phase 13.3 inspect trace/screenshot and fix overflow, not skip test |
| QA-10 | P1 | Browser reduced-motion and glass filtering expectations fail | Phase 13.3 verify actual computed styles and accessibility |
| QA-11 | P2 | Old Atlas/signature CSS selectors, counts and default queue statuses differ from current templates | Phase 13.2/13.3 verify functional contracts, replace obsolete assertions only with equivalent stronger ones |
| QA-12 | P1 | No confirmed backup restore rehearsal; backup script exists with InnoDB and checksum safeguards | Phase 13.6 restore isolated DB and validate ledger, permissions, RPO/RTO |
| QA-13 | P1 | Dashboard aggregates multiple queries per GET; no measured production p95 / query plan | Phase 13.5 benchmark realistic data, indexes, MySQL EXPLAIN and memory |
| QA-14 | P1 | Latest-task markers can conflate overlapping executions; cache loss cannot prove job history | Phase 13.6 test overlap, cache outages; do not use telemetry as financial authorization |
| QA-15 | P1 | Optional independent systemd probe not confirmed installed; no external incident delivery | Phase 13.6 validate runtime bind paths, permissions and independent outage visibility |
| QA-16 | P1 | Phase 12 groups can overlap; some deep links intentionally open broader attention queues | Phase 13.3 verify counts, target filters and accessible semantics |

## Existing safeguards inspected

Wallet service: row locking, positive amount and idempotency binding; release
checks outstanding order reservation. Zibal: bounded claims, token-fenced
finalization, authenticated gateway verification, atomic ledger/invoice and
status. Funding: durable get_or_create with unique keys, destination/amount
validation, no retry of uncertain transfers. Refund and cancellation: atomic
campaign/order/wallet locking and reservation checks. Submission: durable
claim before remote write and reconciliation on ambiguous response. Manager
views: active platform-manager gate. Webhook: secret, request size, update-ID
dedupe and atomic claim. Systemd worker: restart-on-failure, concurrency=1
in checked-in service file, memory limit. Actual server configuration may differ.

## Browser failure inventory

Customer and ops responsive route sweeps; Atlas final polish; sidebar V2;
workspace finishing layer; glass/reduced motion; management overview old
selectors; campaign, remote, related account, funding status/filter contracts.
A test that references an obsolete selector is not evidence that the replacement
is visually correct. Preserve real interaction and financial controls.

## Required sequence

13.2: remediate failing Django tests by root cause (39 baseline failures).
13.3: remediate browser suite (11 baseline failures), verify 320/375/768/desktop
and keyboard/reduced motion. 13.4: concurrency, ownership, monetary fault tests.
13.5: performance measurement and optimization. 13.6: outage and restore drill.
13.7: explicit staged opt-in only after prior evidence; 13.8 final certification.

No activation, migration, new API or financial retry is introduced by this audit.
CI for the audit commit must pass its new regressions; historical failures
remain blockers. Recheck maintenance_status --probe after deploy; cached report
may reflect the prior version until the next cycle. No manual task replay needed.

## Phase 13.2 independent validation decision

At operator request, GitHub Actions failure status is not the remediation target.
See docs/isolated_quality_validation.md for the offline regression workflow.
QA-07 and QA-08 test source contracts are strengthened; execution remains to
be verified independently. QA-06 and financial rollout blockers remain open.

## Phase 13.4 financial/security stress preparation

See docs/financial_security_stress.md. Strict topup amount parsing and sandbox
callback ownership strengthened. Added actual MySQL concurrent session tests
and offline funding fault injection; not executed in this authoring session.
QA-04 and QA-05 remain rollout blockers pending independent MySQL execution
and provider consistency / crash-boundary tests. No gates enabled.
