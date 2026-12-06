# GramAds design system: phase 0 inventory

Baseline: `819e35d` (main). Scope: public, authentication, customer workspace, and operations; health and Telegram endpoints are listed to distinguish technical routes from screens. This is a source inventory, not browser acceptance.

Inventory: 122 Django HTML templates, 47 first-party stylesheets, 27 first-party script paths.

## Findings and migration boundaries

- `templates/base.html` sets Persian RTL and loads 22 explicit stylesheet links before/around page and workspace blocks. Executive, Foundation, Atlas, Refined, icon and workspace bundles coexist. CSS cascade and page-scoped selectors must be evaluated before removal; another global override is not the final architecture.
- The latest commit adds an authenticated workspace stylesheet via the shell and restructures its navigation hooks. Preserve working campaign overflow behavior as the early regression baseline.
- Preserve template URL names, DOM hooks for Alpine/HTMX, form names and POST actions while replacing shared presentation. Start with tokens and then move existing styles by concern. Do not mix payment/Telegram side effects into visual tests.
- Keep public, auth, customer and operations shells distinct where workflows differ. Share brand/focus/spacing primitives but scope application-specific layout to its own shell.
- Phase 1 gate: token cascade ownership, contrast and focus regression. Phase 2+ gate: check representative routes across 360, 768 and 1440 px, keyboard navigation, and test fixtures with fake integrations before removing compatibility layers.

## Recent commits

```text
819e35d feat(ui): unify authenticated workspace design and eliminate campaign tab overflow
2a67982 refactor(ui): reorganize campaign workbench around performance and compact details
c576c4d feat(campaigns): redesign campaign detail as compact management workspace
fde0c71 fix(telegram-ads): validate web session before persisting refresh
14ed670 test(telegram-ads): align discovery tests with database-backed suite fixture
dd6d1b2 feat(telegram-ads): persist and refresh authorized web discovery session
4aab47a refactor(ui): compact campaign header and align detail tab layouts
1b361d1 refactor(ui): refine campaign detail layout, empty states and financial presentation
```

## Base stylesheet order

1. `css/app.css`
2. `css/design-executive.css`
3. `css/ui-foundation.css`
4. `css/ui-layout.css`
5. `css/ui-dashboard.css`
6. `css/ui-campaigns.css`
7. `css/ui-studio.css`
8. `css/ui-workspace.css`
9. `css/ui-account.css`
10. `css/ui-public.css`
11. `css/gramads-brand.css`
12. `css/gramads-workspace-system.css`
13. `css/gramads-workspace-pages.css`
14. `css/gramads-workspace-composition.css`
15. `css/gramads-workspace-background.css`
16. `css/gramads-sidebar.css`
17. `css/ga-live-loader.css`
18. `css/gramads-ui-polish.css`
19. `css/gramads-atlas.css`
20. `css/gramads-atlas-final.css`
21. `css/gramads-workspace-refined.css`
22. `css/gramads-icon-system.css`

## Application shell style hooks

- `css/gramads-ops-premium.css`
- `css/gramads-workspace-next.css`

## Routes (static URL definitions)

### `apps/accounts/urls.py`

- `path("register/", views.register_view, name="register")`
- `path("login/", views.login_view, name="login")`
- `path("logout/", views.logout_view, name="logout")`
- `path("telegram-connections/", customer_telegram_connections, name="telegram_connection")`
- `path("advertiser-account/", customer_related_account, name="related_account")`
- `path("advertiser-account/ads/", related_account_ads, name="related_ads")`
- `path("advertiser-assets/", customer_assets, name="advertiser_assets")`
- `path("advertiser-assets/audiences/update/", customer_audience_update, name="audience_update")`
- `path("advertiser-assets/audiences/delete/", customer_audience_delete, name="audience_delete")`
- `path("advertiser-assets/audiences/reset/", customer_audience_reset, name="audience_reset")`
- `path("advertiser-assets/pixel-events/manage/", customer_pixel_event_manage, name="pixel_event_manage")`
- `path("profile/sms/", sms_views.mobile_settings, name="mobile_settings")`
- `path("profile/", views.profile_view, name="profile")`
- `path( "password-reset/", auth_views.PasswordResetView.as_view( template_name="accounts/password_reset.html", email_template_name="accounts/password_reset_email.txt", subject_template_name="accounts/password_reset_subject.txt", success_url=reverse_lazy("accounts:password_reset_done"), ), name="password_reset", )`
- `path( "password-reset/done/", auth_views.PasswordResetDoneView.as_view(template_name="accounts/password_reset_done.html"), name="password_reset_done", )`
- `path( "reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view( template_name="accounts/password_reset_confirm.html", success_url=reverse_lazy("accounts:password_reset_complete"), ), name="password_reset_confirm", )`
- `path( "reset/complete/", auth_views.PasswordResetCompleteView.as_view(template_name="accounts/password_reset_complete.html"), name="password_reset_complete", )`

