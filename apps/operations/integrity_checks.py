"""Read-only duplicate audit using base fields, safe before or after guard migrations."""
from django.apps import apps
from django.db import models

RULES = (
    ("campaigns", "TelegramAdvertisement", "remote_ad_binding", ~models.Q(remote_ad_id=""), ["remote_account_id", "remote_ad_id"], "uq_remote_ad_binding_guard"),
    ("campaigns", "RemoteAdOperation", "open_ad_operation", models.Q(status__in=["pending", "executing", "uncertain"]), ["advertisement_id"], "uq_open_ad_operation_guard"),
    ("finance", "Payment", "payment_reference", ~models.Q(provider_reference=""), ["gateway", "provider_reference"], "uq_payment_reference_guard"),
    ("notifications", "Notification", "notification_event", ~models.Q(event_key=""), ["customer_id", "event_key"], "uq_notification_event_guard"),
    ("telegram_ads", "RelatedAccountRequest", "related_account_binding", ~models.Q(remote_account_id=""), ["main_account_id", "remote_account_id"], "uq_related_account_binding_guard"),
    ("telegram_ads", "AccountAssetOperation", "open_asset_operation", models.Q(state__in=["executing", "uncertain"]), ["account_id"], "uq_open_asset_operation_guard"),
    ("telegram_ads", "TelegramAdsConnection", "connection_account", ~models.Q(remote_account_id=""), ["remote_account_id"], "uq_connection_account_guard"),
    ("telegram_ads", "TelegramAdsConnection", "connection_fingerprint", ~models.Q(token_fingerprint=""), ["token_fingerprint"], "uq_connection_fingerprint_guard"),
    ("telegram_ads", "TelegramAdsConnection", "default_connection", models.Q(is_default=True), ["customer_id"], "uq_default_connection_guard"),
    ("telegram_bot", "TelegramUserLink", "active_bot_user", models.Q(is_active=True), ["telegram_user_id"], "uq_active_bot_user_guard"),
    ("telegram_bot", "TelegramStaffLink", "active_bot_staff", models.Q(is_active=True), ["telegram_user_id"], "uq_active_bot_staff_guard"),
)


def duplicate_groups(using="default"):
    result = {}
    for app, model, key, condition, fields, index in RULES:
        qs = apps.get_model(app, model).objects.using(using).filter(condition).order_by()
        result[key] = qs.values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1).count()
    return result


def missing_unique_indexes(using="default"):
    from django.db import connections
    db = connections[using]
    missing = []
    expected_columns = {
        "remote_ad_binding": ["remote_account_id", "ad_id_guard"],
        "open_ad_operation": ["open_ad_guard"],
        "payment_reference": ["gateway", "reference_guard"],
        "notification_event": ["customer_id", "event_guard"],
        "related_account_binding": ["main_account_id", "remote_binding_guard"],
        "open_asset_operation": ["open_account_guard"],
        "connection_account": ["remote_account_guard"],
        "connection_fingerprint": ["fingerprint_guard"],
        "default_connection": ["default_customer_guard"],
        "active_bot_user": ["active_user_guard"],
        "active_bot_staff": ["active_staff_guard"],
    }
    tables = {}
    with db.cursor() as cursor:
        for app, model, key, condition, fields, index in RULES:
            table = apps.get_model(app, model)._meta.db_table
            if table not in tables:
                tables[table] = db.introspection.get_constraints(cursor, table)
            info = tables[table].get(index, {})
            if not info.get("unique") or list(info.get("columns", [])) != expected_columns[key]:
                missing.append(key)
    return missing


def ownership_flags(using="default"):
    from apps.campaigns.models import Campaign
    from apps.finance.models import AdvertisingOrder, Payment, Invoice, RefundRequest, AccountFundingTransfer, WalletLedgerEntry
    from apps.telegram_ads.models import TelegramAdsConnection
    F, Q, Exists, OuterRef = models.F, models.Q, models.Exists, models.OuterRef
    orders = AdvertisingOrder.objects.using(using)
    campaigns = Campaign.objects.using(using)
    matching_campaign = campaigns.filter(pk=OuterRef("campaign_id"), customer_id=OuterRef("customer_id"))
    matching_order = orders.filter(pk=OuterRef("related_order_id"), customer_id=OuterRef("wallet__customer_id"))
    return {
        "campaign_project": campaigns.filter(project__isnull=False).exclude(project__customer_id=F("customer_id")).count(),
        "campaign_connection": campaigns.filter(telegram_connection__isnull=False).exclude(telegram_connection__customer_id=F("customer_id")).count(),
        "connection_related_owner": TelegramAdsConnection.objects.using(using).filter(related_account__isnull=False).exclude(related_account__customer_id=F("customer_id")).count(),
        "connection_related_id": TelegramAdsConnection.objects.using(using).filter(related_account__isnull=False).exclude(related_account__remote_account_id=F("remote_account_id")).count(),
        "order_campaign": orders.annotate(bound=Exists(matching_campaign)).filter(bound=False).count(),
        "payment_order": Payment.objects.using(using).filter(order__isnull=False).exclude(order__customer_id=F("customer_id")).count(),
        "invoice_payment": Invoice.objects.using(using).filter(payment__isnull=False).exclude(payment__customer_id=F("customer_id")).count(),
        "invoice_order": Invoice.objects.using(using).filter(order__isnull=False).exclude(order__customer_id=F("customer_id")).count(),
        "refund_order": RefundRequest.objects.using(using).exclude(order__customer_id=F("customer_id")).count(),
        "funding_order_owner": AccountFundingTransfer.objects.using(using).filter(order__isnull=False).exclude(connection__customer_id=F("order__customer_id")).count(),
        "funding_operation_owner": AccountFundingTransfer.objects.using(using).filter(operation__isnull=False).exclude(connection__customer_id=F("operation__advertisement__campaign__customer_id")).count(),
        "ledger_order": WalletLedgerEntry.objects.using(using).filter(related_order_id__isnull=False).annotate(bound=Exists(matching_order)).filter(bound=False).count(),
    }


def periodic_task_flags(using="default"):
    """Detect missing, disabled or duplicated known scheduled tasks."""
    from django.conf import settings
    from django_celery_beat.models import PeriodicTask
    from apps.core.beat_config import expiry_seconds
    rows = PeriodicTask.objects.using(using)
    missing, duplicate, disabled, drift = [], [], [], []
    for name, config in settings.CELERY_BEAT_SCHEDULE.items():
        task = config["task"]
        row = rows.filter(name=name, task=task).select_related("interval").first()
        if row is None:
            missing.append(name)
        else:
            if not row.enabled:
                disabled.append(name)
            expected = config.get("schedule")
            try:
                expires = expiry_seconds(config)
            except ValueError:
                drift.append(name)
            else:
                if (not isinstance(expected, (int, float)) or not row.interval
                        or row.interval.period != "seconds" or row.interval.every != expected
                        or row.expire_seconds != expires or row.expires is not None
                        or row.crontab_id or row.solar_id or row.clocked_id):
                    drift.append(name)
        if rows.filter(task=task, enabled=True).count() > 1:
            duplicate.append(name)
    return {"missing": missing, "disabled": disabled, "duplicate": duplicate, "schedule_drift": drift}
