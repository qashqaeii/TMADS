"""Fail-closed automation for newly paid, standard managed campaigns.

No remote mutation occurs during the payment request. A durable job is claimed
once, and the existing submission/settlement engine remains authoritative.
"""
import hashlib
import json
import logging
import re
from datetime import timedelta
from urllib.parse import urlsplit, parse_qs

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignAutoSubmission, CampaignStatusHistory
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer
from apps.notifications.services import notify_customer
from apps.policies.constants import FindingSeverity, OperatorAuthorizationState, TMADS_TERMS_VERSION, POLICY_SUMMARY_VERSION
from apps.policies.models import OperatorAdvertisingAuthorization, CampaignPolicyAcceptance, CampaignPolicyEvaluation, PolicyVersion
from apps.policies.services.preflight import CampaignPolicyPreflight
from apps.telegram_ads.models import TelegramAdsConnection

logger = logging.getLogger("gramads.diagnostics")
State = CampaignAutoSubmission.State
MAX_WAIT = timedelta(minutes=30)
STALE_AFTER = timedelta(minutes=30)
AUTO_CONSENT_TEXT = "مشتری اجازه ارسال خودکار همین سفارش به تلگرام را پس از احراز شرایط و بدون تأیید جداگانه مدیر می‌دهد."


class ManualRequired(ValueError):
    pass


def enabled():
    return bool(settings.GRAMADS_AUTO_SUBMISSION_ENABLED
                and settings.TELEGRAM_ADS_WRITE_ENABLED
                and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED
                and settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR > 0
                and settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR > 0)


def fingerprint(campaign, order, acceptance):
    """Bind the decision to exact persisted content, price, consent and account."""
    connection = campaign.telegram_connection
    related = connection.related_account if connection else None
    creatives = list(campaign.creatives.order_by("pk").values(
        "id", "title", "ad_text", "cta_label", "media", "website_photo"))
    targeting = getattr(campaign, "targeting", None)
    quote = order.quote
    data = {
        "campaign": str(campaign.pk), "customer": str(campaign.customer_id),
        "project": str(campaign.project_id or ""), "connection": str(campaign.telegram_connection_id or ""),
        "account": connection.remote_account_id if connection else "",
        "main": related.main_account_id if related else "",
        "related": str(related.pk) if related else "",
        "name": campaign.name, "objective": campaign.objective,
        "destination": campaign.destination, "placement": campaign.placement, "target_type": campaign.target_type,
        "settings": campaign.ad_settings, "creatives": creatives,
        "targeting": targeting.config if targeting else {},
        "budget": campaign.budget_irr, "daily": campaign.daily_cap_irr,
        "cpm": campaign.cpm_bid, "start": campaign.schedule_start, "end": campaign.schedule_end,
        "order": str(order.pk), "total": order.total_irr, "allocation": order.ton_allocation,
        "cost": order.advertising_budget_irr, "fee": order.service_fee_irr,
        "quote": str(quote.pk), "quote_total": quote.locked_total_irr, "quote_payload": quote.payload,
        "acceptance": str(acceptance.pk), "policy": str(acceptance.policy_version_id),
        "terms": acceptance.tmads_terms_version, "summary": acceptance.policy_summary_version,
        "acceptance_text": acceptance.acceptance_text_fa,
    }
    encoded = json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def enqueue_paid(campaign, acceptance):
    # Called inside the existing paid-order transaction, only for new checkout.
    # No broker or remote call; a missed worker tick cannot lose this job.
    if not enabled() or AUTO_CONSENT_TEXT not in acceptance.acceptance_text_fa:
        return None
    order = AdvertisingOrder.objects.filter(campaign_id=campaign.pk, customer=campaign.customer,
                                             status=AdvertisingOrder.Status.PAID).first()
    if not order or campaign.status != Campaign.Status.PENDING_REVIEW:
        return None
    job, created = CampaignAutoSubmission.objects.get_or_create(campaign=campaign, defaults={
        "order_id": order.pk, "acceptance_id": acceptance.pk,
        "fingerprint": fingerprint(campaign, order, acceptance),
    })
    if created:
        AuditLog.objects.create(actor=None, action="campaign.auto_submission.queued",
            entity_type="campaign", entity_id=campaign.pk, new_state={"job_id":str(job.pk)})
    return job


