from django.db import migrations, models


def preflight(apps, schema_editor):
    alias = schema_editor.connection.alias
    def check(model, condition, fields, key):
        groups = (apps.get_model("campaigns", model).objects.using(alias).filter(condition)
                  .order_by().values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1))
        if groups.exists():
            raise RuntimeError("Duplicate groups block portable uniqueness: " + key + ". No data was deleted.")
    check("TelegramAdvertisement", ~models.Q(remote_ad_id=""), ["remote_account_id", "remote_ad_id"], "remote_ad_binding")
    check("RemoteAdOperation", models.Q(status__in=["pending", "executing", "uncertain"]), ["advertisement_id"], "open_ad_operation")


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0012_campaign_smart_management")]
    operations = [
        migrations.RunPython(preflight, migrations.RunPython.noop),
        migrations.AddField(model_name="telegramadvertisement", name="ad_id_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_ad_id=""), then=models.F("remote_ad_id")), default=models.Value(None), output_field=models.CharField(max_length=64)), output_field=models.CharField(max_length=64), db_persist=True, null=True)),
        migrations.AddField(model_name="remoteadoperation", name="open_ad_guard", field=models.GeneratedField(expression=models.Case(models.When(status__in=["pending", "executing", "uncertain"], then=models.F("advertisement_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)),
        migrations.AddConstraint(model_name="telegramadvertisement", constraint=models.UniqueConstraint(fields=["remote_account_id", "ad_id_guard"], name="uq_remote_ad_binding_guard")),
        migrations.AddConstraint(model_name="remoteadoperation", constraint=models.UniqueConstraint(fields=["open_ad_guard"], name="uq_open_ad_operation_guard")),
        migrations.RemoveConstraint(model_name="telegramadvertisement", name="unique_legacy_remote_ad_id_when_set"),
        migrations.RemoveConstraint(model_name="telegramadvertisement", name="unique_remote_ad_per_account"),
        migrations.RemoveConstraint(model_name="remoteadoperation", name="unique_open_remote_ad_operation"),
    ]
