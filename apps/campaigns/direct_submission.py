"""Customer-authorized direct creation. No order, wallet or central funding.

The signed confirmation binds the displayed budget and exact campaign/account
snapshot. A durable claim is fenced before create; ambiguous writes never replay.
"""
import hashlib
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from apps.campaigns.models import Campaign, DirectCampaignSubmission, CampaignStatusHistory
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder
from apps.notifications.services import notify_customer
from apps.policies.constants import FindingSeverity, TMADS_TERMS_VERSION, POLICY_SUMMARY_VERSION
from apps.policies.models import CampaignPolicyAcceptance, PolicyVersion
from apps.policies.services.preflight import CampaignPolicyPreflight
from apps.telegram_ads.models import APIRequestLog, TelegramAdsConnection, TelegramAdsPlatformCredential, RelatedAccountRequest

logger = logging.getLogger("gramads.diagnostics")
S=DirectCampaignSubmission.State
WAIT=timedelta(minutes=30)
SALT="gramads.direct-submit.v1"
CONSENT="مشتری اجازه ایجاد همین تبلیغ با بودجه نمایش‌داده‌شده از موجودی حساب اختصاصی تلگرام خود را می‌دهد."


class ReviewRequired(ValueError):
    pass


def enabled():
    return bool(getattr(settings,"GRAMADS_DIRECT_SELF_SERVICE_ENABLED",False)
        and settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED
        and settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED)


def is_direct(campaign):
    return bool(campaign.telegram_connection_id and campaign.telegram_connection.connection_type=="customer_owned")


def _fingerprint(c):
    conn=c.telegram_connection
    data={"id":c.pk,"customer":c.customer_id,"project":c.project_id,
        "connection":c.telegram_connection_id,"account":conn.remote_account_id,"token_fingerprint":conn.token_fingerprint,
        "currency":c.budget_currency,"budget":str(c.account_budget_amount),"daily":str(c.account_daily_budget_limit),
        "name":c.name,"objective":c.objective,"destination":c.destination,"placement":c.placement,
        "target_type":c.target_type,"settings":c.ad_settings,"cpm":c.cpm_bid,"start":c.schedule_start,"end":c.schedule_end,
        "targeting":getattr(getattr(c,"targeting",None),"config",{}),
        "creatives":list(c.creatives.order_by("pk").values("id","title","ad_text","cta_label","media","website_photo"))}
    return hashlib.sha256(json.dumps(data,cls=DjangoJSONEncoder,sort_keys=True,ensure_ascii=False,
        separators=(",",":")).encode()).hexdigest()


def _version():
    rows=list(PolicyVersion.objects.filter(is_active=True)[:2])
    if len(rows)!=1:
        raise ReviewRequired("policy_version")
    return rows[0]


def _identity(c):
    conn=c.telegram_connection
    if (not is_direct(c) or conn.customer_id!=c.customer_id or conn.related_account_id
            or conn.status!="connected" or not conn.remote_account_id or not conn.token_fingerprint
            or not conn.encrypted_access_token or conn.currency!=c.budget_currency
            or conn.currency not in {"TON","EUR","XTR"}):
        raise ValueError("connection")
    if (TelegramAdsPlatformCredential.objects.filter(slot="primary",remote_account_id=conn.remote_account_id).exists()
            or RelatedAccountRequest.objects.filter(main_account_id=conn.remote_account_id).exists()
            or RelatedAccountRequest.objects.filter(remote_account_id=conn.remote_account_id).exists()):
        raise ReviewRequired("central_account")
    central=str(getattr(settings,"TELEGRAM_ADS_API_TOKEN","") or "").strip()
    if central and hashlib.sha256(central.encode()).hexdigest()==conn.token_fingerprint:
        raise ReviewRequired("central_account")


