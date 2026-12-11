"""Correct an existing declined ad, with no new ad, allocation or wallet debit.

Only explicitly recognized editorial reasons enter the text-only lane.
No automatic repeat of editAd (it has no documented idempotency key).
"""
import hashlib
import json
import logging
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.html import strip_tags

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer
from apps.finance.native_budget import _identity
from apps.finance.financial_recovery import assert_order_funding
from apps.notifications.services import notify_customer
from apps.policies.constants import FindingSeverity, TMADS_TERMS_VERSION, POLICY_SUMMARY_VERSION
from apps.policies.models import CampaignPolicyAcceptance, PolicyVersion
from apps.policies.services.preflight import CampaignPolicyPreflight
from apps.telegram_ads.services.account_connections import campaign_client
from apps.telegram_ads.services.manage_ad import _audit
from apps.telegram_ads.services.sync import has_financial_lock, _apply_remote_ad_payload, _sync_campaign_from_remote

logger=logging.getLogger("gramads.diagnostics")
MARKER="rejection_recovery_v1"
SALT="gramads.rejection-recovery.v1"
S=RemoteAdOperation.Status
OPEN=(S.PENDING,S.EXECUTING,S.UNCERTAIN)
WAIT=timedelta(minutes=30)
READ_INTERVAL=timedelta(minutes=5)
MAX_READS=5
CONSENT="مشتری اصلاح متن همین تبلیغ و بررسی مجدد آن با اعتبار موجود را تأیید می‌کند؛ بودجه جدیدی تخصیص نمی‌یابد."
EDITORIAL={"editorial requirements","editorial requirement","ad text","ad text formatting","text formatting","excessive punctuation","spelling and grammar"}
RESULT_STATES={"in_review","ready_for_review","declined","active","on_hold","stopped"}


def enabled():
    return bool(getattr(settings,"GRAMADS_REJECTION_RECOVERY_ENABLED",False)
        and settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED)


def _plain(value,limit):
    if not isinstance(value,str):
        return ""
    return " ".join(strip_tags(value[:12000]).split())[:limit]


def reason(raw):
    raw=raw if isinstance(raw,dict) else {}
    info=raw.get("decline_reason")
    info=info if isinstance(info,dict) else {}
    heading=_plain(info.get("text"),300)
    details=_plain(info.get("description_html"),1200)
    key=heading.casefold().strip(" .:")
    if key in EDITORIAL:
        category,label,hint="editorial","اشکال نگارشی یا ساختار متن","متن را روشن، کوتاه، یک‌خطی و بدون نشانه‌گذاری یا ادعای اغراق‌آمیز بنویسید."
    elif any(word in key for word in ("prohibited","illegal","restricted","misleading","deceptive","policy violation")):
        category,label,hint="policy","احتمال مغایرت محتوایی با قوانین","محتوا و مقصد را با قوانین تلگرام تطبیق دهید؛ تغییر ظاهری متن برای دور زدن قوانین کافی نیست."
    elif any(word in key for word in ("destination","landing","channel","website","bot","link")):
        category,label,hint="destination","احتمال ایراد در مقصد تبلیغ","لینک، فعالیت و اطلاعات مقصد و دسترسی کاربران را بررسی کنید."
    elif any(word in key for word in ("language","target","audience")):
        category,label,hint="targeting","احتمال ایراد در زبان یا هدف‌گیری","زبان تبلیغ و مخاطبان انتخاب‌شده را بررسی کنید."
    else:
        category,label,hint="unknown","علت دقیق نیازمند بررسی است","پیام اصلی تلگرام را بررسی کنید؛ علت یا راه‌حل قطعی حدس زده نمی‌شود."
    # The heading allowlist is deliberately narrow, and conflicting details veto it.
    combined=(heading+" "+details).casefold()
    if category=="editorial" and any(w in combined for w in ("prohibited","illegal","restricted","misleading","deceptive","destination","landing page","policy violation","banned")):
        category,label,hint="unknown","علت رد نیازمند بررسی تکمیلی است","توضیح کامل تلگرام و قوانین را بررسی کنید."
    return {"category":category,"label":label,"hint":hint,"original":heading,"details":details}


def _digest(data):
    return hashlib.sha256(json.dumps(data,cls=DjangoJSONEncoder,ensure_ascii=False,
        sort_keys=True,separators=(",",":")).encode()).hexdigest()


