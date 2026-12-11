from django.db import migrations, models


def preflight(apps, schema_editor):
    alias = schema_editor.connection.alias
    def check(model, condition, fields, key):
        groups = (apps.get_model("finance", model).objects.using(alias).filter(condition)
                  .order_by().values(*fields).annotate(n=models.Count("pk")).filter(n__gt=1))
        if groups.exists():
            raise RuntimeError("Duplicate groups block portable uniqueness: " + key + ". No data was deleted.")
    check("Payment", ~models.Q(provider_reference=""), ["gateway", "provider_reference"], "payment_reference")


class Migration(migrations.Migration):
    dependencies = [("finance", "0006_account_funding_transfer")]
    operations = [
        migrations.RunPython(preflight, migrations.RunPython.noop),
        migrations.AddField(model_name="payment", name="reference_guard", field=models.GeneratedField(expression=models.Case(models.When(~models.Q(provider_reference=""), then=models.F("provider_reference")), default=models.Value(None), output_field=models.CharField(max_length=128)), output_field=models.CharField(max_length=128), db_persist=True, null=True)),
        migrations.AddConstraint(model_name="payment", constraint=models.UniqueConstraint(fields=["gateway", "reference_guard"], name="uq_payment_reference_guard")),
        migrations.RemoveConstraint(model_name="payment", name="unique_payment_gateway_reference"),
    ]
