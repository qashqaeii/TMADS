"""Simple owner-facing settings over the local monitoring core.

Automatic mode grants one specific pause, never a budget change, resume,
CPM increase or wallet operation. A separate default-off rollout gate controls
automatic writes. All real writes use the existing audited operation queue.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.campaigns import automation
from apps.campaigns.metrics import _int
from apps.campaigns.models import (
    Campaign, CampaignAutomationRule, CampaignSmartManagement, RemoteAdOperation,
)
from apps.core.models import AuditLog
from apps.notifications.services import notify_customer
from apps.telegram_ads.services.sync import has_financial_lock

Mode = CampaignSmartManagement.Mode
Kind = CampaignAutomationRule.Kind
MIN_NEW_CLICKS = 100
PRESETS = {
    Kind.LOW_CTR: {"threshold_pct": "0.2", "min_impressions": 5000},
    Kind.LOW_REMAINING: {"threshold_ton": "1.00"},
    Kind.NO_ACTIONS: {"min_clicks": MIN_NEW_CLICKS},
}
REASON_TEXT = {
    "ctr_below_threshold": "نرخ کلیک پایین است؛ متن و پیشنهاد تبلیغ را بررسی کنید.",
    "remaining_at_or_below_threshold": "اعتبار باقی‌مانده کم است؛ قبل از شارژ دوباره، نتیجه تبلیغ را بررسی کنید.",
    "clicks_without_actions": "با وجود کلیک کافی، اقدام ثبت نشده است؛ مقصد و ثبت نتیجه را بررسی کنید.",
}
REASON_TITLES = {
    "ctr_below_threshold": "بازدهی متن تبلیغ",
    "remaining_at_or_below_threshold": "اعتبار رو به اتمام",
    "clicks_without_actions": "بررسی نتیجه پس از کلیک",
}


def automatic_available():
    return (getattr(settings, "GRAMADS_CAMPAIGN_MONITORING_ENABLED", False)
            and getattr(settings, "GRAMADS_SMART_AUTO_PAUSE_ENABLED", False)
            and settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED)


def _identity(campaign, ad):
    connection = campaign.telegram_connection
    if (not connection or connection.customer_id != campaign.customer_id
            or connection.status != "connected" or connection.currency != "TON"
            or not connection.remote_account_id or ad.remote_account_id != connection.remote_account_id
            or not ad.remote_ad_id.isdigit() or len(ad.remote_ad_id) > 20):
        raise ValueError("حساب تبلیغ برای مدیریت هوشمند تأیید نشده است.")
    return {"connection": str(connection.pk), "account": connection.remote_account_id,
            "ad": str(ad.pk), "remote_ad": ad.remote_ad_id}


def _counters(raw):
    if not isinstance(raw, dict) or raw.get("currency") != "TON":
        raise ValueError("آمار معتبر تبلیغ در دسترس نیست.")
    clicks = _int(raw.get("clicks"))
    actions = _int(raw.get("actions", raw.get("joins")))
    action_type = raw.get("action_type")
    if clicks is None or actions is None or not isinstance(action_type, str) or not action_type.strip():
        raise ValueError("آمار کلیک و نوع اقدام هنوز قابل تأیید نیست.")
    return clicks, actions, action_type


def _single_ad(campaign):
    ads = list(campaign.remote_ads.exclude(remote_ad_id="").order_by("pk")[:2])
    if len(ads) != 1:
        raise ValueError("تبلیغ متصل یکتا یافت نشد.")
    return ads[0]


def _fresh(ad, now):
    return bool(ad.detail_synced_at and ad.detail_synced_at <= now
                and now - ad.detail_synced_at <= automation.MAX_AGE)


@transaction.atomic
def set_mode(campaign_id, *, actor, mode):
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    automation._owner(campaign, actor)
    if mode not in Mode.values:
        raise ValueError("حالت مدیریت معتبر نیست.")
    if campaign.customer_hidden_at:
        raise ValueError("این کمپین قابل مدیریت نیست.")
    profile, created = CampaignSmartManagement.objects.select_for_update().get_or_create(campaign=campaign)
    if profile.mode == mode and not created:
        return profile
    consent = {}
    if mode != Mode.OFF:
        if not getattr(settings, "GRAMADS_CAMPAIGN_MONITORING_ENABLED", False):
            raise ValueError("پایش هوشمند در حال حاضر در دسترس نیست.")
        if campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED}:
            raise ValueError("مدیریت هوشمند برای تبلیغات فعال یا متوقف قابل انتخاب است.")
        ad = _single_ad(campaign)
        identity = _identity(campaign, ad)
        if mode == Mode.AUTO:
            if not automatic_available():
                raise ValueError("اجرای خودکار هنوز فعال نیست.")
            if campaign.status != Campaign.Status.ACTIVE or not _fresh(ad, timezone.now()) or has_financial_lock(campaign):
                raise ValueError("برای فعال‌سازی خودکار، تبلیغ فعال با آمار تازه و وضعیت مالی مشخص لازم است.")
            if ad.operations.filter(status__in=automation.OPEN).exists():
                raise ValueError("ابتدا نتیجه درخواست باز تبلیغ مشخص شود.")
            if not isinstance(ad.remote_status_raw, dict) or ad.remote_status_raw.get("status") != "active" or ad.remote_status_raw.get("is_paused") is True:
                raise ValueError("تبلیغ باید در تلگرام فعال باشد.")
            clicks, actions, action_type = _counters(ad.remote_status_raw)
            consent = {"binding": identity, "clicks": clicks, "actions": actions,
                       "action_type": action_type, "observed_at": ad.detail_synced_at.isoformat(),
                       "actor_id": str(actor.pk)}
    # Revoke any unclaimed automatic operation before resetting consent.
    if profile.auto_operation_id:
        previous = RemoteAdOperation.objects.select_for_update().filter(
            pk=profile.auto_operation_id, advertisement__campaign=campaign,
            status=RemoteAdOperation.Status.PENDING,
            result_payload__smart_pause__profile_id=str(profile.pk),
        ).first()
        if previous:
            previous.status = RemoteAdOperation.Status.REJECTED
            previous.note = "مجوز مدیریت خودکار تغییر کرد؛ توقف ارسال نشد."
            previous.save(update_fields=["status", "note", "updated_at"])
            AuditLog.objects.create(actor=actor, action="campaign_smart_management.pause_revoked",
                entity_type="remote_ad_operation", entity_id=previous.pk,
                new_state={"status": previous.status})
    profile.mode = mode
    profile.revision += int(not created)
    profile.consent = consent
    profile.auto_operation_id = None
    profile.save(update_fields=["mode", "revision", "consent", "auto_operation_id", "updated_at"])
    if mode == Mode.OFF:
        CampaignAutomationRule.objects.filter(campaign=campaign, kind__in=PRESETS).update(enabled=False)
    else:
        for kind, config in PRESETS.items():
            automation.configure_rule(campaign.pk, actor=actor, kind=kind, config=config, enabled=True)
        # The initial assessment belongs to this consent revision, not an old rule run.
        CampaignAutomationRule.objects.filter(campaign=campaign, kind__in=PRESETS).update(
            last_evaluated_at=None, last_outcome="", last_reason="", last_evidence={})
    AuditLog.objects.create(actor=actor, action="campaign_smart_management.mode_changed",
        entity_type="campaign_smart_management", entity_id=profile.pk,
        new_state={"mode": mode, "revision": profile.revision, "campaign_id": str(campaign.pk),
                   "automatic_pause_only": mode == Mode.AUTO})
    return profile


def _pause_condition(profile, campaign, ad, raw):
    if (profile.mode != Mode.AUTO or not automatic_available()
            or campaign.status != Campaign.Status.ACTIVE or campaign.customer_hidden_at
            or campaign.customer.is_suspended or not campaign.customer.user.is_active
            or has_financial_lock(campaign)):
        return False
    try:
        consent = profile.consent
        if _identity(campaign, ad) != consent["binding"]:
            return False
        clicks, actions, kind = _counters(raw)
        return (raw.get("status") == "active" and raw.get("is_paused") is not True
                and kind == consent["action_type"]
                and clicks - consent["clicks"] >= MIN_NEW_CLICKS
                and actions == consent["actions"])
    except (ValueError, KeyError, TypeError):
        return False


def consider_pause(campaign, rule, *, now):
    """Called under campaign lock. At most one automatic pause per consent revision."""
    if rule.kind != Kind.NO_ACTIONS or not automatic_available():
        return
    profile = CampaignSmartManagement.objects.select_for_update().filter(campaign=campaign, mode=Mode.AUTO).first()
    if not profile or profile.auto_operation_id:
        return
    try:
        ad = _single_ad(campaign)
    except ValueError:
        return
    if not _fresh(ad, now) or ad.operations.filter(status__in=automation.OPEN).exists():
        return
    if not _pause_condition(profile, campaign, ad, ad.remote_status_raw):
        return
    from django.utils.dateparse import parse_datetime
    try:
        baseline_stamp = parse_datetime(profile.consent["observed_at"])
        if not baseline_stamp or ad.detail_synced_at <= baseline_stamp or ad.detail_synced_at < profile.updated_at:
            return
    except (KeyError, ValueError, TypeError):
        return
    actor = campaign.customer.user
    if str(actor.pk) != profile.consent.get("actor_id"):
        return
    from apps.telegram_ads.services.manage_ad import request_operation
    from apps.telegram_ads.services.operation_queue import dispatch_after_commit
    try:
        op = request_operation(campaign.pk, actor=actor, action=RemoteAdOperation.Action.PAUSE, self_service=True)
    except ValueError:
        return
    op.result_payload = {**op.result_payload, "smart_pause": {
        "profile_id": str(profile.pk), "revision": profile.revision}}
    op.note = "در صف توقف هوشمند: کلیک جدید بدون اقدام ثبت‌شده"
    op.save(update_fields=["result_payload", "note", "updated_at"])
    profile.auto_operation_id = op.pk
    profile.save(update_fields=["auto_operation_id", "updated_at"])
    notify_customer(campaign.customer, "درخواست توقف هوشمند ثبت شد",
        "پس از ۱۰۰ کلیک جدید بدون اقدام ثبت‌شده، توقف در صف قرار گرفت. نتیجه هنوز تأیید نشده است.",
        related_campaign_id=campaign.pk)
    dispatch_after_commit(op.pk)


def authorize_smart_pause(campaign, op, *, remote=None):
    """Recheck current consent at claim and before the durable write barrier."""
    marker = (op.result_payload or {}).get("smart_pause")
    if marker is None:
        return
    profile = CampaignSmartManagement.objects.filter(campaign=campaign).first()
    ad = op.advertisement
    if (not isinstance(marker, dict) or not profile or op.action != RemoteAdOperation.Action.PAUSE
            or str(profile.pk) != marker.get("profile_id") or profile.revision != marker.get("revision")
            or profile.auto_operation_id != op.pk
            or str(campaign.customer.user_id) != profile.consent.get("actor_id")
            or not _fresh(ad, timezone.now())
            or not _pause_condition(profile, campaign, ad, ad.remote_status_raw if remote is None else remote)):
        raise ValueError("مجوز یا شرط توقف هوشمند دیگر برقرار نیست.")
    if _single_ad(campaign).pk != ad.pk:
        raise ValueError("هویت تبلیغ تغییر کرده است.")


def on_rule_transition(campaign, rule, result):
    profile = CampaignSmartManagement.objects.filter(campaign=campaign, mode__in=[Mode.SUGGEST, Mode.AUTO]).first()
    if (profile and result.outcome == automation.Outcome.MATCHED and result.reason in REASON_TEXT
            and rule.decisions.filter(outcome=automation.Outcome.MATCHED, reason=result.reason,
                created_at__gte=timezone.now()-timedelta(hours=24)).count() <= 1):
        notify_customer(campaign.customer, REASON_TITLES[result.reason],
                        REASON_TEXT[result.reason], related_campaign_id=campaign.pk)


def panel_context(campaign):
    profile = CampaignSmartManagement.objects.filter(campaign=campaign).first()
    mode = profile.mode if profile else Mode.OFF
    rules = list(campaign.automation_rules.filter(enabled=True, kind__in=PRESETS))
    last = max((r.last_evaluated_at for r in rules if r.last_evaluated_at), default=None)
    suggestions = [{"title": REASON_TITLES[r.last_reason], "body": REASON_TEXT[r.last_reason],
                    "budget": r.kind == Kind.LOW_REMAINING}
                   for r in rules if r.last_outcome == automation.Outcome.MATCHED
                   and r.last_reason in REASON_TEXT and r.last_evaluated_at
                   and r.last_evaluated_at >= timezone.now()-automation.MAX_AGE
                   and r.last_evidence.get("observed_at")
                   and _fresh_evidence(r.last_evidence["observed_at"])]
    op = RemoteAdOperation.objects.filter(pk=profile.auto_operation_id,
        advertisement__campaign=campaign).first() if profile and profile.auto_operation_id else None
    eligible = False
    if not campaign.customer_hidden_at and campaign.status in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED}:
        try:
            _identity(campaign, _single_ad(campaign))
            eligible = True
        except ValueError:
            pass
    return {"smart_visible": eligible or bool(profile and mode != Mode.OFF),
            "smart_mode": mode, "smart_enabled": getattr(settings, "GRAMADS_CAMPAIGN_MONITORING_ENABLED", False),
            "smart_eligible": eligible, "smart_auto_available": automatic_available() and eligible and campaign.status == Campaign.Status.ACTIVE,
            "smart_last": last, "smart_suggestions": suggestions, "smart_operation": op,
            "smart_checked": any(r.last_outcome in {automation.Outcome.MATCHED, automation.Outcome.CLEAR}
                and r.last_evidence.get("observed_at") and _fresh_evidence(r.last_evidence["observed_at"]) for r in rules)}


def _fresh_evidence(value):
    from django.utils.dateparse import parse_datetime
    try:
        stamp = parse_datetime(value)
        now = timezone.now()
        return bool(stamp and stamp <= now and now-stamp <= automation.MAX_AGE)
    except (TypeError, ValueError):
        return False
