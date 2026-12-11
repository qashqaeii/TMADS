from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.utils import timezone
from django.db import transaction

from apps.campaigns.metrics import _decimal, _int
from apps.campaigns.models import Campaign, CampaignStatisticsSnapshot, CampaignTargeting, RemoteAdOperation, TelegramAdvertisement
from apps.telegram_ads.constants import API_TO_TMADS_PLACEMENT, STATS_INTERVAL_DAY
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.models import APIRequestLog
from apps.telegram_ads.services.account_connections import campaign_client
from apps.telegram_ads.status_map import map_remote_status_to_campaign
from apps.finance.models import AdvertisingOrder

logger = logging.getLogger(__name__)


def log_api_request(operation: str, success: bool, meta: dict | None = None) -> None:
    APIRequestLog.objects.create(
        operation=operation,
        success=success,
        meta=meta or {},
    )


def sync_remote_advertisements_readonly() -> int:
    """Sync each linked ad through its own tenant-bound account connection.

    Never fan the main account's global ad list out across customer campaigns.
    """
    updated = 0
    failures = 0
    ads = TelegramAdvertisement.objects.exclude(remote_ad_id="").select_related(
        "campaign", "campaign__telegram_connection",
    )
    for ad in ads.iterator():
        try:
            if sync_advertisement_detail(ad):
                updated += 1
        except Exception:
            failures += 1
            logger.warning(
                "scoped Telegram Ads sync failed for campaign=%s ad=%s",
                ad.campaign_id, ad.remote_ad_id,
            )
    log_api_request("scoped_ads_sync", failures == 0, {"updated": updated, "failed": failures})
    return updated


def _binding(ad):
    campaign = ad.campaign
    connection = campaign.telegram_connection
    return (ad.campaign_id, ad.remote_ad_id, ad.remote_account_id,
            campaign.customer_id, campaign.telegram_connection_id,
            connection.remote_account_id if connection else None)


def _locked_read_target(ad, binding):
    # All settings/financial mutations lock the campaign first.
    campaign = Campaign.objects.select_for_update().filter(pk=ad.campaign_id).first()
    if campaign is None:
        return None, None
    current = TelegramAdvertisement.objects.select_for_update().filter(pk=ad.pk, campaign=campaign).first()
    if current is None or _binding(current) != binding:
        return None, None
    return campaign, current


def _detail_blocked(campaign, ad):
    return (has_financial_lock(campaign)
            or campaign.status in {Campaign.Status.CANCELLED, Campaign.Status.FAILED, Campaign.Status.DRAFT}
            or ad.operations.filter(status__in=[RemoteAdOperation.Status.EXECUTING,
                                                 RemoteAdOperation.Status.UNCERTAIN]).exists())


def sync_advertisement_detail(ad: TelegramAdvertisement) -> bool:
    """Read outside locks; discard replies superseded by a local write or newer read."""
    current = TelegramAdvertisement.objects.select_related("campaign__telegram_connection").filter(pk=ad.pk).first()
    if current is None or not current.remote_ad_id or _detail_blocked(current.campaign, current):
        return False
    binding = _binding(current)
    baseline = current.updated_at
    campaign_baseline = current.campaign.updated_at
    started = timezone.now()
    client = campaign_client(current.campaign)
    try:
        data = client.get_ad(current.remote_ad_id, return_target=True)
        if not isinstance(data, dict) or str(data.get("ad_id")) != str(current.remote_ad_id) or not data.get("status"):
            raise TelegramAdsError("Remote ad identity or status missing.")
        log_api_request("get_ad", True, {"ad_id": current.remote_ad_id})
    except TelegramAdsError:
        log_api_request("get_ad", False, {"ad_id": current.remote_ad_id})
        raise
    with transaction.atomic():
        campaign, locked = _locked_read_target(current, binding)
        if (locked is None or locked.updated_at != baseline
                or campaign.updated_at != campaign_baseline
                or (locked.detail_synced_at and locked.detail_synced_at >= started)
                or _detail_blocked(campaign, locked)):
            return False
        _apply_remote_ad_payload(locked, data)
        if not locked.remote_account_id and campaign.telegram_connection_id:
            locked.remote_account_id = campaign.telegram_connection.remote_account_id
        locked.detail_synced_at = started
        locked.save(update_fields=["remote_status", "remote_status_raw", "remote_account_id",
                                   "placement", "promotion_url", "detail_synced_at", "updated_at"])
        _sync_campaign_from_remote(locked, include_target=True)
    ad.refresh_from_db()
    return True


