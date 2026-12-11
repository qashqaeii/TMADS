from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("finance", "0007_portable_unique_guards")]
    operations = [
        migrations.AddField(model_name="payment", name="verification_token", field=models.UUIDField(blank=True, null=True)),
        migrations.AddField(model_name="payment", name="verification_claimed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payment", name="recovery_attempts", field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="payment", name="recovery_next_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payment", name="recovery_reason", field=models.CharField(blank=True, default="", max_length=40)),
        migrations.AddIndex(model_name="payment", index=models.Index(fields=["gateway","status","recovery_next_at"], name="payment_recovery_due_idx")),
    ]