def _destination(campaign):
    try:
        p = urlsplit(campaign.destination if "://" in campaign.destination else "https://" + campaign.destination)
        if (p.scheme not in {"http", "https"} or p.netloc.lower() not in {"t.me", "telegram.me", "www.t.me", "www.telegram.me"}
                or p.fragment or not re.fullmatch(r"/[A-Za-z0-9_]{4,32}/?", p.path)):
            raise ValueError
        username = p.path.strip("/")
        kind = campaign.objective
        if kind not in {Campaign.Objective.BOT, Campaign.Objective.CHANNEL}:
            raise ValueError
        if p.query:
            q = parse_qs(p.query, strict_parsing=True, keep_blank_values=True)
            if kind != Campaign.Objective.BOT or set(q) != {"start"} or len(q["start"]) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", q["start"][0]):
                raise ValueError
        return kind, "@" + username
    except (ValueError, TypeError, AttributeError):
        raise ManualRequired("destination_scope") from None


def verify_destination(campaign, client):
    kind, username = _destination(campaign)
    data = client.resolve_target_bot(username) if kind == Campaign.Objective.BOT else client.resolve_target_channel(username)
    key = "bot_id" if kind == Campaign.Objective.BOT else "channel_id"
    value = data.get(key) if isinstance(data, dict) else None
    if type(value) is not int or not value or (kind == Campaign.Objective.BOT and value < 0):
        raise ManualRequired("destination_unverified")


def _authorization(*, lock=False):
    qs = OperatorAdvertisingAuthorization.objects.filter(is_current=True)
    if lock:
        qs = qs.select_for_update()
    rows = list(qs[:2])
    if (len(rows) != 1 or rows[0].state != OperatorAuthorizationState.APPROVED
            or not rows[0].documented_basis.strip()):
        raise ManualRequired("operator_authorization")


def _acceptance(campaign, job):
    versions = list(PolicyVersion.objects.filter(is_active=True)[:2])
    if len(versions) != 1:
        raise ManualRequired("policy_version")
    version = versions[0]
    acceptance = CampaignPolicyAcceptance.objects.filter(
        pk=job.acceptance_id, campaign=campaign, customer=campaign.customer,
        tmads_terms_version=TMADS_TERMS_VERSION, policy_summary_version=POLICY_SUMMARY_VERSION,
        policy_version=version,
    ).first()
    if not acceptance or AUTO_CONSENT_TEXT not in acceptance.acceptance_text_fa:
        raise ManualRequired("consent_changed")
    return acceptance, version


def _local_guard(campaign, order, job):
    if not enabled():
        raise ManualRequired("disabled")
    if timezone.now()-job.created_at > MAX_WAIT:
        raise ManualRequired("queue_expired")
    if campaign.customer_hidden_at or campaign.customer.is_suspended or not campaign.customer.user.is_active:
        raise ManualRequired("customer_ineligible")
    if campaign.project_id and campaign.project.customer_id != campaign.customer_id:
        raise ManualRequired("ownership")
    if campaign.ops_policy_reviews.exists():
        raise ManualRequired("human_review_exists")
    if (order.pk != job.order_id or order.customer_id != campaign.customer_id
            or order.campaign_id != campaign.pk or not 0 < order.total_irr <= settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR):
        raise ManualRequired("order_limit")
    if campaign.remote_ads.exists() or AccountFundingTransfer.objects.filter(order=order).exists():
        raise ManualRequired("prior_remote_activity")
    if campaign.status_history.filter(to_status__in=[
        Campaign.Status.SUBMITTING, Campaign.Status.AWAITING_TELEGRAM,
        Campaign.Status.RECONCILIATION, Campaign.Status.ACTIVE,
    ]).exists():
        raise ManualRequired("prior_submission")
    connection = campaign.telegram_connection
    related = connection.related_account if connection else None
    if (not connection or connection.connection_type != TelegramAdsConnection.Type.PLATFORM_MANAGED
            or connection.customer_id != campaign.customer_id or connection.status != "connected"
            or connection.currency != "TON" or not related or related.status != "provisioned"
            or related.customer_id != campaign.customer_id or not related.consent_at
            or not related.main_account_id or not related.remote_account_id
            or related.main_account_id == related.remote_account_id
            or related.remote_account_id != connection.remote_account_id):
        raise ManualRequired("account_binding")
    kind, _ = _destination(campaign)
    flags = campaign.ad_settings or {}
    required = ["terms_accepted", "destination_rights_confirmed"]
    required += ["bot_functional_confirmed"] if kind == Campaign.Objective.BOT else ["channel_active_confirmed", "profile_complete_confirmed"]
    if any(flags.get(k) is not True for k in required):
        raise ManualRequired("destination_confirmation")
    creatives = list(campaign.creatives.all()[:2])
    if len(creatives) != 1 or creatives[0].media or creatives[0].website_photo:
        raise ManualRequired("creative_scope")
    if any(flags.get(k) for k in ("photo_id", "video_id", "website_name", "conversion_event_id", "schedule")) or campaign.schedule_start or campaign.schedule_end:
        raise ManualRequired("advanced_scope")
    acceptance, version = _acceptance(campaign, job)
    if fingerprint(campaign, order, acceptance) != job.fingerprint:
        raise ManualRequired("snapshot_changed")
    return version


