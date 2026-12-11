"""Read-only deployment audit. Does not execute provider requests or repair records."""
import json
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.conf import settings
from apps.operations.integrity_checks import duplicate_groups, missing_unique_indexes, ownership_flags, periodic_task_flags


class Command(BaseCommand):
    help = "Audit duplicate groups, cross-owner bindings, schema and local finance; no external calls."

    def add_arguments(self, parser):
        parser.add_argument("--preflight", action="store_true", help="Check base-field duplicates before applying guard migrations.")

    def handle(self, *args, **options):
        report = {"database_vendor": connection.vendor, "duplicate_groups": duplicate_groups()}
        if not options["preflight"]:
            from apps.operations.reconciliation_queries import reconciliation_flags
            from apps.operations.system_health import read
            wallet, payment = reconciliation_flags()
            state = read()
            report.update(
                missing_unique_indexes=missing_unique_indexes(),
                ownership_flags=ownership_flags(),
                periodic_tasks=periodic_task_flags(),
                wallet_flags=wallet.count(),
                payment_flags=payment.count(),
                cache_readable=state["cache_ok"],
                cache_backend_redis="redis" in settings.CACHES["default"]["BACKEND"].lower(),
                health_snapshot_fresh=state["fresh"],
                scheduled_heartbeat_fresh=state["heartbeat_fresh"],
            )
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
        blocked = any(report["duplicate_groups"].values())
        if not options["preflight"]:
            blocked = blocked or bool(report["missing_unique_indexes"]) or any(report["ownership_flags"].values()) or any(report["periodic_tasks"].values()) or bool(report["wallet_flags"] or report["payment_flags"]) or not all((report["cache_readable"], report["cache_backend_redis"], report["health_snapshot_fresh"], report["scheduled_heartbeat_fresh"]))
        if blocked:
            raise CommandError("Audit requires operator review; no data was changed.")
