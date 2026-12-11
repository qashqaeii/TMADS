"""Read-only health summary of campaign monitoring (no remote calls)."""
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.campaigns.models import CampaignAutomationRule, CampaignAutomationDecision


class Command(BaseCommand):
    help = "Show campaign monitoring status without sending Telegram requests."

    def handle(self, *args, **options):
        self.stdout.write(f"MONITORING_ENABLED={getattr(settings, 'GRAMADS_CAMPAIGN_MONITORING_ENABLED', False)}")
        self.stdout.write(f"RULES={CampaignAutomationRule.objects.count()}")
        self.stdout.write(f"ENABLED_RULES={CampaignAutomationRule.objects.filter(enabled=True).count()}")
        self.stdout.write(f"DECISIONS={CampaignAutomationDecision.objects.count()}")
        for row in CampaignAutomationRule.objects.filter(enabled=True).values("last_outcome").annotate(count=Count("pk")).order_by("last_outcome"):
            self.stdout.write(f"OUTCOME_{row['last_outcome'] or 'not_evaluated'}={row['count']}")
