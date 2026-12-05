import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("telegram_ads", "0006_telegramadsplatformcredential")]
    operations = [
        migrations.CreateModel(
            name="TargetChannelCatalogEntry",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("username", models.CharField(max_length=64, unique=True)),
                ("title", models.CharField(max_length=200, blank=True)),
                ("category", models.CharField(max_length=64, blank=True, db_index=True)),
                ("is_active", models.BooleanField(default=True, db_index=True)),
            ],
            options={"ordering": ["username"]},
        ),
    ]
