"""Account-native budget changes with explicit consent and durable write fencing.

No IRR conversion, wallet mutation or central funding in this lane.
A managed decrease returns credit to the related Telegram account only.
"""
import hashlib
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer
from apps.notifications.services import notify_customer
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsPlatformCredential
from apps.telegram_ads.services.account_connections import campaign_client
from apps.telegram_ads.services.manage_ad import Action, Status, OPEN, _audit, _checked_remote
from apps.telegram_ads.services.sync import has_financial_lock, _apply_remote_ad_payload, _sync_campaign_from_remote

logger=logging.getLogger("gramads.diagnostics")
MARKER="native_budget_v1"
SALT="gramads.native-budget.v1"
PREFIX="native:"
WAIT=timedelta(minutes=30)
RETRY=timedelta(minutes=5)
MAX_READS=5
CURRENCIES={"TON":Decimal(".01"),"EUR":Decimal(".01"),"XTR":Decimal("1")}
ACTIONS=(Action.INCREASE_BUDGET,Action.DECREASE_BUDGET)


def configured():
    return bool(getattr(settings,"GRAMADS_NATIVE_BUDGET_ENABLED",False))


def is_direct(c):
    return bool(c.telegram_connection_id and c.telegram_connection.connection_type=="customer_owned")


def enabled(c,action):
    if not (settings.TELEGRAM_ADS_WRITE_ENABLED and settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED):
        return False
    if is_direct(c):
        return bool(configured() and settings.TELEGRAM_ADS_CUSTOMER_OWNED_ENABLED and action in ACTIONS)
    return bool(action==Action.DECREASE_BUDGET and getattr(settings,"GRAMADS_AUTO_MANAGED_DECREASE_ENABLED",False)
                and c.telegram_connection_id and c.telegram_connection.connection_type=="platform_managed")


def amount(value,currency,*,positive=True):
    try:
        d=Decimal(str(value))
        if (currency not in CURRENCIES or not d.is_finite() or d<0 or (positive and d==0)
                or d>Decimal("99999999") or d!=d.quantize(CURRENCIES[currency])):
            raise ValueError
        return d
    except (InvalidOperation,ValueError,TypeError):
        raise ValueError("مبلغ یا دقت ارز معتبر نیست.") from None


def balance(value):
    try:
        d=Decimal(str(value))
        if not d.is_finite() or d<0:
            raise ValueError
        return d
    except (InvalidOperation,ValueError,TypeError):
        raise ValueError("مانده معتبر از تلگرام دریافت نشد.") from None


def binding(c,ad):
    conn=c.telegram_connection
    related=conn.related_account if conn else None
    return {"campaign_id":str(c.pk),"customer_id":str(c.customer_id),"connection_id":str(c.telegram_connection_id or ""),
        "type":conn.connection_type if conn else "", "account_id":conn.remote_account_id if conn else "",
        "currency":conn.currency if conn else "", "token_fingerprint":conn.token_fingerprint if conn else "",
        "main_id":related.main_account_id if related else "", "related_id":str(related.pk) if related else "",
        "ad_pk":str(ad.pk),"ad_id":ad.remote_ad_id,"ad_account_id":ad.remote_account_id}


