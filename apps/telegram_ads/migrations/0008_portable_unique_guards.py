from django.db import migrations, models


def preflight(apps, schema_editor):
    alias = schema_editor.connection.alias
    def check(model, condition, fields, key):
        groups = (apps.get_model("telegram_ads", model).objects.using(alias).filter(condition)
                  .order_by().values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1))
        if groups.exists():
            raise RuntimeError("Duplicate groups block portable uniqueness: " + key + ". No data was deleted.")
    check("RelatedAccountRequest", ~models.Q(remote_account_id=""), ["main_account_id", "remote_account_id"], "related_account_binding")
    check("AccountAssetOperation", models.Q(state__in=["executing", "uncertain"]), ["account_id"], "open_asset_operation")
    check("TelegramAdsConnection", ~models.Q(remote_account_id=""), ["remote_account_id"], "connection_account")
    check("TelegramAdsConnection", ~models.Q(token_fingerprint=""), ["token_fingerprint"], "connection_fingerprint")
    check("TelegramAdsConnection", models.Q(is_default=True), ["customer_id"], "default_connection")


class Migration(migrations.Migration):
    dependencies = [("telegram_ads", "0007_targetchannelcatalogentry")]
    operations = [
        migrations.RunPython(preflight, migrations.RunPython.noop),
        migrations.AddField(model_name="relatedaccountrequest", name="remote_binding_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_account_id=""), then=models.F("remote_account_id")), default=models.Value(None), output_field=models.CharField(max_length=256)), output_field=models.CharField(max_length=256), db_persist=True, null=True)),
        migrations.AddField(model_name="accountassetoperation", name="open_account_guard", field=models.GeneratedField(expression=models.Case(models.When(state__in=["executing", "uncertain"], then=models.F("account_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)),
        migrations.AddField(model_name="telegramadsconnection", name="remote_account_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_account_id=""), then=models.F("remote_account_id")), default=models.Value(None), output_field=models.CharField(max_length=256)), output_field=models.CharField(max_length=256), db_persist=True, null=True)),
        migrations.AddField(model_name="telegramadsconnection", name="fingerprint_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(token_fingerprint=""), then=models.F("token_fingerprint")), default=models.Value(None), output_field=models.CharField(max_length=64)), output_field=models.CharField(max_length=64), db_persist=True, null=True)),
        migrations.AddField(model_name="telegramadsconnection", name="default_customer_guard", field=models.GeneratedField(expression=models.Case(models.When(is_default=True, then=models.F("customer_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)),
        migrations.AddConstraint(model_name="relatedaccountrequest", constraint=models.UniqueConstraint(fields=["main_account_id", "remote_binding_guard"], name="uq_related_account_binding_guard")),
        migrations.AddConstraint(model_name="accountassetoperation", constraint=models.UniqueConstraint(fields=["open_account_guard"], name="uq_open_asset_operation_guard")),
        migrations.AddConstraint(model_name="telegramadsconnection", constraint=models.UniqueConstraint(fields=["remote_account_guard"], name="uq_connection_account_guard")),
        migrations.AddConstraint(model_name="telegramadsconnection", constraint=models.UniqueConstraint(fields=["fingerprint_guard"], name="uq_connection_fingerprint_guard")),
        migrations.AddConstraint(model_name="telegramadsconnection", constraint=models.UniqueConstraint(fields=["default_customer_guard"], name="uq_default_connection_guard")),
        migrations.RemoveConstraint(model_name="relatedaccountrequest", name="unique_related_account_binding"),
        migrations.RemoveConstraint(model_name="accountassetoperation", name="one_unresolved_asset_operation"),
        migrations.RemoveConstraint(model_name="telegramadsconnection", name="unique_telegram_remote_account_binding"),
        migrations.RemoveConstraint(model_name="telegramadsconnection", name="unique_telegram_token_fingerprint"),
        migrations.RemoveConstraint(model_name="telegramadsconnection", name="unique_default_telegram_connection_per_customer"),
    ]