def _base(c, *, claimed=False):
    if not enabled():
        raise ValueError("disabled")
    if c.customer_hidden_at or c.customer.is_suspended or not c.customer.user.is_active:
        raise ValueError("customer")
    if c.project_id and c.project.customer_id!=c.customer_id:
        raise ReviewRequired("ownership")
    _identity(c)
    if (c.status!=(Campaign.Status.SUBMITTING if claimed else Campaign.Status.READY_FOR_SUBMISSION)
            or AdvertisingOrder.objects.filter(campaign_id=c.pk).exists() or c.budget_irr or c.daily_cap_irr
            or c.remote_ads.exists()):
        raise ReviewRequired("state")
    if not claimed and (c.status_history.filter(to_status__in=["submitting","awaiting_telegram","reconciliation","active"]).exists()
            or APIRequestLog.objects.filter(operation__in=["create_ad","create_ad_receipt"],meta__campaign_id=str(c.pk)).exists()):
        raise ReviewRequired("prior_activity")
    amount,daily=c.account_budget_amount,c.account_daily_budget_limit
    if not amount.is_finite() or amount<=0 or not daily.is_finite() or not 0<=daily<=amount:
        raise ValueError("budget")
    creatives=list(c.creatives.all()[:2])
    # This initial lane covers standard Telegram destinations, not media uploads,
    # external sites or scheduling. Existing managed/staff paths remain separate.
    if len(creatives)!=1 or creatives[0].media or creatives[0].website_photo or c.schedule_start or c.schedule_end:
        raise ReviewRequired("scope")
    if any((c.ad_settings or {}).get(k) for k in ("schedule","conversion_event_id","website_name","photo_id","video_id")):
        raise ReviewRequired("scope")
    from apps.operations.autonomous_submission import _destination
    try:
        _destination(c)
    except ValueError:
        raise ReviewRequired("scope") from None


def _policy(c, *, persist):
    run=CampaignPolicyPreflight(c).run(strict=True,persist=persist,context="direct_customer_submit")
    if (not run.submission_ready or run.needs_manual_review or run.policy_version_code!=_version().code
            or any(f.severity!=FindingSeverity.INFO or f.requires_manual_review for f in run.findings)):
        raise ReviewRequired("policy")


def _acceptance(c, job):
    version=_version()
    row=CampaignPolicyAcceptance.objects.filter(pk=job.acceptance_id,campaign=c,customer=c.customer,
        policy_version=version,tmads_terms_version=TMADS_TERMS_VERSION,
        policy_summary_version=POLICY_SUMMARY_VERSION,acceptance_text_fa=CONSENT).first()
    if not row or job.fingerprint!=_fingerprint(c):
        raise ReviewRequired("snapshot_changed")
    return row


def _record(job,state,reason,actor=None):
    job.state,job.reason=state,reason
    job.save(update_fields=["state","reason","updated_at"])
    AuditLog.objects.create(actor=actor,action="campaign.direct_submission."+state,
        entity_type="campaign",entity_id=job.campaign_id,new_state={"job_id":str(job.pk),"reason":reason})


def panel(c):
    if not is_direct(c):
        return {}
    job=DirectCampaignSubmission.objects.filter(campaign=c).first()
    token=""
    reason=REASONS.get(job.reason,"") if job else ""
    if enabled() and c.status==Campaign.Status.READY_FOR_SUBMISSION and (not job or job.state==S.RETRY and not job.write_at):
        try:
            _base(c)
            version=_version()
            token=signing.dumps({"campaign":str(c.pk),"fingerprint":_fingerprint(c),"policy":str(version.pk)},salt=SALT)
        except ValueError as exc:
            reason=REASONS.get(str(exc),"شرایط ارسال مستقیم برقرار نیست.")
    return {"direct_account":True,"direct_job":job,"direct_token":token,
            "direct_enabled":enabled(),"direct_reason":reason}


@transaction.atomic
def enqueue(*, actor, campaign_id, token, request=None):
    customer=getattr(actor,"customer_profile",None)
    if not getattr(actor,"is_authenticated",False) or not actor.is_active or not customer or customer.is_suspended:
        raise PermissionDenied
    c=Campaign.objects.select_for_update().filter(pk=campaign_id,customer=customer).first()
    if not c or not is_direct(c):
        raise PermissionDenied
    job=DirectCampaignSubmission.objects.select_for_update().filter(campaign=c).first()
    if job and job.state in {S.QUEUED,S.RUNNING,S.SENT,S.UNCERTAIN}:
        return job
    if job and (job.state!=S.RETRY or job.write_at):
        raise ValueError("درخواست قبلی نیازمند بررسی است.")
    _base(c)
    if (c.ad_settings or {}).get("terms_accepted") is not True:
        raise ReviewRequired("policy")
    try:
        expected=signing.loads(token,salt=SALT,max_age=900)
    except signing.BadSignature:
        raise ValueError("confirmation_expired") from None
    if expected!={"campaign":str(c.pk),"fingerprint":_fingerprint(c),"policy":str(_version().pk)}:
        raise ValueError("snapshot_changed")
    # The button explicitly authorizes account-native spending; no provider call here.
    acceptance=CampaignPolicyPreflight.record_acceptance(c,request=request,acceptance_text=CONSENT)
    values={"acceptance_id":acceptance.pk,"fingerprint":_fingerprint(c),
        "requested_at":timezone.now(),"claimed_at":None,"write_at":None,"state":S.QUEUED,"reason":"queued"}
    if job:
        for key,value in values.items():
            setattr(job,key,value)
        job.save(update_fields=[*values,"updated_at"])
    else:
        job=DirectCampaignSubmission.objects.create(campaign=c,**values)
    _record(job,S.QUEUED,"queued",actor=actor)
    return job