def _policy_pass(campaign, version):
    result = CampaignPolicyPreflight(campaign).run(strict=True, context="system_auto_approve")
    if (result.policy_version_code != version.code or not result.submission_ready or result.needs_manual_review
            or any(f.severity != FindingSeverity.INFO or f.requires_manual_review for f in result.findings)):
        raise ManualRequired("policy_review")
    return result


def _record(job, state, reason):
    job.state, job.reason = state, reason
    job.save(update_fields=["state", "reason", "updated_at"])
    AuditLog.objects.create(actor=None, action="campaign.auto_submission."+state,
        entity_type="campaign", entity_id=job.campaign_id, new_state={"job_id":str(job.pk), "reason":reason})


@transaction.atomic
def _claim_job(job_id):
    stub = CampaignAutoSubmission.objects.filter(pk=job_id).values("campaign_id").first()
    if not stub:
        return False
    campaign = Campaign.objects.select_for_update().get(pk=stub["campaign_id"])
    job = CampaignAutoSubmission.objects.select_for_update().get(pk=job_id)
    if job.state != State.QUEUED:
        return False
    if campaign.status != Campaign.Status.PENDING_REVIEW or campaign.ops_policy_reviews.exists():
        _record(job, State.CLOSED, "handled_elsewhere")
        return False
    job.claimed_at = timezone.now()
    job.save(update_fields=["claimed_at", "updated_at"])
    _record(job, State.RUNNING, "checking")
    return True


@transaction.atomic
def _approve(job_id):
    stub = CampaignAutoSubmission.objects.get(pk=job_id)
    campaign = Campaign.objects.select_for_update().get(pk=stub.campaign_id)
    job = CampaignAutoSubmission.objects.select_for_update().get(pk=job_id)
    if job.state != State.RUNNING or job.approved_at or campaign.status != Campaign.Status.PENDING_REVIEW:
        raise ManualRequired("state_changed")
    from apps.operations.review import review_payment_order
    order = review_payment_order(campaign, lock=True)
    version = _local_guard(campaign, order, job)
    _authorization(lock=True)
    used = CampaignAutoSubmission.objects.filter(approved_at__gte=timezone.now()-timedelta(hours=24)).aggregate(
        total=Sum("approved_total_irr"))["total"] or 0
    if used + order.total_irr > settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR:
        raise ManualRequired("daily_limit")
    result = _policy_pass(campaign, version)
    job.evaluation_id = result.evaluation_id
    job.policy_version_code = version.code
    job.approved_at = timezone.now()
    job.approved_total_irr = order.total_irr
    job.reason = "approved"
    job.save(update_fields=["evaluation_id","policy_version_code","approved_at","approved_total_irr","reason","updated_at"])
    campaign.status = Campaign.Status.READY_FOR_SUBMISSION
    campaign.save(update_fields=["status","updated_at"])
    from apps.telegram_ads.services.submission_guard import require_submission_order
    require_submission_order(campaign, lock=True)
    CampaignStatusHistory.objects.create(campaign=campaign, from_status=Campaign.Status.PENDING_REVIEW,
        to_status=campaign.status, note="تأیید اولیه سیستمی؛ هنوز به تلگرام ارسال نشده است")
    AuditLog.objects.create(actor=None, action="campaign.system_approved", entity_type="campaign",
        entity_id=campaign.pk, new_state={"job_id":str(job.pk), "evaluation_id":str(job.evaluation_id),
        "policy_version":version.code,"total_irr":order.total_irr})
    return campaign


