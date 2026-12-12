# Phase 13.3 — Browser and responsive quality audit

Baseline 07d157edea86f6b9c74829509734db4e124bb08b.
Scope: source review of the common authenticated shell, stylesheet cascade,
dashboard, campaign inventory, finance tables, account pages, command center,
drawer, confirmation and remote budget dialog. No GitHub Actions result used
as acceptance criteria, per operator request. No browser rendering was available
in this authoring session. No claim of measured visual pass or WCAG conformance.

## Source-level corrections

- Constrain flex/grid descendants and long financial numbers without hiding
  document overflow; retain independently scrolling tables and visible focus.
- Command center container queries use actual workspace width after the fixed
  sidebar, stack exceptions and engine state on narrow panels.
- Keep the budget dialog's body scrollable with a visible thin scrollbar,
  mobile touch targets, readable inputs and viewport-bound native dialogs.
- Synchronize every drawer trigger (top bar and dashboard bottom navigation);
  restore focus to the actual opener without page scroll. Preserve Alpine
  state, native dialog focus handling and existing business actions.
- Register keyboard-accessible table regions after HTMX replacement.
- Avoid content-panel backdrop filters that can trap fixed menus; respect
  reduced-motion and transparency preferences on shared overlays.
- Preserve existing styling, public pages, icon reset order, CSRF, forms and
  permission checks. No new frontend libraries or provider calls.

## Acceptance plan

Independent Playwright project responsive-audit: 37 routes x 6 widths,
plus three interaction/preference tests. It emits route/width and overflow
element metadata; it does not mask overflow with root overflow:hidden.
Run using disposable local seeded customer and manager on a local test server.
Review mobile 320/375, tablet 768, sidebar boundary 900/901, desktop 1440.
Also manually review populated lists, wizard stages, long names and amounts,
date picker, account/AI/budget dialogs, keyboard, iOS/Android browser behavior.
Actual browser test execution and visual sign-off remain open.

QA-09/10/16: source mitigations and regression coverage added; runtime
verification remains open. No production financial/automation gates altered.