def require_legacy_lane(c):
    if getattr(settings,"GRAMADS_DIRECT_SELF_SERVICE_ENABLED",False) or DirectCampaignSubmission.objects.filter(campaign=c).exists():
        raise ValueError("ارسال حساب اختصاصی فقط با درخواست صریح مشتری از مسیر مستقیم مجاز است.")


def validate_claim(c,job_id):
    job=DirectCampaignSubmission.objects.select_for_update().filter(pk=job_id,campaign=c,state=S.RUNNING,write_at__isnull=True).first()
    if not job:
        raise ReviewRequired("state")
    if timezone.now()-job.requested_at>WAIT:
        raise ValueError("expired")
    _base(c)
    _acceptance(c,job)
    _policy(c,persist=False)
    return job


def mark_write(c,job_id):
    # Called in the same transaction as SUBMITTING state. Never replay after this point.
    job=validate_claim(c,job_id)
    job.write_at=timezone.now()
    job.save(update_fields=["write_at","updated_at"])


@transaction.atomic
def validate_write(campaign_id,job_id):
    c=Campaign.objects.select_for_update().get(pk=campaign_id)
    job=DirectCampaignSubmission.objects.select_for_update().filter(pk=job_id,campaign=c,state=S.RUNNING,write_at__isnull=False).first()
    if not job:
        raise ReviewRequired("state")
    _base(c,claimed=True)
    _acceptance(c,job)
    _policy(c,persist=False)
    return c


def verify_live_client(c,client,job_id):
    # Explicit customer credentials only. Check the identity and balance on the
    # very same client that will issue createAd, then recheck the durable snapshot.
    from apps.telegram_ads.services.account_connections import _account_snapshot
    import hmac
    if getattr(client,"_uses_platform_token",True) or not getattr(client,"token",None):
        raise ReviewRequired("connection")
    if not hmac.compare_digest(hashlib.sha256(client.token.encode()).hexdigest(),c.telegram_connection.token_fingerprint):
        raise ReviewRequired("connection")
    snapshot=_account_snapshot(client,expected_id=c.telegram_connection.remote_account_id)
    if snapshot["currency"]!=c.budget_currency or snapshot["remaining_budget"]<c.account_budget_amount:
        raise ValueError("budget")
    current=validate_write(c.pk,job_id)
    if current.telegram_connection.token_fingerprint!=c.telegram_connection.token_fingerprint:
        raise ReviewRequired("snapshot_changed")


@transaction.atomic
def _claim(job_id):
    stub=DirectCampaignSubmission.objects.get(pk=job_id)
    c=Campaign.objects.select_for_update().get(pk=stub.campaign_id)
    job=DirectCampaignSubmission.objects.select_for_update().get(pk=job_id)
    if job.state!=S.QUEUED:
        return None
    job.claimed_at=timezone.now()
    job.save(update_fields=["claimed_at","updated_at"])
    _record(job,S.RUNNING,"checking")
    return c


