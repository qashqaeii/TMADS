# GramAds Workspace Refined

Scope: authenticated customer and operator workspace. The public marketing pages remain unchanged. Preserve all existing routes, permissions, forms, data attributes, chart bindings, payment operations, and the Prism icon system.

- Shared headers use a compact white surface, consistent typography, and one prominent page action. The redundant topbar create CTA is hidden on desktop dashboard and campaign inventory only.
- Dashboard and campaign KPI values distinguish missing data from zero; no fabricated trend chart is shown.
- Profile becomes a compact white identity card. Existing avatar and password forms and state hooks are unchanged.
- Account connection paths expose the correct availability state before navigating to the connection panel.
- Shared cards, tabs, tables, filters, operator and mobile layouts use a consistent density. Document scrolling and table overflow remain available.

The stylesheet loads after Atlas final and before the global icon reset. It is scoped to the authenticated application shell. Run the existing Atlas, workspace, dashboard and campaign regression tests plus tests/test_workspace_refined.py. Browser QA should cover 360, 390, 768, 1280 and 1440px widths, an empty and populated dashboard, campaign filters, profile avatar modal, account connect enabled/disabled, finance and operator screens.
