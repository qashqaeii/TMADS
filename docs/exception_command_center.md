# Phase 12 — Exception-Based Admin Dashboard

The existing /ops/ overview is replaced with an exception-first server-rendered
RTL dashboard. It is staff-only, GET-only and never cached at the HTTP layer.
No provider calls, configuration writes, task dispatch or automatic approvals.

- Reuse existing alert computations and share campaign/account/remote attention
  predicates with destination views. Non-empty categories are ranked critical,
  attention, review, then oldest first. Filters preserve global counts. Counts
  are category counts, not unique incidents or customers; domain categories can
  overlap, especially support and reconciliation.
- Retain payment, funding, direct submission, reconciliation, rejected-ad and
  infrastructure alerts. Older manual campaign and refund queues are elevated.
- Treasury uses the conservative local Phase 10 report. Missing or stale balance
  stays unknown; no live requests or invented values. The chart clips positive
  components to available width and displays deficits numerically.
- Health and maintenance freshness are independent. Missing reports are not healthy.
- Engine readiness is configuration-level, not authorization or proof of success.
  Existing gates remain unchanged. Budget has three distinct gates.
- Recent audit metadata only, no previous/new-state payloads. Existing resolution
  routes and permissions remain in force.

No migrations, paid dependencies or scheduled tasks. Deploy after checking CI
and review /ops/ as a manager on desktop and mobile. Historical CI failures must
be resolved before activating automation.