### `apps/campaigns/urls.py`

- `path("", views.campaign_list, name="list")`
- `path("refresh-stats/", views.campaign_refresh_stats, name="refresh_stats")`
- `path("live-stats/", views.campaign_live_stats, name="live_stats")`
- `path("new/", views.campaign_wizard, name="wizard_new")`
- `path("<uuid:campaign_id>/", views.campaign_detail, name="detail")`
- `path("<uuid:campaign_id>/intraday/", intraday_views.campaign_intraday, name="intraday")`
- `path("<uuid:campaign_id>/manage/", remote_views.remote_management, name="remote_management")`
- `path("<uuid:campaign_id>/alerts/budget/", views.campaign_budget_alert_settings, name="budget_alert_settings")`
- `path("<uuid:campaign_id>/ai/plan/", ai_views.plan, name="ai_plan")`
- `path("<uuid:campaign_id>/ai/analysis/", ai_views.analysis, name="ai_analysis")`
- `path("<uuid:campaign_id>/ai/optimization/", ai_views.optimization, name="ai_optimization")`
- `path("<uuid:campaign_id>/ai/creative/", ai_views.creative, name="ai_creative")`
- `path("<uuid:campaign_id>/wizard/", views.campaign_wizard, name="wizard")`
- `path("<uuid:campaign_id>/website-photo/upload/", views.upload_website_photo_draft, name="upload_website_photo")`
- `path("<uuid:campaign_id>/ad-media/upload/", views.upload_ad_media_draft, name="upload_ad_media")`
- `path("<uuid:campaign_id>/delete/", views.campaign_delete, name="delete")`
- `path("<uuid:campaign_id>/duplicate/", views.campaign_duplicate, name="duplicate")`
- `path("<uuid:campaign_id>/creative/<uuid:creative_id>/media/", views.creative_media_download, name="creative_media")`
- `path("<uuid:campaign_id>/autosave/", views.campaign_autosave, name="autosave")`
- `path("<uuid:campaign_id>/policy-preview/", views.campaign_policy_preview, name="policy_preview")`
- `path("studio/catalog/countries/", views.studio_catalog_countries, name="catalog_countries")`
- `path("studio/catalog/languages/", views.studio_catalog_languages, name="catalog_languages")`
- `path("studio/catalog/topics/", views.studio_catalog_topics, name="catalog_topics")`
- `path("studio/catalog/locations/", views.studio_catalog_locations, name="catalog_locations")`
- `path("studio/catalog/resolve-bot/", views.studio_catalog_resolve_bot, name="catalog_resolve_bot")`
- `path("studio/catalog/resolve-channel/", views.studio_catalog_resolve_channel, name="catalog_resolve_channel")`
- `path("studio/bots/similar/", views.studio_bots_similar, name="bots_similar")`
- `path("studio/channels/similar/", views.studio_channels_similar, name="channels_similar")`
- `path("studio/preview/promote/", views.studio_promote_preview, name="promote_preview")`
- `path("<uuid:campaign_id>/export.csv", views.campaign_export_csv, name="export_csv")`

### `apps/core/urls.py`

- `path("", health_check, name="health")`

### `apps/dashboard/urls.py`

