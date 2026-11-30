# GramAds Signature UI — phases 1–3

- Retain original Glasswave WebP canvas, with 82–89% light scrim on desktop and 88–94% on mobile.
- Shared page headers use a two-line copy layout; keep existing actions and live rate hooks.
- Policy guide uses a compact light header; topic/FAQ/reference summary moves into its own strip. Policy text, accordion and navigation remain unchanged.
- Dashboard and campaign portfolio KPI cards use the same three-row anatomy. Missing data is explicitly distinguished from zero, including missing spend.
- Preserve existing routes, permission checks, filters and chart bindings. No new images or dependencies.
- Next phase: card/panel structure, tables and filters, controls, per-page and operator polish, responsive and browser QA.

Regression: pytest tests/test_workspace_refined.py tests/test_atlas_ui.py


## Phases 4–5 — panels and inventory

- Standard panel header/body/footer density, border and restrained elevation; instructional and empty states get distinct treatment, not data cells.
- Account path cards show actual connection readiness. Unavailable personal connection is not promoted; managed account remains subject to approval.
- Refund request preserves server guard, required inputs and the non-bank-refund notice; compact process timeline and accessible missing-orders note.
- Support retains one primary ticket-create action, existing ticket links, and help resources.
- Campaign inventory retains GET query, sort, pagination, advanced columns, localStorage preference, row actions, mobile cards, and chart binding. Visible filter labels and active-result feedback are added. No changes to filtering/authorization backend.
- Finance and audience data tables use native semantic markup, local scrolling and focus treatment. No image behind numeric data.
- Shared CSS affects authenticated customer and operator panels; dedicated operator redesign remains phase 8.
- Run tests/test_workspace_refined.py, tests/test_campaign_list_ui.py and tests/test_atlas_ui.py; browser QA at 375/768/1440px remains required.


## Phase 6 — forms, navigation and dialogs

- Shared authenticated field and button sizes, explicit keyboard focus, disabled/read-only/error treatment, RTL-aware password toggle and reduced-motion/forced-color rules.
- Navigation remains native page links with aria-current; existing application keyboard tabs retain their handlers.
- Profile shows readable avatar labels, restores the original radio selection on cancellation, and returns focus to the trigger. Existing POST/CSRF and avatar choices are unchanged.
- Wallet top-up exposes an accessible inline amount error and clears it when corrected; payment nonce, amount normalization, minimum and submit guard remain unchanged.
- Support labels required fields while retaining max lengths and sensitive-data warning.
- Confirmation dialog remains native and preserves existing action tone, cancel default, and guarded resubmission.
- No new dependencies or assets. Full browser QA is still required; run workspace, payment and Atlas regression suites.


## Phase 7 — customer page composition

- Dashboard recent campaigns, activity, quick links and chart/wallet alignment.
- Campaign detail and studio: compact identity, action and tab rails, studio heading and stepper copy. Existing submission, targeting and chart hooks retained.
- Remote management and intraday reports: distinct sections, native tables and removal of repeated report actions.
- Accounts: managed status artwork, connected-account cards, resource library and SMS status/verification.
- Notification inbox: compact header and explicit unread label.
- Finance: history, receipt and payment surfaces; existing state handling and payment backend unchanged.
- Support conversation and policy reading: message readability, keyboard access and compact content.
- Existing profile, campaign inventory, refunds and top-up keep prior phase improvements. No new asset or dependency. Browser QA remains required.
