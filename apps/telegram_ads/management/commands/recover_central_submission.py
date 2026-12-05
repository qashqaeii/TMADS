"""Explicit operator recovery of legacy central-account submissions."""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.campaigns.models import Campaign, CampaignStatusHistory
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer
from apps.operations.review import require_recorded_approval
from apps.telegram_ads.client import TelegramAdsClient
from apps.telegram_ads.models import APIRequestLog
from apps.telegram_ads.services.submission_guard import require_submission_order


def verify_baseline(before, ads, after, expected_ids, expected_balance, title):
    if not expected_balance.is_finite() or expected_balance < 0:
        raise ValueError("Invalid expected balance.")
    for account in (before, after):
        if account.get("currency") != "TON" or Decimal(str(account["remaining_budget"])) != expected_balance:
            raise ValueError("Central balance or currency differs from baseline.")
    if not before.get("account_id") or before.get("account_id") != after.get("account_id"):
        raise ValueError("Account identity unavailable or changed.")
    if {int(ad["ad_id"]) for ad in ads} != expected_ids:
        raise ValueError("Remote ad list differs from baseline.")
    if any(ad.get("title") == title for ad in ads):
        raise ValueError("Matching remote title exists.")


class Command(BaseCommand):
    help = "Reconcile a legacy central submission; --apply rearms it without sending or charging."

    def add_arguments(self, parser):
        parser.add_argument("campaign_id")
        parser.add_argument("--expected-ad-ids", required=True)
        parser.add_argument("--expected-balance", required=True, type=Decimal)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **opts):
        try:
            expected = {int(x) for x in opts["expected_ad_ids"].split(",") if x}
            with transaction.atomic():
                campaign = Campaign.objects.select_for_update().get(pk=opts["campaign_id"])
                if campaign.status != Campaign.Status.RECONCILIATION or campaign.telegram_connection_id:
                    raise ValueError("Only reconciled legacy central-account campaigns are supported.")
                if campaign.remote_ads.exists():
                    raise ValueError("Local remote ad record exists.")
                order = AdvertisingOrder.objects.select_for_update().get(campaign_id=campaign.pk, customer=campaign.customer)
                if order.status != AdvertisingOrder.Status.SUBMITTING:
                    raise ValueError("Order is not submitting.")
                if AccountFundingTransfer.objects.filter(order=order).exists():
                    raise ValueError("Funding transfer requires separate reconciliation.")
                logs = APIRequestLog.objects.filter(meta__campaign_id=str(campaign.pk))
                if logs.filter(operation__in=["create_ad", "create_ad_receipt"], success=True).exists():
                    raise ValueError("Successful remote write evidence exists.")
                failure = logs.filter(operation="create_ad", success=False).order_by("-created_at").first()
                if not failure or failure.meta.get("error") != "TelegramAdsApiError":
                    raise ValueError("API error evidence required; transport failures are excluded.")
                if failure.meta.get("retryable") or logs.filter(operation="create_ad_recovery", meta__failure_log_id=str(failure.pk)).exists():
                    raise ValueError("Retryable or already recovered failure requires manual reconciliation.")
                client = TelegramAdsClient()
                before = client.get_account()
                ads = client.list_advertisements()
                after = client.get_account()
                verify_baseline(before, ads, after, expected, opts["expected_balance"], campaign.name)
                campaign.status = Campaign.Status.READY_FOR_SUBMISSION
                order.status = AdvertisingOrder.Status.PAID
                order.save(update_fields=["status", "updated_at"])
                require_submission_order(campaign, lock=True)
                require_recorded_approval(campaign)
                if not opts["apply"]:
                    transaction.set_rollback(True)
                    self.stdout.write("CHECK OK; no changes committed.")
                    return
                campaign.save(update_fields=["status", "updated_at"])
                CampaignStatusHistory.objects.create(
                    campaign=campaign, from_status=Campaign.Status.RECONCILIATION,
                    to_status=campaign.status, note="Operator recovery after central balance and complete ad-list reconciliation; original idempotency key retained.",
                )
                APIRequestLog.objects.create(operation="create_ad_recovery", success=True, meta={
                    "campaign_id": str(campaign.pk), "order_id": str(order.pk),
                    "idempotency_key": f"tmads-create-{campaign.pk}",
                    "baseline_ad_ids": sorted(expected), "baseline_balance": str(opts["expected_balance"]),
                    "failure_log_id": str(failure.pk),
                })
            self.stdout.write(self.style.SUCCESS("RECOVERED; no remote write performed."))
        except Exception as exc:
            raise CommandError(str(exc)) from exc