- `path("", views.home, name="home")`
- `path("live/gram-rate/", views.live_gram_rate, name="live_gram_rate")`
- `path("notifications/", views.notifications, name="notifications")`

### `apps/finance/urls.py`

- `path("wallet/", views.wallet_view, name="wallet")`
- `path("wallet/topup/", views.topup_view, name="topup")`
- `path("wallet/topup/<uuid:payment_id>/callback/", views.topup_callback, name="topup_callback")`
- `path("wallet/topup/<uuid:payment_id>/zibal/return/", zibal_views.zibal_callback, name="zibal_callback")`
- `path("wallet/topup/<uuid:payment_id>/start/", zibal_views.payment_start, name="payment_start")`
- `path("wallet/topup/<uuid:payment_id>/result/", zibal_views.payment_result, name="payment_result")`
- `path("wallet/topup/<uuid:payment_id>/recheck/", zibal_views.payment_recheck, name="payment_recheck")`
- `path("transactions/", views.transactions_view, name="transactions")`
- `path("invoices/", views.invoices_view, name="invoices")`
- `path("invoices/<uuid:invoice_id>/", views.invoice_detail, name="invoice_detail")`
- `path("refunds/", views.refunds_view, name="refunds")`

### `apps/operations/urls.py`

- `path("", views.overview, name="overview")`
- `path("remote-operations/", remote_operations, name="remote_operations")`
- `path("campaigns/", views.campaign_ops, name="campaigns")`
- `path("campaigns/<uuid:campaign_id>/", views.campaign_review, name="campaign_review")`
- `path("exchange-rates/", views.exchange_rates, name="exchange_rates")`
- `path("related-accounts/", ops_related_accounts, name="related_accounts")`
- `path("telegram-account/", account_reports.account_workspace, name="telegram_account")`
- `path("telegram-account/credentials/", platform_api_token, name="platform_api_token")`
- `path("sms/", sms_views.sms_workspace, name="sms")`
- `path("api-status/", views.api_status, name="api_status")`
- `path("release-readiness/", release_views.release_readiness, name="release_readiness")`
- `path("audit/", views.audit_logs, name="audit")`
- `path("refunds/", views.refunds_ops, name="refunds")`
- `path("funding-transfers/", funding_views.funding_transfers_ops, name="funding_transfers")`

### `apps/policies/urls.py`

- `path("ad-policies/", views.ad_policies, name="ad_policies")`

### `apps/public/urls.py`

- `path("robots.txt", seo.robots_txt, name="robots")`
- `path("sitemap.xml", seo.sitemap_xml, name="sitemap")`
- `path("", views.home, name="home")`
- `path("features/", views.features, name="features")`
- `path("how-it-works/", views.how_it_works, name="how_it_works")`
- `path("pricing/", views.pricing, name="pricing")`
- `path("faq/", views.faq, name="faq")`
- `path("contact/", views.contact, name="contact")`
- `path("about/", views.about, name="about")`
- `path("legal/terms/", views.terms, name="terms")`
- `path("legal/privacy/", views.privacy, name="privacy")`
- `path("legal/refund/", views.refund, name="refund")`
- `path("legal/content-policy/", views.content_policy, name="content_policy")`

### `apps/support/urls.py`

- `path("", views.ticket_list, name="list")`
- `path("new/", views.ticket_create, name="create")`
- `path("<uuid:ticket_id>/", views.ticket_detail, name="detail")`

### `apps/telegram_bot/urls.py`

- `path("webhook/", webhook.telegram_webhook, name="webhook")`
- `path("link-token/", link_views.create_link_token_view, name="create_link_token")`

### `config/urls.py`

- `path("admin/", admin.site.urls)`
- `path("health/", include("apps.core.urls"))`
- `path("", include("apps.public.urls"))`
- `path("accounts/", include("apps.accounts.urls"))`
- `path("app/", include("apps.dashboard.urls"))`
- `path("app/", include("apps.policies.urls"))`
- `path("campaigns/", include("apps.campaigns.urls"))`
- `path("finance/", include("apps.finance.urls"))`
- `path("support/", include("apps.support.urls"))`
- `path("ops/", include("apps.operations.urls"))`
- `path("telegram/", include("apps.telegram_bot.urls"))`