def _apply_remote_ad_payload(ad: TelegramAdvertisement, item: dict) -> None:
    ad.remote_status = str(item.get("status") or "")
    ad.remote_status_raw = item
    ad.placement = str(item.get("placement") or item.get("placement_type") or ad.placement or "")
    promotion = item.get("promote_url") or item.get("promotion_url") or ""
    if promotion:
        ad.promotion_url = str(promotion)


def has_financial_lock(campaign: Campaign) -> bool:
    if campaign.status in {Campaign.Status.SUBMITTING, Campaign.Status.RECONCILIATION}:
        return True
    return AdvertisingOrder.objects.filter(campaign_id=campaign.pk).exclude(
        status__in=[AdvertisingOrder.Status.COMPLETED, AdvertisingOrder.Status.CANCELLED, AdvertisingOrder.Status.FAILED],
    ).exists()


@transaction.atomic
def _sync_campaign_from_remote(ad: TelegramAdvertisement, *, include_target: bool = False) -> None:
    # Settlement, import and submission all acquire the campaign lock first.
    campaign = Campaign.objects.select_for_update().filter(pk=ad.campaign_id).first()
    if campaign is None or has_financial_lock(campaign):
        return
    if campaign.status in {Campaign.Status.CANCELLED, Campaign.Status.FAILED}:
        return
    item = ad.remote_status_raw if isinstance(ad.remote_status_raw, dict) else {}
    title = str(item.get("title") or "").strip()
    if title:
        campaign.name = title[:200]
    destination = str(item.get("promote_url") or item.get("promotion_url") or "").strip()
    if destination:
        campaign.destination = destination[:500]
    api_pl = item.get("placement")
    if api_pl:
        campaign.placement = API_TO_TMADS_PLACEMENT.get(str(api_pl), str(api_pl))[:32]
    cpm = _decimal(item.get("cpm")) if item.get("currency") == "TON" else None
    if cpm is not None and cpm < Decimal("100000000"):
        campaign.cpm_bid = cpm
    previous = campaign.status
    if str(item.get("status") or "").lower() in {
        "active", "stopped", "on_hold", "declined", "in_review", "ready_for_review",
    }:
        campaign.status = map_remote_status_to_campaign(item)
    campaign.save(update_fields=["name", "destination", "placement", "status", "cpm_bid", "updated_at"])
    if previous != campaign.status:
        from apps.campaigns.models import CampaignStatusHistory
        CampaignStatusHistory.objects.create(campaign=campaign, from_status=previous,
            to_status=campaign.status, note="وضعیت دریافت‌شده از تلگرام")
        from apps.notifications.services import notify_customer
        if campaign.status==Campaign.Status.REJECTED and item.get("status")=="declined":
            from apps.campaigns.rejection_recovery import notify_decline
            notify_decline(campaign,ad)
        else:
            notify_customer(campaign.customer, "وضعیت تبلیغ تغییر کرد",
                f"تبلیغ «{campaign.name}»: {campaign.get_status_display()}",
                level="info", related_campaign_id=campaign.pk)

    if include_target:
        target = item.get("target")
        if isinstance(target, dict) and target:
            targeting, _ = CampaignTargeting.objects.get_or_create(campaign=campaign)
            targeting.config = {**(targeting.config or {}), "api_target": target,
                                "synced_at": timezone.now().isoformat()}
            targeting.save(update_fields=["config", "updated_at"])
        creative = campaign.creatives.first()
        ad_text = str(item.get("text") or "").strip()
        if ad_text:
            if not creative:
                from apps.campaigns.models import AdCreative
                creative = AdCreative(campaign=campaign)
            creative.ad_text = ad_text
            creative.title = creative.title or title[:200]
            creative.save()


def _date_from_unix_ts(value) -> date | None:
    if value is None or value == "":
        return None
    try:
        ts = int(value)
        dt = datetime.fromtimestamp(ts, tz=dt_timezone.utc)
        return timezone.localdate(dt)
    except (TypeError, ValueError, OSError):
        return None


def _remote_ad_start_date(raw: dict) -> date | None:
    for key in ("created_date", "activate_date", "date_created", "activate_time"):
        start = _date_from_unix_ts(raw.get(key))
        if start:
            return start
    return None


def _campaign_panel_start_date(campaign: Campaign) -> date | None:
    created = campaign.created_at
    if not created:
        return None
    if timezone.is_naive(created):
        created = timezone.make_aware(created, timezone.get_current_timezone())
    return timezone.localtime(created).date()


