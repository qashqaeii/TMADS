import json
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone
from apps.telegram_ads.models import RelatedAccountRequest
from apps.telegram_ads.services.auto_provisioning import enabled


class Command(BaseCommand):
    help = "Read only auto provisioning status (no Telegram calls)."

    def handle(self, *args, **options):
        rows = RelatedAccountRequest.objects
        self.stdout.write(json.dumps({
            "enabled":enabled(), "gate":settings.GRAMADS_AUTO_ACCOUNT_ENABLED,
            "rolling_24h_limit":settings.GRAMADS_AUTO_ACCOUNT_DAILY_MAX,
            "rolling_24h_claimed":rows.filter(auto_write_at__gte=timezone.now()-timedelta(hours=24)).count(),
            "counts":{r["auto_state"] or "legacy":r["count"] for r in rows.values("auto_state").annotate(count=Count("pk"))},
        },ensure_ascii=False,indent=2))
