from django.urls import path

from . import views, remote_views, intraday_views, ai_views, smart_views

app_name = "campaigns"

urlpatterns = [
    path("", views.campaign_list, name="list"),
    path("refresh-stats/", views.campaign_refresh_stats, name="refresh_stats"),
    path("live-stats/", views.campaign_live_stats, name="live_stats"),
    path("new/", views.campaign_wizard, name="wizard_new"),
    path("<uuid:campaign_id>/", views.campaign_detail, name="detail"),
    path("<uuid:campaign_id>/direct-submit/", views.campaign_direct_submit, name="direct_submit"),
    path("<uuid:campaign_id>/rejection-correct/", views.campaign_rejection_correct, name="rejection_correct"),
    path("<uuid:campaign_id>/intraday/", intraday_views.campaign_intraday, name="intraday"),
    path("<uuid:campaign_id>/manage/", remote_views.remote_management, name="remote_management"),
    path("<uuid:campaign_id>/smart-management/", smart_views.smart_management, name="smart_management"),
    path("<uuid:campaign_id>/live-snapshot/", views.campaign_live_snapshot, name="live_snapshot"),
    path("<uuid:campaign_id>/alerts/budget/", views.campaign_budget_alert_settings, name="budget_alert_settings"),
    path("<uuid:campaign_id>/ai/plan/", ai_views.plan, name="ai_plan"),
    path("<uuid:campaign_id>/ai/analysis/", ai_views.analysis, name="ai_analysis"),
    path("<uuid:campaign_id>/ai/optimization/", ai_views.optimization, name="ai_optimization"),
    path("<uuid:campaign_id>/ai/creative/", ai_views.creative, name="ai_creative"),
    path("<uuid:campaign_id>/wizard/", views.campaign_wizard, name="wizard"),
    path("<uuid:campaign_id>/website-photo/upload/", views.upload_website_photo_draft, name="upload_website_photo"),
    path("<uuid:campaign_id>/ad-media/upload/", views.upload_ad_media_draft, name="upload_ad_media"),
    path("<uuid:campaign_id>/delete/", views.campaign_delete, name="delete"),
    path("<uuid:campaign_id>/duplicate/", views.campaign_duplicate, name="duplicate"),
    path("<uuid:campaign_id>/creative/<uuid:creative_id>/media/", views.creative_media_download, name="creative_media"),
    path("<uuid:campaign_id>/autosave/", views.campaign_autosave, name="autosave"),
    path("<uuid:campaign_id>/policy-preview/", views.campaign_policy_preview, name="policy_preview"),
    path("studio/catalog/countries/", views.studio_catalog_countries, name="catalog_countries"),
    path("studio/catalog/languages/", views.studio_catalog_languages, name="catalog_languages"),
    path("studio/catalog/topics/", views.studio_catalog_topics, name="catalog_topics"),
    path("studio/catalog/locations/", views.studio_catalog_locations, name="catalog_locations"),
    path("studio/catalog/resolve-bot/", views.studio_catalog_resolve_bot, name="catalog_resolve_bot"),
    path("studio/catalog/resolve-channel/", views.studio_catalog_resolve_channel, name="catalog_resolve_channel"),
    path("studio/bots/similar/", views.studio_bots_similar, name="bots_similar"),
    path("studio/channels/similar/", views.studio_channels_similar, name="channels_similar"),
    path("studio/preview/promote/", views.studio_promote_preview, name="promote_preview"),
    path("<uuid:campaign_id>/export.csv", views.campaign_export_csv, name="export_csv"),
]
