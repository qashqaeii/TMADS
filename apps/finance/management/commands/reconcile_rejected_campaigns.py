from django.core.management.base import BaseCommand
from apps.campaigns.models import Campaign
from apps.finance.models import AdvertisingOrder
from apps.finance.rejection_refunds import refund_internal_rejection


class Command(BaseCommand):
    help = "Audit internally rejected paid campaigns; no writes unless --apply is passed."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--campaign-id", type=str)

    def handle(self, *args, **options):
        qs = Campaign.objects.filter(status=Campaign.Status.REJECTED,
            pk__in=AdvertisingOrder.objects.filter(status=AdvertisingOrder.Status.PAID).values("campaign_id"))
        if options["campaign_id"]:
            qs = qs.filter(pk=options["campaign_id"])
        total = count = skipped = 0
        for pk in qs.values_list("pk", flat=True).iterator():
            try:
                amount = refund_internal_rejection(pk, apply=options["apply"])
            except ValueError as exc:
                skipped += 1
                self.stdout.write(self.style.WARNING(f"{pk}: {exc}"))
                continue
            if amount:
                count += 1
                total += amount
                self.stdout.write(f"{pk}: {amount} IRR")
        self.stdout.write(f"mode={'apply' if options['apply'] else 'dry-run'} count={count} total_irr={total} skipped={skipped}")