## Templates, inheritance and local styles

- `templates/accounts/advertiser_assets.html` → `app_shell.html`
- `templates/accounts/includes/atlas_account_nav.html`
- `templates/accounts/includes/atlas_personal_nav.html`
- `templates/accounts/login.html` → `public_base.html`
- `templates/accounts/mobile_settings.html` → `app_shell.html`
- `templates/accounts/password_reset.html` → `public_base.html`
- `templates/accounts/password_reset_complete.html` → `public_base.html`
- `templates/accounts/password_reset_confirm.html` → `public_base.html`
- `templates/accounts/password_reset_done.html` → `public_base.html`
- `templates/accounts/profile.html` → `app_shell.html` (1 dialog marker(s))
- `templates/accounts/register.html` → `public_base.html`
- `templates/accounts/related_account.html` → `app_shell.html`
- `templates/accounts/related_ads.html` → `app_shell.html`
- `templates/accounts/telegram_connections.html` → `app_shell.html`
- `templates/admin/base_site.html` → `admin/base.html`
- `templates/app_shell.html` → `base.html`: `css/gramads-ops-premium.css`, `css/gramads-workspace-next.css`
- `templates/base.html`: `css/app.css`, `css/design-executive.css`, `css/ui-foundation.css`, `css/ui-layout.css`, `css/ui-dashboard.css`, `css/ui-campaigns.css`, `css/ui-studio.css`, `css/ui-workspace.css`, `css/ui-account.css`, `css/ui-public.css`, `css/gramads-brand.css`, `css/gramads-workspace-system.css`, `css/gramads-workspace-pages.css`, `css/gramads-workspace-composition.css`, `css/gramads-workspace-background.css`, `css/gramads-sidebar.css`, `css/ga-live-loader.css`, `css/gramads-ui-polish.css`, `css/gramads-atlas.css`, `css/gramads-atlas-final.css`, `css/gramads-workspace-refined.css`, `css/gramads-icon-system.css` (1 dialog marker(s))
- `templates/campaigns/budget_proposal.html` → `app_shell.html`
- `templates/campaigns/detail.html` → `app_shell.html`: `css/campaign-detail-polish.css`, `css/ui-ai.css`, `css/campaign-cockpit.css`, `css/campaign-workbench.css`
- `templates/campaigns/includes/ai_analysis.html`
- `templates/campaigns/includes/ai_creative.html` (1 dialog marker(s))
- `templates/campaigns/includes/ai_optimization.html`
- `templates/campaigns/includes/ai_planner.html` (1 dialog marker(s))
- `templates/campaigns/includes/detail_preview.html`
- `templates/campaigns/includes/list_page_header.html`
- `templates/campaigns/includes/list_row_actions.html`
- `templates/campaigns/includes/performance_badges.html`
- `templates/campaigns/includes/performance_insights.html`
- `templates/campaigns/includes/policy_panel.html`
- `templates/campaigns/includes/schedule_grid.html` (1 dialog marker(s))
- `templates/campaigns/includes/studio_field_tip.html`
- `templates/campaigns/includes/studio_preview.html`
- `templates/campaigns/includes/targeting_board.html`
- `templates/campaigns/intraday.html` → `app_shell.html`
- `templates/campaigns/list.html` → `app_shell.html`: `css/gramads-campaign-clean.css`
- `templates/campaigns/remote_management.html` → `app_shell.html`
- `templates/campaigns/wizard.html` → `app_shell.html`: `css/ui-ai.css`, `css/campaign-studio-premium.css`, `css/campaign-studio-refinements.css`
- `templates/dashboard/home.html` → `app_shell.html`: `css/gramads-overview.css`
- `templates/dashboard/includes/activity_compact.html`
- `templates/dashboard/includes/overview_activity.html`
- `templates/dashboard/includes/overview_header.html`
- `templates/dashboard/includes/overview_metrics.html`
- `templates/dashboard/includes/overview_wallet.html`
- `templates/dashboard/notifications.html` → `app_shell.html`
- `templates/finance/includes/atlas_finance_nav.html`
- `templates/finance/includes/payment_rail.html`
- `templates/finance/invoice_detail.html` → `app_shell.html`: `css/ui-payment.css`
- `templates/finance/invoices.html` → `app_shell.html`
- `templates/finance/payment_result.html` → `app_shell.html`: `css/ui-payment.css`
- `templates/finance/payment_start.html` → `app_shell.html`: `css/ui-payment.css`
- `templates/finance/refunds.html` → `app_shell.html`
- `templates/finance/topup.html` → `app_shell.html`: `css/ui-payment.css`
- `templates/finance/transactions.html` → `app_shell.html`
- `templates/finance/wallet.html` → `app_shell.html`: `css/ui-payment.css`
- `templates/includes/ai_icon.html`
- `templates/includes/app_page_header.html`
- `templates/includes/atlas_nav_glyph.html`
- `templates/includes/atlas_recovery_steps.html`
- `templates/includes/auth_field.html`
- `templates/includes/auth_orbit.html`
- `templates/includes/brand_full.html`
- `templates/includes/brand_inline.html`
- `templates/includes/brand_mark.html`
- `templates/includes/campaign_actions_menu.html`
- `templates/includes/campaign_budget_band.html`
- `templates/includes/campaign_delete_form.html`
- `templates/includes/campaign_lifecycle.html`
- `templates/includes/campaign_metrics_strip.html`
- `templates/includes/chart_empty_dash.html`
- `templates/includes/chart_range.html`
- `templates/includes/charts_exec_scripts.html`
- `templates/includes/dash_header.html`
- `templates/includes/dash_home_hero.html`
- `templates/includes/dash_home_kpi.html`
- `templates/includes/dashboard_performance_strip.html`
- `templates/includes/enamad_footer.html`
- `templates/includes/ga_live_boot.html`
- `templates/includes/gram_icon.html`
- `templates/includes/gramads_workspace_icon.html`
- `templates/includes/kpi_exec_card.html`
- `templates/includes/kpi_icon.html`
- `templates/includes/kpi_luxe.html`
- `templates/includes/legal_blocks.html`
- `templates/includes/live_gram_rate_chip.html`
- `templates/includes/lucide_icon.html`
- `templates/includes/metric_strip.html`
- `templates/includes/nav_icon.html`
- `templates/includes/portfolio_metric_strip.html`
- `templates/includes/public_hero.html`
- `templates/includes/rate_strip.html`
- `templates/includes/seo_meta.html`
- `templates/includes/ton_amount.html`
- `templates/includes/user_avatar.html`
- `templates/includes/wallet_module_compact.html`
- `templates/operations/api_status.html` → `app_shell.html`
- `templates/operations/audit_logs.html` → `app_shell.html`
- `templates/operations/campaign_review.html` → `app_shell.html`
- `templates/operations/campaigns.html` → `app_shell.html`
- `templates/operations/exchange_rates.html` → `app_shell.html`
- `templates/operations/funding_transfers.html` → `app_shell.html`
- `templates/operations/includes/atlas_ops_nav.html`
- `templates/operations/overview.html` → `app_shell.html`
- `templates/operations/platform_api_token.html` → `app_shell.html`
- `templates/operations/refunds.html` → `app_shell.html`
- `templates/operations/related_accounts.html` → `app_shell.html`
- `templates/operations/release_readiness.html` → `app_shell.html`
- `templates/operations/remote_operations.html` → `app_shell.html`
- `templates/operations/sms.html` → `app_shell.html`: `css/ui-sms.css`
- `templates/operations/telegram_account.html` → `app_shell.html`
- `templates/policies/ad_policies.html` → `app_shell.html`
- `templates/public/about.html` → `public_base.html`
- `templates/public/contact.html` → `public_base.html`
- `templates/public/faq.html` → `public_base.html`
- `templates/public/features.html` → `public_base.html`
- `templates/public/home.html` → `public_base.html`
- `templates/public/how_it_works.html` → `public_base.html`
- `templates/public/legal_page.html` → `public_base.html`
- `templates/public/pricing.html` → `public_base.html`
- `templates/public_base.html` → `base.html`: `css/public-premium.css`, `css/public-studio.css`, `css/auth-orbit.css`, `css/landing-orbit.css`, `css/features-orbit.css`, `css/pricing-orbit.css`, `css/workflow-orbit.css`, `css/faq-orbit.css`, `css/about-orbit.css`, `css/contact-orbit.css`, `css/legal-orbit.css`, `css/gramads-atlas-public.css`, `css/gramads-atlas-auth.css` (1 dialog marker(s))
- `templates/support/create.html` → `app_shell.html`
- `templates/support/detail.html` → `app_shell.html`
- `templates/support/list.html` → `app_shell.html`

