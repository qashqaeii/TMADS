import json

from django.core.management.base import BaseCommand
from apps.finance.treasury_protection import summary


class Command(BaseCommand):
    help = "Report local treasury coverage and safety gate; no external calls or money movement."

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(summary(), ensure_ascii=False, indent=2))
