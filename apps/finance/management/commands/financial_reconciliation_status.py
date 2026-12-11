import json
from uuid import UUID
from django.core.management.base import BaseCommand, CommandError
from apps.finance.financial_recovery import summary


class Command(BaseCommand):
    help="Read-only financial reconciliation status, optionally verified historical campaign cost."

    def add_arguments(self,parser):
        parser.add_argument("--campaign")

    def handle(self,*args,**options):
        data=summary()
        if options["campaign"]:
            from apps.campaigns.models import Campaign
            from apps.finance.cost_basis import historical_cost
            try:
                campaign=Campaign.objects.get(pk=UUID(options["campaign"]))
            except (ValueError,Campaign.DoesNotExist) as exc:
                raise CommandError("Invalid campaign ID") from exc
            data["historical_cost"]=historical_cost(campaign)
        self.stdout.write(json.dumps(data,ensure_ascii=False,indent=2))