def _identity(c,ad):
    conn=c.telegram_connection
    if (not conn or conn.customer_id!=c.customer_id or conn.status!="connected"
            or conn.currency not in CURRENCIES or not conn.remote_account_id
            or ad.campaign_id!=c.pk or not ad.remote_ad_id.isdigit() or len(ad.remote_ad_id)>20
            or ad.remote_account_id!=conn.remote_account_id
            or (c.project_id and c.project.customer_id!=c.customer_id)):
        raise ValueError("مالکیت یا اتصال تبلیغ قابل تأیید نیست.")
    if is_direct(c):
        if (conn.related_account_id or not conn.encrypted_access_token or not conn.token_fingerprint
                or AdvertisingOrder.objects.filter(campaign_id=c.pk).exists()
                or c.budget_irr or c.daily_cap_irr
                or TelegramAdsPlatformCredential.objects.filter(slot="primary",remote_account_id=conn.remote_account_id).exists()
                or RelatedAccountRequest.objects.filter(main_account_id=conn.remote_account_id).exists()
                or RelatedAccountRequest.objects.filter(remote_account_id=conn.remote_account_id).exists()):
            raise ValueError("حساب اختصاصی با مسیر مالی یا حساب مرکزی تداخل دارد.")
        central=str(getattr(settings,"TELEGRAM_ADS_API_TOKEN","") or "").strip()
        if central and hashlib.sha256(central.encode()).hexdigest()==conn.token_fingerprint:
            raise ValueError("حساب مرکزی در این مسیر مجاز نیست.")
    else:
        related=conn.related_account
        if (conn.connection_type!="platform_managed" or conn.currency!="TON" or not related
                or related.customer_id!=c.customer_id or related.status!="provisioned" or not related.consent_at
                or not related.main_account_id or related.main_account_id==conn.remote_account_id
                or related.remote_account_id!=conn.remote_account_id
                or not AdvertisingOrder.objects.filter(campaign_id=c.pk,customer=c.customer,status="completed").exists()
                or AdvertisingOrder.objects.filter(campaign_id=c.pk).exclude(customer=c.customer).exists()):
            raise ValueError("مالکیت یا تسویه حساب مدیریت‌شده نیازمند بررسی است.")
    return binding(c,ad)


def _guard(c,ad,actor,action,*,check_gate=True):
    customer=getattr(actor,"customer_profile",None)
    if (not getattr(actor,"is_authenticated",False) or not actor.is_active or not customer
            or customer.pk!=c.customer_id or c.customer.is_suspended or c.customer_hidden_at):
        raise PermissionDenied
    if check_gate and not enabled(c,action):
        raise ValueError("اجرای خودکار تغییر اعتبار فعال نیست.")
    if action not in ACTIONS or (not is_direct(c) and action!=Action.DECREASE_BUDGET):
        raise ValueError("نوع عملیات معتبر نیست.")
    if has_financial_lock(c) or c.status not in {Campaign.Status.ACTIVE,Campaign.Status.PAUSED}:
        raise ValueError("وضعیت تبلیغ یا تسویه نیازمند بررسی است.")
    identity=_identity(c,ad)
    if action==Action.DECREASE_BUDGET:
        # Conservative local observation: require a recorded transition into
        # paused state at least ten minutes ago, plus the provider's live state.
        last=c.status_history.first()
        if (c.status!=Campaign.Status.PAUSED or not last or last.to_status!=Campaign.Status.PAUSED
                or last.created_at>timezone.now()-timedelta(minutes=10)):
            raise ValueError("برای کاهش اعتبار، توقف ثبت‌شده حداقل ده دقیقه لازم است.")
    return identity


def is_native_token(token):
    return isinstance(token,str) and token.startswith(PREFIX)


def preview(c,ad,actor,action,value):
    identity=_guard(c,ad,actor,action)
    currency=identity["currency"]
    delta=amount(value,currency)
    if action==Action.DECREASE_BUDGET and delta>balance(ad.remote_status_raw.get("remaining_budget")):
        raise ValueError("مبلغ بیشتر از مانده گزارش‌شده تبلیغ است.")
    data={"native":True,"automatic_execution":True,"action":action,"amount_native":str(delta),
          "currency":currency,"consent_binding":identity,"customer_id":str(c.customer_id),
          "campaign_id":str(c.pk),"ad_id":str(ad.pk),"actor_id":str(actor.pk),
          "managed_credit_only":not is_direct(c)}
    return data,PREFIX+signing.dumps(data,salt=SALT,compress=True)


def rows():
    return RemoteAdOperation.objects.filter(action__in=ACTIONS,result_payload__dispatch=MARKER)


