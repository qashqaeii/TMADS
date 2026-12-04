"""Preserve partial uniqueness on MySQL using nullable generated columns.

MySQL ignores Django conditional unique constraints. Keep the existing model
state for validation and other backends; enforce equivalent keys in MySQL.
"""
from django.db import migrations

# table, original constraint name, generated column, SQL type, expression, key prefix
KEYS = [
    ("finance_payment", "unique_payment_gateway_reference", "ga_u_reference", "varchar(128)", "NULLIF(provider_reference, '')", ("gateway",)),
    ("campaigns_telegramadvertisement", "unique_legacy_remote_ad_id_when_set", "ga_u_legacy_ad", "varchar(64)", "CASE WHEN remote_account_id = '' THEN NULLIF(remote_ad_id, '') END", ()),
    ("campaigns_telegramadvertisement", "unique_remote_ad_per_account", "ga_u_scoped_ad", "varchar(64)", "CASE WHEN remote_account_id <> '' THEN NULLIF(remote_ad_id, '') END", ("remote_account_id",)),
    ("campaigns_remoteadoperation", "unique_open_remote_ad_operation", "ga_u_open_ad", "char(32)", "CASE WHEN status IN ('pending','executing','uncertain') THEN advertisement_id END", ()),
    ("notifications_notification", "one_notification_per_customer_event", "ga_u_event", "varchar(160)", "NULLIF(event_key, '')", ("customer_id",)),
    ("telegram_ads_relatedaccountrequest", "unique_related_account_binding", "ga_u_related", "varchar(256)", "NULLIF(remote_account_id, '')", ("main_account_id",)),
    ("telegram_ads_accountassetoperation", "one_unresolved_asset_operation", "ga_u_asset", "char(32)", "CASE WHEN state IN ('executing','uncertain') THEN account_id END", ()),
    ("telegram_ads_telegramadsconnection", "unique_telegram_remote_account_binding", "ga_u_remote", "varchar(256)", "NULLIF(remote_account_id, '')", ()),
    ("telegram_ads_telegramadsconnection", "unique_telegram_token_fingerprint", "ga_u_token", "varchar(64)", "NULLIF(token_fingerprint, '')", ()),
    ("telegram_ads_telegramadsconnection", "unique_default_telegram_connection_per_customer", "ga_u_default", "char(32)", "CASE WHEN is_default THEN customer_id END", ()),
    ("telegram_bot_telegramuserlink", "unique_active_telegram_user_link", "ga_u_active_user", "bigint", "CASE WHEN is_active THEN telegram_user_id END", ()),
    ("telegram_bot_telegramstafflink", "unique_active_telegram_staff_link", "ga_u_active_staff", "bigint", "CASE WHEN is_active THEN telegram_user_id END", ()),
]


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    q = schema_editor.quote_name
    for table, index, col, kind, expression, prefix in KEYS:
        # Resume safely after a non-transactional MySQL DDL failure.
        with schema_editor.connection.cursor() as cursor:
            existing = schema_editor.connection.introspection.get_constraints(cursor, table)
        if index in existing:
            if not existing[index]["unique"]:
                raise RuntimeError(f"Expected unique index {index}")
            continue
        columns = ", ".join(q(c) for c in (*prefix, col))
        schema_editor.execute(
            f"ALTER TABLE {q(table)} ADD COLUMN {q(col)} {kind} "
            f"GENERATED ALWAYS AS ({expression}) STORED, "
            f"ADD UNIQUE INDEX {q(index)} ({columns})"
        )


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "mysql":
        return
    q = schema_editor.quote_name
    for table, index, col, *_ in reversed(KEYS):
        schema_editor.execute(f"ALTER TABLE {q(table)} DROP INDEX {q(index)}, DROP COLUMN {q(col)}")


class Migration(migrations.Migration):
    atomic = False
    dependencies = [
        ("core", "0001_initial"),
        ("finance", "0006_account_funding_transfer"),
        ("campaigns", "0008_telegram_connection_and_account_budget"),
        ("notifications", "0003_sms"),
        ("telegram_ads", "0006_telegramadsplatformcredential"),
        ("telegram_bot", "0001_initial"),
    ]
    operations = [migrations.RunPython(forwards, backwards)]
