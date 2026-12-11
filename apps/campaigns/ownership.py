from uuid import UUID

from django.http import Http404
from django.db.models import Q
from django.shortcuts import get_object_or_404

from apps.accounts.models import CustomerProfile

from .models import Campaign


def get_customer_campaign(customer: CustomerProfile, campaign_id) -> Campaign:
    try:
        campaign_id = UUID(str(campaign_id))
    except (TypeError, ValueError, AttributeError):
        raise Http404("کمپین یافت نشد.") from None
    # Reject inconsistent legacy cross-tenant links before exposing related data.
    scoped = Campaign.objects.filter(customer=customer).filter(
        Q(project__isnull=True) | Q(project__customer=customer),
    ).filter(
        Q(telegram_connection__isnull=True) | Q(telegram_connection__customer=customer),
    ).filter(
        Q(telegram_connection__related_account__isnull=True)
        | Q(telegram_connection__related_account__customer=customer),
    )
    return get_object_or_404(scoped, id=campaign_id)