def _remote_fingerprint(raw):
    return _digest({k:raw.get(k) for k in ("ad_id","status","text","currency","promote_url",
        "promotion_url","decline_reason","target","title","placement","photo_id","video_id","website_photo_id",
        "schedule","activate_date","deactivate_date","is_paused","cpm","daily_budget_limit")})


def _local_fingerprint(c,ad,creative,identity):
    return _digest({"binding":identity,"name":c.name,"destination":c.destination,"objective":c.objective,
        "placement":c.placement,"target_type":c.target_type,"settings":c.ad_settings,
        "budget":c.budget_irr,"daily":c.daily_cap_irr,"native":c.account_budget_amount,
        "native_daily":c.account_daily_budget_limit,"currency":c.budget_currency,"cpm":c.cpm_bid,
        "schedule":[c.schedule_start,c.schedule_end],"project":c.project_id,
        "creative":[creative.pk,creative.ad_text,creative.title,creative.cta_label],
        "target":{k:v for k,v in (getattr(getattr(c,"targeting",None),"config",{}) or {}).items() if k!="synced_at"},
        "remote":_remote_fingerprint(ad.remote_status_raw)})


def _version():
    versions=list(PolicyVersion.objects.filter(is_active=True)[:2])
    if len(versions)!=1:
        raise ValueError("نسخه قوانین قابل تأیید نیست.")
    return versions[0]


def _owned(c,actor):
    customer=getattr(actor,"customer_profile",None)
    if (not getattr(actor,"is_authenticated",False) or not actor.is_active or not customer
            or customer.pk!=c.customer_id or c.customer.is_suspended or c.customer_hidden_at):
        raise PermissionDenied


def _finance(c,ad):
    if has_financial_lock(c):
        raise ValueError("ابتدا نتیجه مالی سفارش باید تطبیق داده شود.")
    identity=_identity(c,ad)
    if AccountFundingTransfer.objects.filter(Q(order__campaign_id=c.pk)|Q(operation__advertisement__campaign=c)).filter(Q(status__in=["executing","uncertain"])|Q(reconcile_reason="failed_review")).exists():
        raise ValueError("انتقال اعتبار نامطمئن وجود دارد.")
    if identity["type"]=="platform_managed":
        orders=list(AdvertisingOrder.objects.filter(campaign_id=c.pk)[:2])
        if len(orders)!=1 or orders[0].status!=AdvertisingOrder.Status.COMPLETED:
            raise ValueError("سفارش تسویه‌شده یکتا یافت نشد.")
        assert_order_funding(c,orders[0])
        if not CampaignPolicyPreflight.operator_submission_allowed():
            raise ValueError("مجوز عملیات تبلیغاتی برقرار نیست.")
    elif not settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED:
        raise ValueError("حساب اختصاصی فعال نیست.")
    return identity


def _guard(c,ad,actor,*,op=None):
    _owned(c,actor)
    if not enabled() or c.status!=Campaign.Status.REJECTED:
        raise ValueError("تبلیغ در وضعیت قابل اصلاح خودکار نیست.")
    if c.remote_ads.count()!=1 or ad.remote_status!="declined" or not isinstance(ad.remote_status_raw,dict):
        raise ValueError("رد شدن تبلیغ یکتا قابل تأیید نیست.")
    if ad.remote_status_raw.get("status")!="declined" or str(ad.remote_status_raw.get("ad_id"))!=ad.remote_ad_id:
        raise ValueError("شناسه یا وضعیت رد شده معتبر نیست.")
    if reason(ad.remote_status_raw)["category"]!="editorial":
        raise ValueError("علت رد برای اصلاح خودکار متن مناسب نیست.")
    if ad.operations.filter(status__in=OPEN).exclude(pk=op.pk if op else None).exists():
        raise ValueError("عملیات باز یا نامطمئن وجود دارد.")
    identity=_finance(c,ad)
    creatives=list(c.creatives.all()[:2])
    if (len(creatives)!=1 or not creatives[0].ad_text.strip() or creatives[0].media or creatives[0].website_photo
            or c.objective not in {Campaign.Objective.CHANNEL,Campaign.Objective.BOT}
            or c.schedule_start or c.schedule_end or any(ad.remote_status_raw.get(k) for k in
               ("photo_id","video_id","website_photo_id","schedule","activate_date","deactivate_date"))
            or not isinstance(ad.remote_status_raw.get("text"),str)
            or creatives[0].ad_text!=ad.remote_status_raw["text"]
            or ad.remote_status_raw.get("currency")!=identity["currency"]
            or (ad.remote_status_raw.get("promote_url") or ad.remote_status_raw.get("promotion_url"))!=c.destination):
        raise ValueError("محتوا، رسانه یا مقصد به بررسی تکمیلی نیاز دارد.")
    return creatives[0],identity


