import json
from django.core.management.base import BaseCommand
from django.core.serializers.json import DjangoJSONEncoder
from apps.operations.system_health import collect, read


class Command(BaseCommand):
    help = "Read cached system health or collect a local diagnostic report (no external calls)."

    def add_arguments(self, parser):
        parser.add_argument("--local", action="store_true", help="Collect local database/log diagnostics now without writing a heartbeat.")

    def handle(self, *args, **options):
        result = collect() if options["local"] else read()
        self.stdout.write(json.dumps(result, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2))
