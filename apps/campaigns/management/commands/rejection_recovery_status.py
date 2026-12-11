import json
from django.core.management.base import BaseCommand
from apps.campaigns.rejection_recovery import summary


class Command(BaseCommand):
    help="Read-only rejection recovery status; no Telegram calls."

    def handle(self,*args,**options):
        self.stdout.write(json.dumps(summary(),ensure_ascii=False,indent=2))
