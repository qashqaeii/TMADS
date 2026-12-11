import json
from django.core.management.base import BaseCommand
from apps.support.intelligent import summary


class Command(BaseCommand):
    help="Read-only support queue and classification statistics."

    def handle(self,*args,**options):
        self.stdout.write(json.dumps(summary(),ensure_ascii=False,indent=2))