def _evidence(campaign, job):
    if not job.approved_at or not job.evaluation_id or not job.policy_version_code:
        return False
    return CampaignPolicyEvaluation.objects.filter(pk=job.evaluation_id, campaign=campaign,
        policy_version__code=job.policy_version_code, policy_version__is_active=True,
        context_trigger="system_auto_approve", submission_ready=True,
        blocked_count=0, review_count=0, warning_count=0).exists() and not CampaignPolicyEvaluation.objects.filter(
            pk=job.evaluation_id, findings__severity=FindingSeverity.UNKNOWN).exists() and not CampaignPolicyEvaluation.objects.filter(
            pk=job.evaluation_id, findings__requires_manual_review=True).exists()


@transaction.atomic
def validate_write(campaign_id, job_id):
    """Recheck the exact paid snapshot and permission before each remote mutation."""
    from apps.telegram_ads.services.submission_guard import require_submission_order
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    job = CampaignAutoSubmission.objects.select_for_update().get(pk=job_id, campaign=campaign)
    order = require_submission_order(campaign, claimed=True, lock=True)
    if (not enabled() or job.state != State.RUNNING or not _evidence(campaign, job)
            or campaign.customer_hidden_at or campaign.customer.is_suspended or not campaign.customer.user.is_active
            or campaign.ops_policy_reviews.exists() or order.pk != job.order_id
            or not 0 < order.total_irr <= settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR
            or order.total_irr != job.approved_total_irr):
        raise ManualRequired("approval_changed")
    acceptance, version = _acceptance(campaign, job)
    if version.code != job.policy_version_code or fingerprint(campaign, order, acceptance) != job.fingerprint:
        raise ManualRequired("snapshot_changed")
    connection = campaign.telegram_connection
    related = connection.related_account if connection else None
    if (not connection or connection.customer_id != campaign.customer_id
            or connection.connection_type != TelegramAdsConnection.Type.PLATFORM_MANAGED
            or connection.status != "connected" or connection.currency != "TON"
            or not related or related.customer_id != campaign.customer_id or related.status != "provisioned"
            or related.remote_account_id != connection.remote_account_id or not related.consent_at):
        raise ManualRequired("account_binding")
    _authorization(lock=True)
    used = CampaignAutoSubmission.objects.filter(approved_at__gte=timezone.now()-timedelta(hours=24)).aggregate(
        total=Sum("approved_total_irr"))["total"] or 0
    if used > settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR:
        raise ManualRequired("daily_limit")
    return campaign


def has_system_approval(campaign):
    # Used for subsequent legitimate campaign operations, not to authorize a new create.
    job = CampaignAutoSubmission.objects.filter(campaign=campaign, state__in=[State.SENT, State.UNCERTAIN, State.RUNNING]).first()
    return bool(job and campaign.status not in {Campaign.Status.PENDING_REVIEW, Campaign.Status.READY_FOR_SUBMISSION}
                and _evidence(campaign, job))


def require_manual_lane(campaign):
    if CampaignAutoSubmission.objects.filter(campaign=campaign, state=State.RUNNING).exists():
        raise ValueError("پردازش سیستمی در جریان است؛ ابتدا نتیجه مشخص شود.")


