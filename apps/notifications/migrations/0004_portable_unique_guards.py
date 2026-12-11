from django.db import migrations, models


def preflight(apps, schema_editor):
    alias = schema_editor.connection.alias
    def check(model, condition, fields, key):
        groups = (apps.get_model("notifications", model).objects.using(alias).filter(condition)
                  .order_by().values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1))
        if groups.exists():
            raise RuntimeError("Duplicate groups block portable uniqueness: " + key + ". No data was deleted.")
    check("Notification", ~models.Q(event_key=""), ["customer_id", "event_key"], "notification_event")


class Migration(migrations.Migration):
    dependencies = [("notifications", "0003_sms")]
    operations = [
        migrations.RunPython(preflight, migrations.RunPython.noop),
        migrations.AddField(model_name="notification", name="event_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(event_key=""), then=models.F("event_key")), default=models.Value(None), output_field=models.CharField(max_length=160)), output_field=models.CharField(max_length=160), db_persist=True, null=True)),
        migrations.AddConstraint(model_name="notification", constraint=models.UniqueConstraint(fields=["customer", "event_guard"], name="uq_notification_event_guard")),
        migrations.RemoveConstraint(model_name="notification", name="one_notification_per_customer_event"),
    ]
