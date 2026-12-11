import uuid
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0013_portable_unique_guards")]
    operations = [
        migrations.CreateModel(
            name="CampaignAutoSubmission",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("order_id", models.UUIDField()),
                ("acceptance_id", models.UUIDField()),
                ("fingerprint", models.CharField(max_length=64)),
                ("state", models.CharField(choices=[("queued", "در صف بررسی خودکار"), ("running", "در حال بررسی و ارسال"), ("manual", "نیازمند بررسی مدیر"), ("sent", "ارسال به تلگرام ثبت شد"), ("uncertain", "نیازمند تطبیق"), ("closed", "خارج از صف خودکار")], default="queued", max_length=16)),
                ("reason", models.CharField(blank=True, max_length=64)),
                ("evaluation_id", models.UUIDField(blank=True, null=True)),
                ("policy_version_code", models.CharField(blank=True, max_length=64)),
                ("approved_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("approved_total_irr", models.BigIntegerField(default=0)),
                ("claimed_at", models.DateTimeField(blank=True, null=True)),
                ("campaign", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="auto_submission", to="campaigns.campaign")),
            ],
            options={"indexes": [models.Index(fields=["state", "created_at"], name="camp_auto_submit_due_idx")]},
        ),
    ]
