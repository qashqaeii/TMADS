from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0008_telegram_connection_and_account_budget")]
    operations = [
        migrations.AddField(model_name="campaign", name="customer_hidden_at",
                            field=models.DateTimeField(null=True, blank=True, db_index=True)),
    ]
