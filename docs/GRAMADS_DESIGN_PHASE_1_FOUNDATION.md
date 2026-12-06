# GramAds phase 1 — design foundation

Status: initial token migration implemented; browser and full cascade acceptance pending.

## Ownership
- `static/css/gramads-design-tokens.css` is the canonical semantic token source (61 distinct tokens).
- `templates/base.html` loads it before all existing CSS.
- `ui-foundation.css` and `gramads-workspace-next.css` consume canonical tokens via compatibility aliases.
- Existing Atlas and GW aliases in the authenticated workspace remain intact. Other legacy bundles are not yet fully migrated; do not remove them until their consumers are audited.
- Keep the existing locally hosted Vazirmatn 400/700 font faces. Do not introduce external font services.
- Brand blue #2563eb, neutral canvas #f8fafc, surface #fff, ink #0f172a, muted #526174. Use semantic status colors and keep decorative color restrained.
- Shell dimensions and layer tokens are available for phase 2; chart tokens for phase 5. CSS media queries retain literal breakpoints because custom properties cannot be used directly in standard media-query conditions.

## Verification performed
Remote source readback: 61 token names, zero unresolved canonical references across the four inspected files, canonical stylesheet before app.css, existing campaign seven-column desktop tab rule preserved.
Calculated WCAG contrast ratios: brand/white 5.17, muted/white 6.32, success/soft 5.21, danger/soft 5.91, warning/soft 6.84, control border/white 3.16.

## Remaining acceptance
Full cascade ownership audit, browser-computed styles on public/auth/customer/operations pages, keyboard focus and actual rendered contrast, Django checks, regression tests and responsive visual verification. Token contrast alone does not establish WCAG conformance. No runtime tests were executed in this connector-only implementation.

## Migration policy
Preserve URL names, form fields, JS/HTMX hooks, business logic and financial behavior. Migrate by component ownership rather than appending another global override. Phase 2 must preserve the existing tab overflow behavior and verify shell widths and navigation across 360, 768 and 1440px.
