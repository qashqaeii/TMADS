# Phase 09 — shared workspace polish

This pass deliberately extends the existing workspace finishing layer and icon contract rather than creating another competing global stylesheet. The public site and specialised page layouts retain their identity.

- New smart management, advisor and system health surfaces use the shared card, typography, focus and spacing tokens.
- Sidebar scrolling remains available with a subtle visible scrollbar. Health has a direct management link.
- Mobile confirmation/experiment actions wrap and remain at least 44px tall. Native dialogs stay bounded to the viewport.
- Tab keyboard handling is delegated once, supports RTL, skips disabled/hidden/nested tabs, and preserves existing click handlers.
- A smart settings POST takes precedence over background GET; no mutation is cancelled by passive refresh. Inputs stay locked while saving, and the replaced panel restores feedback focus. Timeouts report uncertainty.
- Live campaign fragments skip hidden content and retain the last successful render.

Existing browser route sweep includes system health; targeted keyboard and drawer checks added. No DB/API/payment changes. Browser review is required before release; this is a shared integration polish, not verified manual QA of every screen.
