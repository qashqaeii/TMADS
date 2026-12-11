from django.db import migrations, models


def preflight(apps, schema_editor):
    alias = schema_editor.connection.alias
    def check(model, condition, fields, key):
        groups = (apps.get_model("telegram_bot", model).objects.using(alias).filter(condition)
                  .order_by().values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1))
        if groups.exists():
            raise RuntimeError("Duplicate groups block portable uniqueness: " + key + ". No data was deleted.")
    check("TelegramUserLink", models.Q(is_active=True), ["telegram_user_id"], "active_bot_user")
    check("TelegramStaffLink", models.Q(is_active=True), ["telegram_user_id"], "active_bot_staff")


class Migration(migrations.Migration):
    dependencies = [("telegram_bot", "0001_initial")]
    operations = [
        migrations.RunPython(preflight, migrations.RunPython.noop),
        migrations.AddField(model_name="telegramuserlink", name="active_user_guard", field=models.GeneratedField(expression=models.Case(models.When(is_active=True, then=models.F("telegram_user_id")), default=models.Value(None), output_field=models.BigIntegerField()), output_field=models.BigIntegerField(), db_persist=True, null=True)),
        migrations.AddField(model_name="telegramstafflink", name="active_staff_guard", field=models.GeneratedField(expression=models.Case(models.When(is_active=True, then=models.F("telegram_user_id")), default=models.Value(None), output_field=models.BigIntegerField()), output_field=models.BigIntegerField(), db_persist=True, null=True)),
        migrations.AddConstraint(model_name="telegramuserlink", constraint=models.UniqueConstraint(fields=["active_user_guard"], name="uq_active_bot_user_guard")),
        migrations.AddConstraint(model_name="telegramstafflink", constraint=models.UniqueConstraint(fields=["active_staff_guard"], name="uq_active_bot_staff_guard")),
        migrations.RemoveConstraint(model_name="telegramuserlink", name="unique_active_telegram_user_link"),
        migrations.RemoveConstraint(model_name="telegramstafflink", name="unique_active_telegram_staff_link"),
    ]
