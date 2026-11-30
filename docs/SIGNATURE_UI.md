# GramAds Signature UI — phases 1–3

- Retain original Glasswave WebP canvas, with 82–89% light scrim on desktop and 88–94% on mobile.
- Shared page headers use a two-line copy layout; keep existing actions and live rate hooks.
- Policy guide uses a compact light header; topic/FAQ/reference summary moves into its own strip. Policy text, accordion and navigation remain unchanged.
- Dashboard and campaign portfolio KPI cards use the same three-row anatomy. Missing data is explicitly distinguished from zero, including missing spend.
- Preserve existing routes, permission checks, filters and chart bindings. No new images or dependencies.
- Next phase: card/panel structure, tables and filters, controls, per-page and operator polish, responsive and browser QA.

Regression: pytest tests/test_workspace_refined.py tests/test_atlas_ui.py
