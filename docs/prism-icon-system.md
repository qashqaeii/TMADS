# GramAds Prism — three-tone icon system

The 144-symbol SVG sprite in static/img/icons/prism/sprite.svg retains the approved Prism 4.0 geometry with only three color roles: midnight, brand blue, and ice. It is rendered inline by the Django gramads_prism template library so inherited CSS variables work in light and dark contexts without JS or remote requests.

Existing template includes remain stable: atlas_nav_glyph for sidebar navigation, gramads_workspace_icon for workspace, lucide_icon for shared surfaces, and ai_icon for assistant features. Semantic names are mapped centrally; controls and status glyphs retain their existing compact fallback and semantic colors. The official Gram currency mark is unchanged. Unknown names continue to use the legacy renderer.

For new semantic icons use the existing include with the canonical Prism name and a suitable size. Keep actionable icon-only buttons labelled and avoid adding icon background tiles.

Regression: pytest tests/test_prism_icons.py tests/test_atlas_ui.py tests/test_workspace_design.py tests/test_dashboard_composition.py
