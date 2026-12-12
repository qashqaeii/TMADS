import json

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from apps.operations import maintenance


class Command(BaseCommand):
    help = "Read maintenance report or probe local infrastructure; never performs recovery."

    def add_arguments(self, parser):
        parser.add_argument("--probe", action="store_true", help="Probe DB, cache, broker, disk and local task markers now.")
        parser.add_argument("--strict", action="store_true", help="Return nonzero for critical/unknown state.")

    def handle(self, *args, **options):
        report = maintenance.collect() if options["probe"] else maintenance.read()
        self.stdout.write(json.dumps(report, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2))
        if options["strict"] and report.get("status") in ("critical", "unknown"):
            raise CommandError("Maintenance requires operator review; no corrective action was performed.")
