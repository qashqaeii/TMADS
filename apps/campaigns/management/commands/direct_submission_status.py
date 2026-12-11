import json
from django.core.management.base import BaseCommand
from django.db.models import Count
from apps.campaigns.direct_submission import enabled
from apps.campaigns.models import DirectCampaignSubmission


class Command(BaseCommand):
    help = "Read-only status for customer-authorized direct submissions."

    def handle(self,*args,**options):
        self.stdout.write(json.dumps({"enabled":enabled(),"counts":{
            row["state"]:row["count"] for row in DirectCampaignSubmission.objects.values("state").annotate(count=Count("pk"))
        }},ensure_ascii=False,indent=2))
