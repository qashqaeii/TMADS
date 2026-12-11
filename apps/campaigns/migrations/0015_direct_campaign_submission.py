import uuid
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0014_campaign_auto_submission")]
    operations = [
        migrations.CreateModel(
            name="DirectCampaignSubmission",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("acceptance_id", models.UUIDField()),
                ("fingerprint", models.CharField(max_length=64)),
                ("state", models.CharField(choices=[("queued","در صف ارسال مستقیم"),("running","در حال بررسی و ارسال"),("retry","نیازمند اقدام مشتری"),("review","نیازمند بررسی تکمیلی"),("sent","ارسال شد"),("uncertain","نیازمند تطبیق")], default="queued", max_length=16)),
                ("reason", models.CharField(blank=True, max_length=64)),
                ("requested_at", models.DateTimeField()),
                ("claimed_at", models.DateTimeField(blank=True, null=True)),
                ("write_at", models.DateTimeField(blank=True, null=True)),
                ("campaign", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="direct_submission", to="campaigns.campaign")),
            ],
            options={"indexes":[models.Index(fields=["state","requested_at"],name="direct_submit_due_idx")]},
        ),
    ]
