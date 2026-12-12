"""Identical manager-attention predicates for queue destinations and command desk."""
from django.db.models import Q


def campaign_attention(qs):
    from apps.campaigns.direct_submission import enabled as direct_enabled
    from apps.campaigns.models import Campaign
    rows = qs.filter(
        (Q(status__in=[Campaign.Status.PENDING_REVIEW, Campaign.Status.READY_FOR_SUBMISSION]) &
         (Q(auto_submission__isnull=True) | Q(auto_submission__state__in=["manual", "closed", "uncertain"]))) |
        Q(status=Campaign.Status.RECONCILIATION)
    )
    if direct_enabled():
        rows = rows.exclude(
            Q(status=Campaign.Status.READY_FOR_SUBMISSION, telegram_connection__connection_type="customer_owned")
            & (Q(direct_submission__isnull=True) | Q(direct_submission__state__in=["queued", "running", "retry"])))
    return rows


def account_attention(qs):
    return qs.filter(
        (Q(status="pending") & ~Q(auto_state__in=["queued", "running"])) |
        (Q(status="uncertain") & ~Q(auto_state="recovery")) |
        (Q(status="provisioned") & (Q(telegram_connection__isnull=True) |
         Q(telegram_connection__status="error"))))


def remote_attention(qs):
    return qs.filter(Q(status="uncertain") | (Q(status="pending") &
        (Q(result_payload__dispatch__isnull=True) | ~Q(result_payload__dispatch__in=[
            "native_budget_v1", "financial_v1", "self_service_v1", "rejection_recovery_v1"]))))