def _text_checks(c,value):
    from apps.policies.services.text_rules import check_ad_text, check_text_links
    from apps.policies.services.content_rules import scan_prohibited_hints
    if not isinstance(value,str) or not 1<=len(value)<=160 or "\n" in value or "\r" in value:
        raise ValueError("متن باید یک‌خطی و حداکثر ۱۶۰ کاراکتر باشد.")
    findings=check_ad_text(c.target_type,value)+check_text_links(value,c.destination)+scan_prohibited_hints(value,title=c.name)
    if any(f.severity!=FindingSeverity.INFO or f.requires_manual_review for f in findings):
        raise ValueError("متن جدید هنوز دارای هشدار یا مغایرت قوانین است.")


def _policy(c,creative,value):
    _text_checks(c,value)
    # Evaluate the exact proposed content using existing strict validators.
    # A savepoint is always rolled back; original text stays unchanged until
    # an authenticated remote read verifies the edit.
    with transaction.atomic():
        creative.ad_text=value
        creative.save(update_fields=["ad_text","updated_at"])
        run=CampaignPolicyPreflight(c).run(strict=True,persist=False,context="rejection_correction")
        transaction.set_rollback(True)
    creative.refresh_from_db()
    if (not run.submission_ready or run.needs_manual_review or run.policy_version_code!=_version().code
            or any(f.severity!=FindingSeverity.INFO or f.requires_manual_review for f in run.findings)):
        raise ValueError("اعتبارسنجی کامل محتوا نیازمند بررسی است.")


def panel(c,*,actor=None):
    if c.status!=Campaign.Status.REJECTED:
        if c.status==Campaign.Status.AWAITING_TELEGRAM:
            job=ready_review().filter(advertisement__campaign=c).first()
            if job:
                return {"rejection":{"ready":True,"job":job,"label":"متن اصلاح شده؛ تبلیغ آماده بررسی است",
                    "hint":"تلگرام هنوز بررسی را شروع نکرده است. از مدیریت تبلیغ درخواست ارسال برای بررسی ثبت کنید؛ بودجه تازه لازم نیست."}}
        return {}
    ads=list(c.remote_ads.exclude(remote_ad_id="")[:2])
    if not ads:
        review=c.ops_policy_reviews.first()
        return {"rejection":{"internal":True,"original":review.reason_customer_fa if review and review.decision=="reject" else "",
            "label":"رد داخلی یا بدون سند رد تلگرام","hint":"وضعیت مالی و دلیل بررسی داخلی را بررسی کنید."}}
    ad=ads[0]
    data=reason(ad.remote_status_raw) if len(ads)==1 and ad.remote_status=="declined" else reason({})
    data["remote"]=True
    data["observed_at"]=ad.detail_synced_at
    data["job"]=rows().filter(advertisement=ad).first()
    data["financial_pending"]=has_financial_lock(c)
    data["token"]=""
    if actor is not None:
        try:
            creative,identity=_guard(c,ad,actor)
            data["token"]=signing.dumps({"campaign":str(c.pk),"snapshot":_local_fingerprint(c,ad,creative,identity),
                "policy":str(_version().pk)},salt=SALT)
            data["text"]=creative.ad_text
            suggestion=re.sub(r"\s+"," ",creative.ad_text).strip()
            suggestion=re.sub(r"([!?؟!])\1+",r"\1",suggestion)
            if suggestion!=creative.ad_text:
                try:
                    _text_checks(c,suggestion)
                    data["suggestion"]=suggestion
                except ValueError:
                    pass
        except (ValueError,PermissionDenied):
            pass
    return {"rejection":data}


def rows():
    return RemoteAdOperation.objects.filter(action=RemoteAdOperation.Action.REVIEW,result_payload__dispatch=MARKER)


def _set(op,status,stage,note,actor=None,**extra):
    op.status=status
    op.note=note
    op.result_payload={**op.result_payload,"recovery":{**op.result_payload.get("recovery",{}),"stage":stage,**extra}}
    op.save(update_fields=["status","note","result_payload","updated_at"])
    _audit(op,actor,"rejection_"+stage)


