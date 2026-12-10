"""Bounded fair periodic read-only synchronization, independent of page visits."""
import logging
from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from apps.campaigns.models import Campaign, TelegramAdvertisement
from .sync import sync_advertisement_detail, sync_ad_statistics_for

logger = logging.getLogger("gramads.diagnostics")
FAST = [Campaign.Status.ACTIVE, Campaign.Status.AWAITING_TELEGRAM]
SLOW = [Campaign.Status.PAUSED, Campaign.Status.COMPLETED, Campaign.Status.REJECTED]


def due_ads(kind, now):
    if kind not in {"detail", "stats"}:
        raise ValueError("Unknown sync kind")
    attempt = kind + "_attempted_at"
    success = kind + "_synced_at"
    fast_seconds, slow_seconds = (300, 1800) if kind == "detail" else (3600, 21600)

    def due(seconds):
        cutoff = now - timedelta(seconds=seconds)
        return (Q(**{attempt + "__isnull": True}) | Q(**{attempt + "__lte": cutoff})) & (
            Q(**{success + "__isnull": True}) | Q(**{success + "__lte": cutoff}))

    return TelegramAdvertisement.objects.exclude(remote_ad_id="").filter(
        Q(campaign__status__in=FAST) & due(fast_seconds)
        | Q(campaign__status__in=SLOW) & due(slow_seconds)
    ).order_by(F(attempt).asc(nulls_first=True), "pk")


def run_due_sync(kind):
    now = timezone.now()
    attempt = kind + "_attempted_at"
    # One request per task keeps the existing single worker available to settings.
    # Scan a few candidates in case another worker has already claimed one.
    for ad in due_ads(kind, now)[:5]:
        if not TelegramAdvertisement.objects.filter(pk=ad.pk, **{attempt: getattr(ad, attempt)}).update(**{attempt: now}):
            continue
        try:
            if kind == "detail":
                return int(sync_advertisement_detail(ad))
            # Initial history is preserved; routine refresh only updates recent days.
            days = 7 if ad.stats_synced_at else None
            return sync_ad_statistics_for(ad, days=days)
        except Exception:
            logger.warning("periodic ad sync failed", extra={"event": "periodic_ad_sync_failed",
                           "advertisement_id": str(ad.pk), "kind": kind}, exc_info=True)
            return 0
    return 0
