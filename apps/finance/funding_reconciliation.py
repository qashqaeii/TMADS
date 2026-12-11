"""Manager-triggered reconciliation uses the same strict evidence lane."""
from django.core.exceptions import PermissionDenied
from apps.campaigns.models import Campaign
from apps.finance.models import AccountFundingTransfer
from apps.finance import financial_recovery as recovery


def _manager(actor):
    if not actor.is_authenticated or not actor.is_active or not actor.is_platform_manager:
        raise PermissionDenied


def reconcile_uncertain_funding_transfer(transfer_id,*,actor):
    _manager(actor)
    row=AccountFundingTransfer.objects.get(pk=transfer_id)
    if row.status!=AccountFundingTransfer.Status.UNCERTAIN:
        raise ValueError("فقط انتقال‌های نیازمند تطبیق قابل بررسی هستند.")
    campaign_id=recovery._campaign_id(row)
    campaign=Campaign.objects.get(pk=campaign_id)
    identity=recovery._source(row,campaign)
    evidence=recovery._provider_evidence(row,identity)
    if not recovery._apply(row,evidence,campaign_id,identity,actor=actor):
        raise ValueError("وضعیت سند تغییر کرده است؛ دوباره بررسی کنید.")
    row.refresh_from_db()
    return row