@transaction.atomic
def enqueue(campaign_id,*,actor,token,text,request=None):
    c=Campaign.objects.select_for_update().get(pk=campaign_id)
    _owned(c,actor)
    try:
        signed=signing.loads(token,salt=SALT,max_age=900)
    except signing.BadSignature:
        raise ValueError("تأیید منقضی شده است؛ صفحه را دوباره باز کنید.") from None
    if signed.get("campaign")!=str(c.pk):
        raise PermissionDenied
    text=text.strip() if isinstance(text,str) else ""
    key=_digest([str(actor.pk),token,text])
    existing=rows().filter(advertisement__campaign=c,request_payload__request_key=key).first()
    if existing:
        return existing
    ads=list(c.remote_ads.select_for_update()[:2])
    if len(ads)!=1:
        raise ValueError("تبلیغ یکتا یافت نشد.")
    ad=ads[0]
    creative,identity=_guard(c,ad,actor)
    version=_version()
    if signed!={"campaign":str(c.pk),"snapshot":_local_fingerprint(c,ad,creative,identity),"policy":str(version.pk)} or text==creative.ad_text:
        raise ValueError("متن یا وضعیت تغییر نکرده یا تأیید قدیمی است.")
    _policy(c,creative,text)
    acceptance=CampaignPolicyPreflight.record_acceptance(c,request=request,acceptance_text=CONSENT)
    op=RemoteAdOperation.objects.create(advertisement=ad,action=RemoteAdOperation.Action.REVIEW,
        request_payload={"request_key":key,"text":text,"snapshot":signed["snapshot"],"binding":identity,
            "acceptance_id":str(acceptance.pk),"actor_id":str(actor.pk),"policy_id":str(version.pk)},
        result_payload={"dispatch":MARKER,"recovery":{"stage":"queued","reads":0}},
        note="در صف اصلاح متن همین تبلیغ؛ هنوز تغییری ارسال نشده است.")
    _audit(op,actor,"rejection_queued")
    return op


def _locked(pk):
    stub=rows().filter(pk=pk).values("advertisement__campaign_id").first()
    if not stub:
        return None,None,None
    c=Campaign.objects.select_for_update().get(pk=stub["advertisement__campaign_id"])
    op=rows().select_for_update().get(pk=pk)
    ad=TelegramAdvertisement.objects.select_for_update().get(pk=op.advertisement_id)
    return c,op,ad


def _authorize(c,op,ad):
    p=op.request_payload
    actor=get_user_model().objects.filter(pk=p["actor_id"],is_active=True).first()
    creative,identity=_guard(c,ad,actor,op=op)
    version=_version()
    if (op.created_at<timezone.now()-WAIT or p["binding"]!=identity
            or p["snapshot"]!=_local_fingerprint(c,ad,creative,identity)
            or p["policy_id"]!=str(version.pk)
            or not CampaignPolicyAcceptance.objects.filter(pk=p["acceptance_id"],campaign=c,customer=c.customer,
                policy_version=version,tmads_terms_version=TMADS_TERMS_VERSION,
                policy_summary_version=POLICY_SUMMARY_VERSION,acceptance_text_fa=CONSENT).exists()):
        raise ValueError("شرایط تأیید مشتری تغییر کرده است.")
    _policy(c,creative,p["text"])
    return actor


@transaction.atomic
def _claim(pk):
    c,op,ad=_locked(pk)
    if not op or op.status!=S.PENDING:
        return None
    try:
        actor=_authorize(c,op,ad)
    except (ValueError,PermissionDenied):
        _set(op,S.REJECTED,"rejected","شرایط اصلاح برقرار نیست؛ تغییری ارسال نشد.")
        notify_customer(c.customer,"اصلاح تبلیغ انجام نشد",op.note,related_campaign_id=c.pk)
        return None
    _set(op,S.EXECUTING,"preparing","در حال بررسی تبلیغ و حساب",actor)
    return c,op,ad


def _account(client,identity):
    if identity["type"]=="customer_owned":
        if (getattr(client,"_uses_platform_token",True) or not getattr(client,"token",None)
                or hashlib.sha256(client.token.encode()).hexdigest()!=identity["token_fingerprint"]):
            raise ValueError("توکن حساب منطبق نیست.")
    elif getattr(client,"account_id",None)!=identity["account_id"]:
        raise ValueError("مسیر حساب مرتبط منطبق نیست.")
    raw=client.get_account()
    if not isinstance(raw,dict) or str(raw.get("account_id"))!=identity["account_id"] or raw.get("currency")!=identity["currency"]:
        raise ValueError("حساب تلگرام قابل تأیید نیست.")


