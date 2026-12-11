from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("telegram_ads", "0008_portable_unique_guards")]
    operations = [
        migrations.AddField(model_name="relatedaccountrequest", name="auto_state",
            field=models.CharField(blank=True, choices=[("queued", "در صف ایجاد خودکار"), ("running", "در حال پردازش"), ("manual", "نیازمند بررسی مدیر"), ("recovery", "در حال بررسی اتصال"), ("done", "اتصال تأیید شد"), ("uncertain", "نیازمند تطبیق")], db_index=True, default="", max_length=16)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_requested_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_claimed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_write_at", field=models.DateTimeField(blank=True, db_index=True, null=True)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_fingerprint", field=models.CharField(blank=True, max_length=64)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_reason", field=models.CharField(blank=True, max_length=64)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_recovery_attempts", field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="relatedaccountrequest", name="auto_recovery_at", field=models.DateTimeField(blank=True, null=True)),
    ]
