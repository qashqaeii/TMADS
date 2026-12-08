# Workspace finishing pass

Scope: authenticated advertiser and operator shells only. Public UI, business logic, API, payment, campaign and live-panel contracts remain unchanged.

- Quiet canvas and gradient-only page headings; retain existing local SVG artwork on cards.
- Shared sidebar active/hover states, compact navigation without new headings or separators.
- Uniform card edges, semantic typography and KPI alignment without icon-width padding.
- More readable campaign inventory, filters and chart height; remove duplicate create CTA from the inventory toolbar.
- Consistent primary actions, visible keyboard focus, form states, local table overflow, mobile touch targets, dialog surfaces and reduced motion.
- Keep the glyph-only icon stylesheet last.

Verification: existing workspace browser workflow covers customer and operator routes from 320 to 1920 pixels. New regression checks cover background layers, primary CTA, KPI geometry and viewport overflow. Live deployment and visual review are separate from committing source changes.