def confirm(c,actor,token):
    # Caller owns campaign lock. Replay returns original operation, no new write.
    try:
        data=signing.loads(token[len(PREFIX):],salt=SALT,max_age=300)
    except signing.BadSignature:
        raise ValueError("پیش‌نمایش منقضی یا نامعتبر است.") from None
    customer=getattr(actor,"customer_profile",None)
    if (not getattr(actor,"is_authenticated",False) or not actor.is_active or not customer
            or customer.pk!=c.customer_id or customer.is_suspended or c.customer_hidden_at
            or data.get("campaign_id")!=str(c.pk) or data.get("actor_id")!=str(actor.pk)):
        raise PermissionDenied
    ads=list(c.remote_ads.exclude(remote_ad_id="")[:2])
    if len(ads)!=1:
        raise ValueError("تبلیغ متصل یکتا یافت نشد.")
    ad=ads[0]
    key=salted_hmac(SALT,token).hexdigest()
    previous=rows().filter(advertisement=ad,request_payload__proposal_key=key).first()
    if previous:
        return previous
    identity=_guard(c,ad,actor,data.get("action"))
    if (data.get("consent_binding")!=identity or data.get("currency")!=identity["currency"]
            or data.get("ad_id")!=str(ad.pk) or data.get("customer_id")!=str(c.customer_id)
            or data.get("managed_credit_only")!= (not is_direct(c)) or data.get("native") is not True):
        raise ValueError("اطلاعات حساب یا پیش‌نمایش تغییر کرده است.")
    amount(data.get("amount_native"),identity["currency"])
    if ad.operations.filter(status__in=OPEN).exists():
        raise ValueError("یک عملیات باز یا نامطمئن وجود دارد.")
    op=RemoteAdOperation.objects.create(advertisement=ad,action=data["action"],
        request_payload={**data,"proposal_key":key},
        result_payload={"dispatch":MARKER,"actor_id":str(actor.pk),"native":{"stage":"queued"}},
        note="در صف اجرا؛ هنوز اعتباری تغییر نکرده است.")
    _audit(op,actor,"native_budget_queued")
    from apps.finance.automatic_budget import dispatch_after_commit
    dispatch_after_commit(op.pk)
    return op


def _locked(pk):
    stub=rows().filter(pk=pk).values("advertisement__campaign_id").first()
    if not stub:
        return None,None
    c=Campaign.objects.select_for_update().get(pk=stub["advertisement__campaign_id"])
    op=rows().select_for_update().filter(pk=pk).first()
    return c,op


def _actor(op):
    return get_user_model().objects.filter(pk=op.result_payload.get("actor_id"),is_active=True).first()


def _authorize(c,op,actor):
    identity=_guard(c,op.advertisement,actor,op.action)
    p=op.request_payload
    if (p.get("consent_binding")!=identity or p.get("actor_id")!=str(actor.pk)
            or p.get("currency")!=identity["currency"] or p.get("action")!=op.action
            or not p.get("proposal_key") or p.get("managed_credit_only")!=(not is_direct(c))
            or op.created_at<timezone.now()-timedelta(minutes=5)
            or AccountFundingTransfer.objects.filter(operation=op).exists()):
        raise ValueError("شرایط تأیید تغییر اعتبار برقرار نیست.")
    return identity,amount(p.get("amount_native"),identity["currency"])


def _set(op,status,note,stage,actor=None,**extra):
    op.status=status
    op.note=note
    op.result_payload={**op.result_payload,"native":{**op.result_payload.get("native",{}),"stage":stage,**extra}}
    op.save(update_fields=["status","note","result_payload","updated_at"])
    _audit(op,actor,"native_budget_"+stage)


@transaction.atomic
def _claim(pk):
    c,op=_locked(pk)
    if not op or op.status!=Status.PENDING:
        return None
    actor=_actor(op)
    try:
        identity,delta=_authorize(c,op,actor)
    except (ValueError,PermissionDenied):
        _set(op,Status.REJECTED,"شرایط تأیید برقرار نیست؛ هیچ تغییری ارسال نشد.","rejected",actor)
        return None
    _set(op,Status.EXECUTING,"در حال بررسی حساب تلگرام","preparing",actor,binding=identity)
    return c,op,actor,identity,delta


def _account(client,identity):
    if identity["type"]=="customer_owned":
        if (getattr(client,"_uses_platform_token",True) or not getattr(client,"token",None)
                or hashlib.sha256(client.token.encode()).hexdigest()!=identity["token_fingerprint"]):
            raise ValueError("توکن حساب اختصاصی مطابقت ندارد.")
    elif getattr(client,"account_id",None)!=identity["account_id"]:
        raise ValueError("مسیر حساب مرتبط مطابقت ندارد.")
    account=client.get_account()
    if (not isinstance(account,dict) or str(account.get("account_id"))!=identity["account_id"]
            or account.get("currency")!=identity["currency"]):
        raise ValueError("هویت یا ارز حساب تلگرام تأیید نشد.")
    return balance(account.get("remaining_budget"))


