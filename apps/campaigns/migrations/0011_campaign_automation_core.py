import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("campaigns", "0010_ad_sync_timestamps")]

    operations = [
        migrations.CreateModel(
            name="CampaignAutomationRule",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("kind", models.CharField(choices=[("low_ctr", "نرخ کلیک پایین"), ("low_remaining", "اعتبار باقی‌مانده کم"), ("no_actions", "کلیک بدون اقدام")], max_length=24)),
                ("mode", models.CharField(choices=[("monitor", "نظارتی")], default="monitor", max_length=16)),
                ("enabled", models.BooleanField(default=False)),
                ("config", models.JSONField(default=dict)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("last_evaluated_at", models.DateTimeField(blank=True, null=True)),
                ("last_outcome", models.CharField(blank=True, max_length=16)),
                ("last_reason", models.CharField(blank=True, max_length=64)),
                ("last_evidence", models.JSONField(default=dict)),
                ("campaign", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="automation_rules", to="campaigns.campaign")),
            ],
            options={
                "constraints": [models.UniqueConstraint(fields=("campaign", "kind"), name="unique_campaign_automation_kind")],
                "indexes": [models.Index(fields=["enabled", "last_evaluated_at"], name="camp_auto_due_idx")],
            },
        ),
        migrations.CreateModel(
            name="CampaignAutomationDecision",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("rule_revision", models.PositiveIntegerField()),
                ("outcome", models.CharField(choices=[("matched", "شرط برقرار"), ("clear", "شرط برقرار نیست"), ("skipped", "بررسی انجام نشد")], max_length=16)),
                ("reason", models.CharField(max_length=64)),
                ("recommendation", models.CharField(blank=True, max_length=32)),
                ("evidence", models.JSONField(default=dict)),
                ("config_snapshot", models.JSONField(default=dict)),
                ("rule", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="decisions", to="campaigns.campaignautomationrule")),
            ],
            options={
                "ordering": ["-created_at", "-pk"],
                "indexes": [models.Index(fields=["rule", "-created_at"], name="camp_auto_history_idx")],
            },
        ),
    ]
