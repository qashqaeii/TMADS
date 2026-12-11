import json
from django.core.management.base import BaseCommand
from apps.finance.payment_recovery import summary


class Command(BaseCommand):
    help = "Read-only Zibal payment recovery counts; no gateway requests."

    def handle(self, *args, **options):
        self.stdout.write(json.dumps(summary(),ensure_ascii=False,indent=2))