def _remote(client,ad,identity,action):
    remote=_checked_remote(client,ad)
    if remote.get("currency")!=identity["currency"] or remote.get("status") not in {"active","stopped","on_hold"}:
        raise ValueError("وضعیت یا ارز تبلیغ تأیید نشد.")
    if action==Action.DECREASE_BUDGET and (remote.get("status") not in {"stopped","on_hold"}
            or remote.get("is_paused") is not True):
        raise ValueError("توقف تبلیغ از تلگرام تأیید نشد.")
    return remote


@transaction.atomic
def _mark(pk,actor,identity,delta,before,account_before):
    c,op=_locked(pk)
    if not op or op.status!=Status.EXECUTING or op.result_payload["native"]["stage"]!="preparing":
        raise ValueError("وضعیت عملیات تغییر کرده است.")
    if _authorize(c,op,actor)!=(identity,delta):
        raise ValueError("شرایط حساب تغییر کرده است.")
    _set(op,Status.EXECUTING,"در حال تغییر اعتبار؛ ارسال مجدد ممنوع","write_possible",actor,
         binding=identity,before=str(before),account_before=str(account_before))


def _matches(op,remote,meta):
    try:
        identity=meta["binding"]
        before=balance(meta["before"])
        delta=amount(op.request_payload["amount_native"],identity["currency"])
        expected=before+delta if op.action==Action.INCREASE_BUDGET else before-delta
        return (isinstance(remote,dict) and str(remote.get("ad_id"))==identity["ad_id"]
                and remote.get("currency")==identity["currency"] and expected>=0
                and balance(remote.get("remaining_budget"))==expected)
    except (KeyError,ValueError,TypeError):
        return False


@transaction.atomic
def _receipt(pk,actor,response):
    c,op=_locked(pk)
    if not op or op.status!=Status.EXECUTING:
        raise ValueError("وضعیت عملیات تغییر کرده است.")
    meta=op.result_payload["native"]
    if meta.get("stage")!="write_possible" or _identity(c,op.advertisement)!=meta["binding"] or not _matches(op,response,meta):
        raise ValueError("رسید تغییر اعتبار قابل تأیید نیست.")
    receipt={k:str(response[k]) for k in ("ad_id","currency","remaining_budget")}
    _set(op,Status.EXECUTING,"رسید دریافت شد؛ در حال تطبیق","receipt_confirmed",actor,receipt=receipt,reads=0)


@transaction.atomic
def _complete(pk,remote,account_after,*,actor=None,stamp=None):
    c,op=_locked(pk)
    if not op or (op.status!=Status.UNCERTAIN if stamp is not None else op.status!=Status.EXECUTING) or (stamp is not None and op.updated_at!=stamp):
        return False
    meta=op.result_payload["native"]
    ad=TelegramAdvertisement.objects.select_for_update().get(pk=op.advertisement_id)
    if (meta.get("stage")!="receipt_confirmed" or has_financial_lock(c)
            or _identity(c,ad)!=meta["binding"] or not _matches(op,meta.get("receipt"),meta)
            or not _matches(op,remote,meta) or AccountFundingTransfer.objects.filter(operation=op).exists()):
        raise ValueError("مدارک تطبیق کامل نیست.")
    if op.action==Action.DECREASE_BUDGET:
        expected=balance(meta["account_before"])+amount(op.request_payload["amount_native"],meta["binding"]["currency"])
        if account_after!=expected:
            raise ValueError("بازگشت اعتبار به همان حساب تلگرام قابل تطبیق نیست.")
    _apply_remote_ad_payload(ad,remote)
    ad.detail_synced_at=timezone.now()
    ad.save(update_fields=["remote_status","remote_status_raw","placement","promotion_url","detail_synced_at","updated_at"])
    _sync_campaign_from_remote(ad)
    _set(op,Status.COMPLETED,"تغییر اعتبار حساب تلگرام تأیید شد؛ کیف پول ریالی بدون تغییر است.","completed",actor)
    notify_customer(c.customer,"تغییر اعتبار تأیید شد",op.get_action_display()+"؛ اعتبار حساب تلگرام تغییر کرد.",related_campaign_id=c.pk)
    return True


