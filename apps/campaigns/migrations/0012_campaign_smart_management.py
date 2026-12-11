import uuid
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0011_campaign_automation_core")]
    operations = [
        migrations.CreateModel(
            name="CampaignSmartManagement",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("mode", models.CharField(choices=[("off", "خاموش"), ("suggest", "پیشنهاد هوشمند"), ("auto", "مدیریت خودکار")], default="off", max_length=16)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("consent", models.JSONField(default=dict)),
                ("auto_operation_id", models.UUIDField(blank=True, null=True)),
                ("campaign", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="smart_management", to="campaigns.campaign")),
            ],
        ),
    ]