def _positive(value):
    try:
        d=Decimal(str(value))
        return d.is_finite() and d>0
    except (InvalidOperation,ValueError,TypeError):
        return False


@transaction.atomic
def _mark(pk,remote):
    c,op,ad=_locked(pk)
    if not op or op.status!=S.EXECUTING or op.result_payload["recovery"]["stage"]!="preparing":
        raise ValueError("وضعیت عملیات تغییر کرده است.")
    actor=_authorize(c,op,ad)
    if (not isinstance(remote,dict) or _remote_fingerprint(remote)!=_remote_fingerprint(ad.remote_status_raw)
            or not _positive(remote.get("remaining_budget"))):
        raise ValueError("تبلیغ تغییر کرده یا اعتبار موجود کافی نیست.")
    _set(op,S.EXECUTING,"write_possible","در حال اصلاح متن؛ ارسال مجدد ممنوع",actor)


def _matches(op,raw):
    identity=op.request_payload["binding"]
    return (isinstance(raw,dict) and str(raw.get("ad_id"))==identity["ad_id"]
        and raw.get("currency")==identity["currency"] and raw.get("text")==op.request_payload["text"]
        and raw.get("status") in RESULT_STATES)


@transaction.atomic
def _complete(pk,raw,*,stamp=None,actor=None):
    c,op,ad=_locked(pk)
    if (not op or op.status!=(S.UNCERTAIN if stamp else S.EXECUTING)
            or (stamp and op.updated_at!=stamp) or op.result_payload["recovery"]["stage"]!="write_possible"):
        return False
    creatives=list(c.creatives.all()[:2])
    if (len(creatives)!=1 or c.status!=Campaign.Status.REJECTED
            or _finance(c,ad)!=op.request_payload["binding"]
            or _local_fingerprint(c,ad,creatives[0],op.request_payload["binding"])!=op.request_payload["snapshot"]
            or not _matches(op,raw)
            or any(raw.get(k)!=ad.remote_status_raw.get(k) for k in
                ("title","target","placement","cpm","daily_budget_limit","photo_id","video_id","website_photo_id","schedule"))
            or (raw.get("promote_url") or raw.get("promotion_url"))!=c.destination):
        raise ValueError("نتیجه ویرایش قابل تطبیق نیست.")
    creative=creatives[0]
    creative.ad_text=op.request_payload["text"]
    creative.save(update_fields=["ad_text","updated_at"])
    _apply_remote_ad_payload(ad,raw)
    ad.detail_synced_at=timezone.now()
    ad.save(update_fields=["remote_status","remote_status_raw","placement","promotion_url","detail_synced_at","updated_at"])
    _sync_campaign_from_remote(ad)
    note=("متن اصلاح شد؛ تلگرام دوباره تبلیغ را رد کرده است." if raw["status"]=="declined" else
        "متن اصلاح شد؛ تبلیغ هنوز آماده بررسی است و ارسال جداگانه لازم دارد." if raw["status"]=="ready_for_review" else
        "اصلاح متن تأیید شد؛ وضعیت نهایی را تلگرام تعیین می‌کند.")
    _set(op,S.COMPLETED,"completed",note,actor,remote_status=raw["status"])
    notify_customer(c.customer,"نتیجه اصلاح تبلیغ",note,related_campaign_id=c.pk)
    return True


@transaction.atomic
def _fail(pk,cutoff=None):
    c,op,ad=_locked(pk)
    if not op or op.status!=S.EXECUTING or (cutoff and op.updated_at>cutoff):
        return False
    if op.result_payload["recovery"]["stage"]=="preparing":
        _set(op,S.REJECTED,"rejected","بررسی پیش از ارسال کامل نشد؛ هیچ تغییری ارسال نشد.")
    else:
        _set(op,S.UNCERTAIN,"write_possible","نتیجه اصلاح نامطمئن است؛ ارسال مجدد انجام نمی‌شود.")
    notify_customer(c.customer,"اصلاح تبلیغ کامل نشد",op.note,related_campaign_id=c.pk)
    return True