def validate_claim(campaign, order, job_id):
    # Invoked under campaign/order locks both before and after external reads.
    job = CampaignAutoSubmission.objects.select_for_update().filter(pk=job_id, campaign=campaign, state=State.RUNNING).first()
    if not job or not _evidence(campaign, job):
        raise ManualRequired("approval_missing")
    version = _local_guard(campaign, order, job)
    _authorization(lock=True)
    if job.policy_version_code != version.code or job.approved_total_irr != order.total_irr:
        raise ManualRequired("approval_changed")
    used = CampaignAutoSubmission.objects.filter(approved_at__gte=timezone.now()-timedelta(hours=24)).aggregate(
        total=Sum("approved_total_irr"))["total"] or 0
    if used > settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR:
        raise ManualRequired("daily_limit")
    # Fresh, non-persisted policy check; warnings and unknowns are not auto-approved.
    run = CampaignPolicyPreflight(campaign).run(strict=True, persist=False, context="system_auto_claim")
    if (run.policy_version_code != version.code or not run.submission_ready or run.needs_manual_review
            or any(f.severity != FindingSeverity.INFO or f.requires_manual_review for f in run.findings)):
        raise ManualRequired("policy_changed")


@transaction.atomic
def _finish(job_id, reason):
    stub = CampaignAutoSubmission.objects.get(pk=job_id)
    campaign = Campaign.objects.select_for_update().get(pk=stub.campaign_id)
    job = CampaignAutoSubmission.objects.select_for_update().get(pk=job_id)
    if job.state != State.RUNNING:
        return job.state
    if campaign.status == Campaign.Status.SUBMITTING:
        # A crash could have occurred after funding/create. No replay or release.
        campaign.status = Campaign.Status.RECONCILIATION
        campaign.save(update_fields=["status","updated_at"])
        CampaignStatusHistory.objects.create(campaign=campaign, from_status=Campaign.Status.SUBMITTING,
            to_status=campaign.status, note="پردازش خودکار قطع شد؛ ارسال مجدد ممنوع تا تطبیق")
    if campaign.status == Campaign.Status.RECONCILIATION:
        _record(job, State.UNCERTAIN, "remote_uncertain")
        notify_customer(campaign.customer,"نتیجه ارسال نیازمند بررسی است",
            "درخواست دوباره ارسال نمی‌شود تا نتیجه قبلی مشخص شود.", related_campaign_id=campaign.pk)
    elif campaign.status in {Campaign.Status.AWAITING_TELEGRAM, Campaign.Status.ACTIVE, Campaign.Status.PAUSED,
        Campaign.Status.REJECTED, Campaign.Status.COMPLETED} and campaign.remote_ads.exclude(remote_ad_id="").exists():
        _record(job, State.SENT, "remote_id_recorded")
        notify_customer(campaign.customer,"تبلیغ به تلگرام ارسال شد",
            "نتیجه نهایی بررسی تبلیغ توسط تلگرام مشخص می‌شود.", related_campaign_id=campaign.pk)
    elif campaign.status in {Campaign.Status.PENDING_REVIEW, Campaign.Status.READY_FOR_SUBMISSION}:
        if campaign.status == Campaign.Status.READY_FOR_SUBMISSION and not campaign.ops_policy_reviews.exists():
            campaign.status = Campaign.Status.PENDING_REVIEW
            campaign.save(update_fields=["status","updated_at"])
            CampaignStatusHistory.objects.create(campaign=campaign, from_status=Campaign.Status.READY_FOR_SUBMISSION,
                to_status=campaign.status, note="ارسال سیستمی انجام نشد؛ بررسی انسانی لازم است")
        _record(job, State.MANUAL, reason)
        notify_customer(campaign.customer,"سفارش در انتظار بررسی",
            "بررسی تکمیلی لازم است؛ نیازی به پرداخت یا ثبت مجدد نیست.", related_campaign_id=campaign.pk)
    else:
        _record(job, State.CLOSED, "handled_elsewhere")
    return job.state


