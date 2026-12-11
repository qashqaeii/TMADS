from django.urls import path

from . import security_views, alert_views, support_views, financial_views, business_views, customer_views, views, account_reports, release_views, sms_views, funding_views, health_views
from apps.telegram_ads.related_views import ops_related_accounts
from apps.telegram_ads.platform_token_views import platform_api_token
from apps.campaigns.remote_views import remote_operations

app_name = "operations"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("security/", security_views.security_center, name="security_center"),
    path("alerts/", alert_views.alerts, name="alerts"),
    path("support/", support_views.inbox, name="support_inbox"),
    path("support/<uuid:ticket_id>/", support_views.conversation, name="support_detail"),
    path("financial-center/", financial_views.financial_center, name="financial_center"),
    path("business-analytics/", business_views.business_analytics, name="business_analytics"),
    path("customers/", customer_views.customer_directory, name="customers"),
    path("customers/<uuid:customer_id>/", customer_views.customer_detail, name="customer_detail"),
    path("remote-operations/", remote_operations, name="remote_operations"),
    path("campaigns/", views.campaign_ops, name="campaigns"),
    path("campaigns/<uuid:campaign_id>/", views.campaign_review, name="campaign_review"),
    path("exchange-rates/", views.exchange_rates, name="exchange_rates"),
    path("related-accounts/", ops_related_accounts, name="related_accounts"),
    path("telegram-account/", account_reports.account_workspace, name="telegram_account"),
    path("telegram-account/credentials/", platform_api_token, name="platform_api_token"),
    path("sms/", sms_views.sms_workspace, name="sms"),
    path("api-status/", views.api_status, name="api_status"),
    path("system-health/", health_views.system_health, name="system_health"),
    path("release-readiness/", release_views.release_readiness, name="release_readiness"),
    path("audit/", views.audit_logs, name="audit"),
    path("refunds/", views.refunds_ops, name="refunds"),
    path("funding-transfers/", funding_views.funding_transfers_ops, name="funding_transfers"),
]
