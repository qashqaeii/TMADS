# GramAds Atlas — UI/UX redesign

Phase 1: authenticated shell and shared tokens. Preserve the existing brand, Persian RTL, URL/role gates, mobile drawer, glyph-only icon contract and all provider/finance logic. A quiet ink sidebar, clear navigation groups, lighter canvas and white utility bar replace the visual noise. No external dependencies.

Next phases: dashboard composition; campaigns and studio; accounts and financial journeys; operations; public/auth. Each phase must preserve real data, existing controls and error states. Verify at 375/768/1440px, keyboard and reduced motion. Do not claim visual verification until browser runs are inspected. Keep live writes disabled during QA.

Phase 2: dashboard rebuilt with an editorial masthead, clearer metric section, balanced chart/wallet layout, improved empty state, and responsive compact cards. Existing live panels, data availability indicators, campaign links and financial values retained. No fabricated metrics.

Phase 3: campaign inventory and guided studio. Search and filters, sorting, columns, mobile cards, stepper, draft revision, preview, provider gates and original form names retained. Browser run 46264357198 caught a shared radius mismatch (15px contract vs 16px); restored the 15px shared token rather than weakening the test. Browser and backend verification for the new HEAD remain required.

Phase 4: campaign dossier, six analysis tabs, metric grid, charts, intraday report, remote-operation request forms and budget review. Keep chart IDs, range bindings, ownership, POST actions, missing values and financial wording intact. Prior HEAD browser sweep 46264691248 passed all 5 tests; backend 46264691234 recorded 618 passed, 2 failures from exact shell class assertion in operator login. Restore original class attribute and use data-ga-atlas-shell for scope instead of changing existing tests. New HEAD verification pending.

Phase 4 browser regression: add actual seeded draft detail and studio navigation at 375/768/1440px. Assert tab switching, selected states, no document overflow and capture analytics/studio screenshots. This uses disposable seeded data and GET navigation only; no real ad or payment mutation.

Phase 6: account centre, personal connection, managed account request, asset library and account-scoped ad list. Shared sub-navigation makes the connection screen discoverable from the sidebar. Preserve server feature gates, token password field, CSRF, ownership, existing forms and destructive consent. First-page ad pagination retains selected connection_id. Asset library describes its existing related-account requirement rather than implying BYOA asset support. Responsive sweep includes connection and account-ad routes. No provider calls or financial writes performed during this change.

Phase 7: finance centre, wallet overview, topup, transaction ledger, invoice list/detail, refund requests and payment handoff/result. Shared internal navigation on finance pages, clearer reserved/available amounts and list counts, no new topup shortcut on handoff/result, and explicit wallet-credit refund semantics. Existing nonce, CSRF, gateway URL, result states, recheck and financial services unchanged. Prior phase backend 626 passed (46265924740), browser succeeded (46265924704). New HEAD verification pending.

Phase 7 browser regression: test preset selection, Persian numeric formatting, updated total, deselection on manual input and seeded invoice detail at 375/768/1440px. Never submit the topup form; no payment provider calls. Capture checkout and invoice views in the existing CI workflow.

Phase 8: profile and avatar dialog, login security, SMS enrollment/preferences, notification inbox, support queue/create/conversation. Shared personal navigation and consistent Persian microcopy. SMS contact status is based on verified SmsContact, not merely user.mobile. Preserve password form, avatar controls, all CSRF/POST operations, notification semantics, OTP gates and support ownership. No live SMS, bot link creation, or support submission performed by this change. Prior phase verified 631 pytest and 7 browser tests. New HEAD verification pending.

Phase 8 browser regression: open and close avatar dialog with Escape, navigate seeded support conversation, inspect reply form and document overflow at 375/768/1440px. No profile mutation, message submission or OTP request. Capture profile and conversation screenshots in disposable CI.

The avatar dialog heading was intentionally rewritten in the formal Atlas microcopy. Update the old exact-copy test to assert the new heading and its accessible ID; retain every avatar choice, default, save, and ownership assertion.

Phase 9A: command centre overview and grouped operator sidebar, decision queues before central treasury, direct links to funding and central credentials. Preserve IRR liabilities, permissions and provider operations. Prior phase 637 pytest and 8 browser tests passed. New HEAD verification pending.

Phase 9B: apply Atlas scope and section-specific navigation to the 13 operations subpages (campaign queue/review, remote operations, funding, refunds, related accounts, report, API credentials, rates, SMS, API health, release and audit). Keep all existing form names, state guards, table and filter structure, status labels and confirmation actions. No live provider or financial mutation.

Phase 9C: correct the read-only funding list 'all' filter (previously reset to uncertain) and expose pagination already provided by the view. Test manager access, customer denial and section navigation. Browser sweep now includes funding and credential pages at all viewport sizes. No changes to transfer execution, reconciliation or financial services.

Phase 10A: public experience unified by a dedicated Atlas public stylesheet (public namespace only; auth unaffected). Home introduces truthful two-account pathways and a responsive HTML dashboard schematic without invented metrics; retains existing hero artwork and editorial anchors. Footer adds contextual CTA and consistent navigation. FAQ clarifies conditional BYOA availability. Prior phase 645 backend and 8 browser tests passed. No live campaign/payment operations.

Phase 10B: add 12 Django public scope/SEO-shell regression cases and browser sweep of all 11 public routes at 375/768/1440px. Check home account cards, educational CPM calculation, FAQ no-result and reset, document width, footer and single H1. Capture existing artwork plus HTML preview in CI; no real signups or orders.

Phase 11A: Atlas access on login, registration and four password-recovery screens. Existing illustrations and password visibility behavior retained; replace fixed-height desktop clipping with natural height and scroll when needed, restore visible input guidance and matching Django help IDs, unify compact header/footer and show recovery steps. Recovery remains email-only; explicitly inform users without registered email to use support. Registration explains the subsequent workspace path without changing auto-login or redirects. No auth policy, credential processing, OTP, password validation or email delivery changes. No real registration/reset performed.

Phase 11B: six Django route regression cases for the Atlas auth shell, visible Django help IDs and recovery state; Playwright checks password visibility, registration guidance, submit reachability at four viewport sizes (including short desktop), invalid reset link and no document overflow. No real credentials submitted or reset messages sent. Prior phase verified 657 pytest and 9 Playwright (46268259961 / 46268259997). New HEAD verification pending.
