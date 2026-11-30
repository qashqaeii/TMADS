# Glasswave surface artwork

Seven original WebP artworks, in addition to the existing workspace canvas.
All are local decorative assets. No remote calls, animation, dependencies,
or markup changes are required.

| Asset | Placement |
| --- | --- |
| glass-header.webp | Shared page headers, dashboard, campaign inventory |
| glass-kpi.webp | Leading dashboard and campaign KPI only |
| glass-analytics.webp | Dashboard chart header, never the chart canvas |
| glass-wallet.webp | Dashboard balance and finance balance feature |
| glass-profile.webp | Compact account identity |
| glass-operations.webp | Operator overview lead |
| glass-feature.webp | Primary account connection choice and help feature |

The dark and light scrims deliberately limit artwork intensity behind text.
Ordinary KPI cards, forms, table rows and chart plotting surfaces stay plain.
Mobile uses static backgrounds; forced-color mode disables surface imagery.
All seven optimized assets total 19,824 bytes. The pre-existing main
canvas is unchanged.

Regression: pytest tests/test_workspace_refined.py.
Browser QA: dashboard empty/populated, campaign list and detail, wallet,
profile, account connection, support, operator overview, and mobile widths.