@transaction.atomic
def _fail(pk,actor=None,cutoff=None):
    c,op=_locked(pk)
    if not op or op.status!=Status.EXECUTING or (cutoff and op.updated_at>cutoff):
        return False
    meta=op.result_payload.get("native") or {}
    if meta.get("stage")=="preparing":
        _set(op,Status.REJECTED,"بررسی پیش از ارسال ناموفق بود؛ هیچ تغییری ارسال نشد.","rejected",actor)
    else:
        # Preserve the barrier and receipt for read-only recovery.
        _set(op,Status.UNCERTAIN,"نتیجه نیازمند تطبیق است؛ دوباره اجرا نکنید.",meta.get("stage","unknown"),actor)
    notify_customer(c.customer,"تغییر اعتبار کامل نشد",op.note,related_campaign_id=c.pk)
    return True


def execute_queued(pk):
    claimed=_claim(pk)
    if not claimed:
        return False
    c,op,actor,identity,delta=claimed
    try:
        client=campaign_client(c)
        available=_account(client,identity)
        remote=_remote(client,op.advertisement,identity,op.action)
        before=balance(remote.get("remaining_budget"))
        if (op.action==Action.INCREASE_BUDGET and delta>available or
                op.action==Action.DECREASE_BUDGET and delta>before):
            raise ValueError("مانده کافی نیست.")
        _mark(pk,actor,identity,delta,before,available)
        fn=client.increase_ad_budget if op.action==Action.INCREASE_BUDGET else client.decrease_ad_budget
        result=fn(identity["ad_id"],float(delta),idempotency_key=f"tmads-budget-{pk}")
        _receipt(pk,actor,result)
        after=_remote(client,op.advertisement,identity,op.action)
        account_after=_account(client,identity)
        return _complete(pk,after,account_after,actor=actor)
    except Exception:
        logger.warning("Native budget operation deferred",extra={"operation_id":str(pk),"event":"native_budget_deferred"})
        _fail(pk,actor)
        return False


def dispatch_waiting():
    from apps.finance.automatic_budget import dispatch_pending
    ids=list(rows().filter(status=Status.PENDING).order_by("created_at").values_list("pk",flat=True)[:10])
    return sum(dispatch_pending(pk) for pk in ids)


def fence_stale():
    cutoff=timezone.now()-WAIT
    ids=list(rows().filter(status=Status.EXECUTING,updated_at__lte=cutoff).order_by("updated_at").values_list("pk",flat=True)[:10])
    return sum(_fail(pk,cutoff=cutoff) for pk in ids)


def reconcile(pk,*,actor=None):
    with transaction.atomic():
        c,op=_locked(pk)
        if not op or op.status!=Status.UNCERTAIN or op.updated_at>timezone.now()-RETRY:
            return False
        meta=op.result_payload.get("native") or {}
        if (meta.get("stage")!="receipt_confirmed" or meta.get("reads",0)>=MAX_READS
                or has_financial_lock(c) or _identity(c,op.advertisement)!=meta["binding"]
                or not _matches(op,meta.get("receipt"),meta)):
            return False
        _set(op,Status.UNCERTAIN,op.note,"receipt_confirmed",actor,reads=meta.get("reads",0)+1)
        stamp=op.updated_at
        identity=meta["binding"]
    try:
        client=campaign_client(c)
        account_after=_account(client,identity)
        remote=_remote(client,op.advertisement,identity,op.action)
        return _complete(pk,remote,account_after,actor=actor,stamp=stamp)
    except Exception:
        logger.warning("Native budget receipt read deferred",extra={"operation_id":str(pk)})
        return False


def reconcile_waiting():
    pk=rows().filter(status=Status.UNCERTAIN,result_payload__native__stage="receipt_confirmed",
        result_payload__native__reads__lt=MAX_READS,updated_at__lte=timezone.now()-RETRY).order_by("updated_at").values_list("pk",flat=True).first()
    if not pk:
        return 0
    try:
        return int(reconcile(pk))
    except Exception:
        logger.warning("Native budget reconciliation blocked",extra={"operation_id":str(pk)})
        return 0