## Stylesheets

- `static/css/about-orbit.css`
- `static/css/app.css`
- `static/css/auth-orbit.css`
- `static/css/campaign-cockpit.css`
- `static/css/campaign-detail-polish.css`
- `static/css/campaign-studio-premium.css`
- `static/css/campaign-studio-refinements.css`
- `static/css/campaign-workbench.css`
- `static/css/contact-orbit.css`
- `static/css/design-executive.css`
- `static/css/faq-orbit.css`
- `static/css/features-orbit.css`
- `static/css/ga-live-loader.css`
- `static/css/gramads-atlas-auth.css`
- `static/css/gramads-atlas-final.css`
- `static/css/gramads-atlas-public.css`
- `static/css/gramads-atlas.css`
- `static/css/gramads-brand.css`
- `static/css/gramads-campaign-clean.css`
- `static/css/gramads-icon-system.css`
- `static/css/gramads-ops-premium.css`
- `static/css/gramads-overview.css`
- `static/css/gramads-sidebar.css`
- `static/css/gramads-ui-polish.css`
- `static/css/gramads-workspace-background.css`
- `static/css/gramads-workspace-composition.css`
- `static/css/gramads-workspace-next.css`
- `static/css/gramads-workspace-pages.css`
- `static/css/gramads-workspace-refined.css`
- `static/css/gramads-workspace-system.css`
- `static/css/landing-orbit.css`
- `static/css/legal-orbit.css`
- `static/css/pricing-orbit.css`
- `static/css/public-premium.css`
- `static/css/public-studio.css`
- `static/css/ui-account.css`
- `static/css/ui-ai.css`
- `static/css/ui-campaigns.css`
- `static/css/ui-dashboard.css`
- `static/css/ui-foundation.css`
- `static/css/ui-layout.css`
- `static/css/ui-payment.css`
- `static/css/ui-public.css`
- `static/css/ui-sms.css`
- `static/css/ui-studio.css`
- `static/css/ui-workspace.css`
- `static/css/workflow-orbit.css`

## Scripts

- `static/js/about-orbit.js`
- `static/js/ad-studio.js`
- `static/js/auth-orbit.js`
- `static/js/budget-hero-tip.js`
- `static/js/contact-orbit.js`
- `static/js/faq-orbit.js`
- `static/js/features-orbit.js`
- `static/js/ga-live-panels.js`
- `static/js/gramads-keyboard-tabs.js`
- `static/js/landing-orbit.js`
- `static/js/legal-orbit.js`
- `static/js/lucide-mount.js`
- `static/js/motion.js`
- `static/js/navigation.js`
- `static/js/pricing-orbit.js`
- `static/js/public-premium.js`
- `static/js/studio-emoji.js`
- `static/js/studio-jalali-picker.js`
- `static/js/targeting-board.js`
- `static/js/tmads-charts.js`
- `static/js/tmads-tooltips.js`
- `static/js/ui-ai.js`
- `static/js/ui-auth.js`
- `static/js/ui-finance.js`
- `static/js/ui-foundation.js`
- `static/js/ui-studio.js`
- `static/js/workflow-orbit.js`

## Verification status

Static inventory reflects tracked files and named route declarations. Runtime rendering, auth requirements, mobile layout, accessibility, and end-to-end flows must be verified with the corresponding migration phase.