def stats_sync_days(
    ad: TelegramAdvertisement,
    campaign: Campaign,
    *,
    default: int = 30,
    cap: int = 1000,
) -> int:
    """Days window for getAdStats — از تاریخ واقعی آگهی در تلگرام (نه فقط ایجاد در پنل)."""
    raw = ad.remote_status_raw if isinstance(ad.remote_status_raw, dict) else {}
    candidates: list[date] = []
    remote_start = _remote_ad_start_date(raw)
    if remote_start:
        candidates.append(remote_start)
    panel_start = _campaign_panel_start_date(campaign)
    if panel_start:
        candidates.append(panel_start)
    if not candidates:
        return default
    start = min(candidates)
    days = (timezone.localdate() - start).days + 2
    return min(max(days, default), cap)


def sync_days_for_campaign(campaign: Campaign, *, default: int = 30, cap: int = 1000) -> int:
    """Back-compat when only campaign is known (uses panel created_at)."""
    panel_start = _campaign_panel_start_date(campaign)
    if not panel_start:
        return default
    days = (timezone.localdate() - panel_start).days + 2
    return min(max(days, default), cap)


def sync_ad_statistics_for(ad: TelegramAdvertisement, *, days: int | None = None) -> int:
    """
    Pull getAdStats with daily interval — each snapshot row is a **period**, not lifetime.

    Lifetime KPIs must come from ``remote_status_raw`` (Ad object) via metrics module.
    """
    current = TelegramAdvertisement.objects.select_related("campaign__telegram_connection").filter(pk=ad.pk).first()
    if current is None or not current.remote_ad_id:
        return 0
    ad = current
    binding = _binding(ad)
    campaign = ad.campaign
    if days is None:
        days = stats_sync_days(ad, campaign) if campaign else 30
    client = campaign_client(campaign) if campaign else campaign_client(ad.campaign)
    now = timezone.now()
    from_time = now - timedelta(days=days)
    try:
        stats = client.get_ad_statistics(
            ad.remote_ad_id,
            from_time=from_time,
            to_time=now,
            interval=STATS_INTERVAL_DAY,
        )
        log_api_request("get_ad_stats", True, {"ad_id": ad.remote_ad_id, "days": days})
    except TelegramAdsError:
        log_api_request("get_ad_stats", False, {"ad_id": ad.remote_ad_id})
        raise

    items = stats.get("items") if isinstance(stats, dict) else None
    if not isinstance(items, list):
        raise TelegramAdsError("Invalid daily statistics response.")
    if any(not isinstance(row, dict) or not _snapshot_date_from_stat(row) for row in items):
        raise TelegramAdsError("Incomplete daily statistics response.")

    with transaction.atomic():
        locked_campaign, locked = _locked_read_target(ad, binding)
        if (locked is None or (locked.stats_synced_at and locked.stats_synced_at >= now)):
            return 0
        written = 0
        for row in items:
            if not isinstance(row, dict):
                continue
            snapshot_date = _snapshot_date_from_stat(row)
            if not snapshot_date:
                continue
            impressions = _int(row.get("views", row.get("impressions"))) or 0
            clicks = _int(row.get("clicks")) or 0
            actions = _int(row.get("actions", row.get("joins"))) or 0
            currency = str(row.get("currency") or (ad.remote_status_raw or {}).get("currency") or "").upper()
            spent = _decimal(row.get("spent_budget", row.get("spent"))) if currency == "TON" else None
            CampaignStatisticsSnapshot.objects.update_or_create(
                advertisement=ad,
                snapshot_date=snapshot_date,
                defaults={
                    "impressions": impressions,
                    "clicks": clicks,
                    "actions": actions,
                    "spent_ton": spent if spent is not None else Decimal("0"),
                    "raw": {**row, "kind": "period", "interval": STATS_INTERVAL_DAY, "currency": currency, "spent_verified": spent is not None},
                },
            )
            written += 1
        TelegramAdvertisement.objects.filter(pk=ad.pk).update(stats_synced_at=now)
        return written


def _snapshot_date_from_stat(row: dict):
    ts = row.get("from_time")
    if ts is None:
        return None
    try:
        dt = datetime.fromtimestamp(int(ts), tz=dt_timezone.utc)
        return timezone.localdate(dt)
    except (TypeError, ValueError, OSError):
        return None
