import json
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count, Sum
from django.utils import timezone
from datetime import timedelta
from apps.campaigns.models import CampaignAutoSubmission
from apps.operations.autonomous_submission import enabled


class Command(BaseCommand):
    help = "Read-only status of autonomous campaign processing; never submit an ad."

    def handle(self, *args, **options):
        jobs = CampaignAutoSubmission.objects
        report = {
            "enabled": enabled(),
            "gate": settings.GRAMADS_AUTO_SUBMISSION_ENABLED,
            "max_order_irr": settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR,
            "rolling_24h_limit_irr": settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR,
            "rolling_24h_approved_irr": jobs.filter(approved_at__gte=timezone.now()-timedelta(hours=24)).aggregate(
                total=Sum("approved_total_irr"))["total"] or 0,
            "counts": {r["state"]: r["count"] for r in jobs.values("state").annotate(count=Count("pk"))},
        }
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
