"""Operator-only recovery of legacy queued jobs after workers are stopped."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.telegram_ads.services.operation_recovery import _queued, _locked, STALE_AFTER
from apps.telegram_ads.services.manage_ad import Status, _audit


class Command(BaseCommand):
    help = "List stale legacy queued operations or quarantine one after all workers are stopped."

    def add_arguments(self, parser):
        parser.add_argument("--operation")
        parser.add_argument("--confirm-workers-stopped", action="store_true")

    def handle(self, *args, **options):
        cutoff = timezone.now() - STALE_AFTER
        if not options["operation"]:
            rows = _queued().filter(status=Status.EXECUTING, updated_at__lte=cutoff).order_by("updated_at")
            for row in rows.iterator(chunk_size=100):
                stage = ((row.result_payload or {}).get("recovery") or {}).get("stage")
                if stage not in {"preparing", "write_possible"}:
                    self.stdout.write(str(row.pk))
            return
        if not options["confirm_workers_stopped"]:
            raise CommandError("Stop all execution workers and wait for in-flight requests before confirming.")
        with transaction.atomic():
            campaign, op = _locked(options["operation"])
            if (op is None or op.status != Status.EXECUTING or op.updated_at > cutoff
                    or ((op.result_payload or {}).get("recovery") or {}).get("stage") in {"preparing", "write_possible"}):
                raise CommandError("Not a stale legacy queued operation.")
            op.status = Status.UNCERTAIN
            op.note = "عملیات قدیمی پس از توقف Worker قرنطینه شد؛ فقط تطبیق خواندنی مجاز است."
            op.save(update_fields=["status", "note", "updated_at"])
            _audit(op, None, "legacy_recovery_quarantined")
        self.stdout.write(self.style.SUCCESS("Quarantined; no remote request sent."))
