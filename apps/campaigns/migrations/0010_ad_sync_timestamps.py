from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0009_campaign_customer_hidden_at")]
    operations = [
        migrations.AddField(model_name="telegramadvertisement", name="detail_synced_at",
                            field=models.DateTimeField(null=True, blank=True, db_index=True)),
        migrations.AddField(model_name="telegramadvertisement", name="stats_synced_at",
                            field=models.DateTimeField(null=True, blank=True, db_index=True)),
        migrations.AddField(model_name="telegramadvertisement", name="detail_attempted_at",
                            field=models.DateTimeField(null=True, blank=True, db_index=True)),
        migrations.AddField(model_name="telegramadvertisement", name="stats_attempted_at",
                            field=models.DateTimeField(null=True, blank=True, db_index=True)),
    ]