def execute(pk):
    claimed=_claim(pk)
    if not claimed:
        return False
    c,op,ad=claimed
    try:
        client=campaign_client(c)
        _account(client,op.request_payload["binding"])
        remote=client.get_ad(ad.remote_ad_id,return_target=True)
        _mark(pk,remote)
        # editAd automatically submits for review if existing budget is nonempty.
        # No createAd, increase/decrease budget, transfer, or second review write.
        response=client.edit_advertisement(ad.remote_ad_id,{"text":op.request_payload["text"],"return_target":True})
        if not _matches(op,response):
            raise ValueError("رسید ویرایش منطبق نیست.")
        _account(client,op.request_payload["binding"])
        observed=client.get_ad(ad.remote_ad_id,return_target=True)
        return _complete(pk,observed)
    except Exception:
        logger.warning("Rejection correction deferred",extra={"operation_id":str(pk)})
        _fail(pk)
        return False


def reconcile(pk,*,actor=None):
    with transaction.atomic():
        c,op,ad=_locked(pk)
        if not op or op.status!=S.UNCERTAIN or op.updated_at>timezone.now()-READ_INTERVAL:
            return False
        meta=op.result_payload["recovery"]
        if meta.get("stage")!="write_possible" or meta.get("reads",0)>=MAX_READS:
            return False
        _set(op,S.UNCERTAIN,"write_possible",op.note,actor,reads=meta.get("reads",0)+1)
        stamp=op.updated_at
    try:
        if _finance(c,ad)!=op.request_payload["binding"]:
            return False
        client=campaign_client(c)
        _account(client,op.request_payload["binding"])
        raw=client.get_ad(ad.remote_ad_id,return_target=True)
        return _complete(pk,raw,stamp=stamp,actor=actor)
    except Exception:
        logger.warning("Rejection correction read deferred",extra={"operation_id":str(pk)})
        return False


def process_next():
    now=timezone.now()
    for pk in list(rows().filter(status=S.EXECUTING,updated_at__lte=now-WAIT).order_by("updated_at").values_list("pk",flat=True)[:10]):
        _fail(pk,cutoff=now-WAIT)
    pk=rows().filter(status=S.UNCERTAIN,result_payload__recovery__reads__lt=MAX_READS,
        updated_at__lte=now-READ_INTERVAL).order_by("updated_at").values_list("pk",flat=True).first()
    if pk:
        return "reconciled" if reconcile(pk) else "review"
    pk=rows().filter(status=S.PENDING).order_by("created_at").values_list("pk",flat=True).first()
    return ("completed" if execute(pk) else "review") if pk else "idle"


def summary():
    from django.db.models import Count
    return {"enabled":enabled(),"declined_ads":TelegramAdvertisement.objects.filter(remote_status="declined",
        campaign__status=Campaign.Status.REJECTED).count(),
        "reason_review":review_candidates().count(),
        "counts":{x["status"]:x["count"] for x in rows().values("status").annotate(count=Count("pk"))},
        "ready_for_review":rows().filter(status=S.COMPLETED,result_payload__recovery__remote_status="ready_for_review",
            advertisement__remote_status="ready_for_review").count()}


def notify_decline(campaign,ad):
    """Called only on a persisted status transition, under the campaign lock."""
    report=reason(ad.remote_status_raw)
    notify_customer(campaign.customer,"تبلیغ توسط تلگرام رد شد",
        report["label"]+"؛ "+report["hint"]+" جزئیات و وضعیت مالی را در صفحه کمپین ببینید.",
        level="info",related_campaign_id=campaign.pk)


def review_candidates():
    # No claim that an arbitrary provider reason has a known translation.
    known=sorted(EDITORIAL | {v.title() for v in EDITORIAL})
    return TelegramAdvertisement.objects.filter(remote_status="declined",
        campaign__status=Campaign.Status.REJECTED).filter(
        Q(remote_status_raw__decline_reason__text__isnull=True)
        | ~Q(remote_status_raw__decline_reason__text__in=known)
        | Q(remote_status_raw__decline_reason__description_html__icontains="prohibited")
        | Q(remote_status_raw__decline_reason__description_html__icontains="misleading")
        | Q(remote_status_raw__decline_reason__description_html__icontains="destination")
        | Q(remote_status_raw__decline_reason__description_html__icontains="restricted")
        | Q(remote_status_raw__decline_reason__description_html__icontains="illegal")
        | Q(remote_status_raw__decline_reason__description_html__icontains="deceptive")
        | Q(remote_status_raw__decline_reason__description_html__icontains="landing page")
        | Q(remote_status_raw__decline_reason__description_html__icontains="policy violation")
        | Q(remote_status_raw__decline_reason__description_html__icontains="banned"))


def ready_review():
    return rows().filter(status=S.COMPLETED,result_payload__recovery__remote_status="ready_for_review",
        advertisement__remote_status="ready_for_review")