@transaction.atomic
def _finish(job_id,reason,review=False):
    stub=DirectCampaignSubmission.objects.get(pk=job_id)
    c=Campaign.objects.select_for_update().get(pk=stub.campaign_id)
    job=DirectCampaignSubmission.objects.select_for_update().get(pk=job_id)
    if job.state!=S.RUNNING:
        return job.state
    if is_direct(c) and c.status in {Campaign.Status.AWAITING_TELEGRAM,Campaign.Status.ACTIVE,Campaign.Status.PAUSED,Campaign.Status.REJECTED,Campaign.Status.COMPLETED} and c.remote_ads.filter(remote_account_id=c.telegram_connection.remote_account_id).exclude(remote_ad_id="").exists():
        _record(job,S.SENT,"sent")
        notify_customer(c.customer,"تبلیغ به تلگرام ارسال شد","نتیجه نهایی بررسی با تلگرام است.",related_campaign_id=c.pk)
    elif job.write_at or c.status in {Campaign.Status.SUBMITTING,Campaign.Status.RECONCILIATION}:
        if c.status!=Campaign.Status.RECONCILIATION:
            previous=c.status
            c.status=Campaign.Status.RECONCILIATION
            c.save(update_fields=["status","updated_at"])
            CampaignStatusHistory.objects.create(campaign=c,from_status=previous,to_status=c.status,
                note="نتیجه ارسال مستقیم نیازمند تطبیق؛ ارسال مجدد ممنوع")
        _record(job,S.UNCERTAIN,"remote_uncertain")
        notify_customer(c.customer,"نتیجه ارسال نیازمند تطبیق است","تا مشخص شدن نتیجه، دوباره تبلیغ را ارسال نکنید.",related_campaign_id=c.pk)
    else:
        _record(job,S.REVIEW if review else S.RETRY,reason)
        notify_customer(c.customer,"ارسال مستقیم تکمیل نشد",REASONS.get(reason,"شرایط ارسال را بررسی کنید."),related_campaign_id=c.pk)
    return job.state


def process_next():
    now=timezone.now()
    for job_id in list(DirectCampaignSubmission.objects.filter(state=S.RUNNING,claimed_at__lt=now-WAIT)
            .order_by("claimed_at").values_list("pk",flat=True)[:10]):
        _finish(job_id,"interrupted")
    job_id=DirectCampaignSubmission.objects.filter(state=S.QUEUED).order_by("requested_at","pk").values_list("pk",flat=True).first()
    if not job_id:
        return "idle"
    c=_claim(job_id)
    if not c:
        return "idle"
    try:
        # Persist policy evidence before any remote call; claim rechecks under locks.
        with transaction.atomic():
            c=Campaign.objects.select_for_update().get(pk=c.pk)
            validate_claim(c,job_id)
            _policy(c,persist=True)
        from apps.telegram_ads.services.submission import submit_campaign_to_telegram
        submit_campaign_to_telegram(c,direct_job_id=job_id)
        return _finish(job_id,"sent")
    except ReviewRequired as exc:
        return _finish(job_id,str(exc),review=True)
    except Exception:
        logger.warning("Direct submission deferred",extra={"event":"direct_submission_deferred","operation_id":str(job_id)})
        return _finish(job_id,"execution_error")


REASONS={
    "queued":"درخواست شما ثبت شد؛ هنوز تبلیغ ایجاد نشده است.",
    "checking":"شرایط حساب و تبلیغ در حال بررسی است.",
    "disabled":"ارسال مستقیم فعلاً غیرفعال است.",
    "connection":"اتصال حساب اختصاصی نیازمند بررسی است.",
    "customer":"وضعیت حساب کاربری نیازمند بررسی است.",
    "ownership":"مالکیت اطلاعات نیازمند بررسی است.",
    "central_account":"این حساب در مسیر اختصاصی مجاز نیست.",
    "state":"وضعیت کمپین یا سوابق آن نیازمند بررسی است.",
    "prior_activity":"سابقه ارسال قبلی وجود دارد.",
    "budget":"بودجه یا موجودی حساب معتبر نیست.",
    "scope":"این نوع تبلیغ در نسخه فعلی مسیر مستقیم پشتیبانی نمی‌شود.",
    "policy":"اعتبارسنجی محتوا نیازمند بررسی تکمیلی است.",
    "policy_version":"نسخه قوانین نیازمند بررسی است.",
    "snapshot_changed":"اطلاعات یا قوانین پس از تأیید تغییر کرده‌اند.",
    "confirmation_expired":"تأیید منقضی شده است؛ صفحه را دوباره باز کنید.",
    "expired":"زمان پردازش درخواست سپری شد.",
    "interrupted":"پردازش پیش از ارسال متوقف شد.",
    "execution_error":"بررسی حساب یا ارسال کامل نشد؛ وضعیت اتصال و موجودی را بررسی کنید.",
    "sent":"شناسه تبلیغ ثبت شد؛ نتیجه نهایی با تلگرام است.",
    "remote_uncertain":"نتیجه ارسال نامطمئن است؛ ارسال مجدد ممنوع.",
}