def process_next():
    # Always fence interrupted claims, even when the write feature is disabled.
    stale = list(CampaignAutoSubmission.objects.filter(state=State.RUNNING,
        claimed_at__lt=timezone.now()-STALE_AFTER).order_by("claimed_at").values_list("pk", flat=True)[:10])
    for job_id in stale:
        _finish(job_id, "worker_interrupted")
    job_id = CampaignAutoSubmission.objects.filter(state=State.QUEUED).order_by("created_at","pk").values_list("pk",flat=True).first()
    if not job_id or not _claim_job(job_id):
        return "idle"
    try:
        campaign = _approve(job_id)
        from apps.telegram_ads.services.submission import submit_campaign_to_telegram
        submit_campaign_to_telegram(campaign, automatic_job_id=job_id)
        return _finish(job_id, "sent")
    except ManualRequired as exc:
        return _finish(job_id, str(exc))
    except Exception:
        logger.exception("autonomous campaign requires review", extra={"event":"auto_submission_review","operation_id":str(job_id)})
        return _finish(job_id, "execution_error")


REASONS = {
    "disabled":"ارسال خودکار غیرفعال است.",
    "queue_expired":"زمان مجاز پردازش خودکار سپری شده است.",
    "customer_ineligible":"وضعیت حساب مشتری نیازمند بررسی است.",
    "ownership":"ارتباط مالکیت اطلاعات نیازمند بررسی است.",
    "human_review_exists":"تصمیم انسانی قبلی ثبت شده است.",
    "order_limit":"سفارش یا سقف مبلغ مجاز نیازمند بررسی است.",
    "prior_remote_activity":"سابقه ارتباط یا انتقال اعتبار وجود دارد.",
    "prior_submission":"سابقه ارسال وجود دارد.",
    "account_binding":"اتصال حساب مرتبط قابل تأیید نیست.",
    "destination_scope":"نوع مقصد خارج از محدوده اجرای خودکار است.",
    "destination_confirmation":"تأییدهای لازم مقصد کامل نیست.",
    "destination_unverified":"شناسه مقصد توسط تلگرام تأیید نشد.",
    "creative_scope":"رسانه یا ساختار محتوا نیازمند بررسی است.",
    "advanced_scope":"تنظیمات پیشرفته نیازمند بررسی است.",
    "policy_version":"نسخه سیاست یکتا و فعال نیست.",
    "consent_changed":"پذیرش نسخه فعلی قوانین قابل تأیید نیست.",
    "snapshot_changed":"محتوا، مبلغ یا اتصال پس از پرداخت تغییر کرده است.",
    "operator_authorization":"مجوز مستند عملیات تجاری برقرار نیست.",
    "daily_limit":"سقف مجموع تأییدهای ۲۴ ساعت اخیر تکمیل شده است.",
    "policy_review":"اعتبارسنجی دارای هشدار، مورد نامشخص یا نیازمند بررسی است.",
    "policy_changed":"نتیجه اعتبارسنجی تغییر کرده است.",
    "approval_missing":"سند معتبر تأیید سیستمی یافت نشد.",
    "approval_changed":"شرایط تأیید سیستمی تغییر کرده است.",
    "remote_uncertain":"نتیجه ارسال یا انتقال اعتبار نیازمند تطبیق است؛ ارسال مجدد نکنید.",
    "worker_interrupted":"پردازش متوقف شد؛ درخواست مجدد خودکار انجام نمی‌شود.",
    "execution_error":"پردازش کامل نشد؛ علت در گزارش خصوصی قابل بررسی است.",
    "state_changed":"وضعیت سفارش تغییر کرده است.",
    "handled_elsewhere":"سفارش از مسیر دیگری بررسی شده است.",
    "customer_cancelled":"سفارش لغو و رزرو آزاد شد؛ ارسال انجام نمی‌شود.",
    "checking":"در حال بررسی شرایط سفارش.",
    "approved":"تأیید اولیه ثبت شده؛ هنوز ارسال قطعی نشده است.",
    "remote_id_recorded":"شناسه تبلیغ ثبت شده؛ تأیید نهایی با تلگرام است.",
}


def manager_context(campaign):
    job = CampaignAutoSubmission.objects.filter(campaign=campaign).first()
    return {"auto_job":job, "auto_job_reason": REASONS.get(job.reason, "نیازمند بررسی.") if job else ""}
