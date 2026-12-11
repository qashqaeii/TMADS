import json
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count
from apps.finance.native_budget import rows
from apps.finance.automatic_budget import _rows


class Command(BaseCommand):
    help="Read-only report of budget automation gates and operation counts."

    def handle(self,*args,**options):
        def counts(qs):
            return {r["status"]:r["count"] for r in qs.values("status").annotate(count=Count("pk"))}
        self.stdout.write(json.dumps({
            "managed_increase_gate":settings.GRAMADS_AUTO_BUDGET_ENABLED,
            "managed_max_irr":settings.GRAMADS_AUTO_BUDGET_MAX_IRR,
            "native_direct_gate":settings.GRAMADS_NATIVE_BUDGET_ENABLED,
            "managed_decrease_gate":settings.GRAMADS_AUTO_MANAGED_DECREASE_ENABLED,
            "live_write":settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED,
            "managed_increase":counts(_rows()),"native_budget":counts(rows()),
        },ensure_ascii=False,indent=2))
