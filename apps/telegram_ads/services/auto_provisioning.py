"""Bounded account provisioning with durable write fence and receipt-only recovery.

No fund movement, campaign migration, or automatic replay of account creation.
"""
import hashlib
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import CustomerProfile
from apps.core.models import AuditLog
from apps.notifications.faraz import normalize_mobile
from apps.notifications.models import SmsContact
from apps.notifications.services import notify_customer
from apps.policies.constants import OperatorAuthorizationState
from apps.policies.models import OperatorAdvertisingAuthorization
from apps.telegram_ads.client import TelegramAdsClient
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection
from apps.telegram_ads.services.account_connections import ensure_platform_managed_connection
from apps.telegram_ads.services.platform_credentials import active_platform_token
from apps.telegram_ads.services.related_accounts import RelatedAccountForm, provisioning_enabled

logger = logging.getLogger("gramads.diagnostics")
S = RelatedAccountRequest.Status
A = RelatedAccountRequest.AutoState
WAIT = timedelta(minutes=30)
RETRY = timedelta(minutes=5)
MAX_RECOVERY = 5


class ManualRequired(ValueError):
    pass


def configured():
    return bool(settings.GRAMADS_AUTO_ACCOUNT_ENABLED and settings.GRAMADS_AUTO_ACCOUNT_DAILY_MAX > 0)


def enabled():
    return configured() and provisioning_enabled()


def verified_contact(customer):
    # SmsContact is created after successful OTP confirmation. enabled is a
    # notification preference, not the proof of phone ownership.
    phone = normalize_mobile(customer.user.mobile)
    return bool(phone and SmsContact.objects.filter(customer=customer, phone=phone).exists())


def fingerprint(row):
    payload = {"customer": str(row.customer_id), "title": row.title,
               "details": row.details, "consent": row.consent_at.isoformat()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode("utf-8")).hexdigest()


def _record(row, state, reason, **fields):
    row.auto_state, row.auto_reason = state, reason
    for key, value in fields.items():
        setattr(row, key, value)
    row.save(update_fields=["auto_state", "auto_reason", "updated_at", *fields])
    AuditLog.objects.create(actor=None, action="related_account.auto."+state,
        entity_type="related_account", entity_id=row.pk,
        new_state={"reason": reason, "status": row.status})


def enqueue(row):
    """Called only for a new consented request, in the request transaction."""
    if not enabled():
        return
    if not verified_contact(row.customer):
        _record(row, A.MANUAL, "phone_unverified", auto_requested_at=timezone.now(),
                auto_fingerprint=fingerprint(row))
        return
    _record(row, A.QUEUED, "queued", auto_requested_at=timezone.now(),
            auto_fingerprint=fingerprint(row))


@transaction.atomic
def resume_verified(actor):
    profile = getattr(actor, "customer_profile", None)
    if not getattr(actor, "is_authenticated", False) or not actor.is_active or not profile:
        raise ValueError("دسترسی معتبر نیست.")
    profile = CustomerProfile.objects.select_for_update().get(pk=profile.pk)
    row = RelatedAccountRequest.objects.select_for_update().filter(customer=profile).first()
    if (not row or row.status != S.PENDING or row.auto_state != A.MANUAL
            or row.auto_reason != "phone_unverified" or not row.auto_requested_at
            or row.auto_write_at or row.main_account_id or row.remote_account_id
            or profile.is_suspended or not enabled() or not verified_contact(profile)
            or fingerprint(row) != row.auto_fingerprint):
        raise ValueError("درخواست قابل ادامه نیست؛ ابتدا تأیید شماره و وضعیت حساب را بررسی کنید.")
    _record(row,A.QUEUED,"queued",auto_requested_at=timezone.now(),auto_claimed_at=None)
    return row


def _authorization():
    # Lock the common authorization row to serialize the rolling quota check.
    rows = list(OperatorAdvertisingAuthorization.objects.select_for_update().filter(is_current=True)[:2])
    if len(rows) != 1 or rows[0].state != OperatorAuthorizationState.APPROVED or not rows[0].documented_basis.strip():
        raise ManualRequired("authorization")


def _lock(row_id):
    stub = RelatedAccountRequest.objects.filter(pk=row_id).values("customer_id").first()
    if not stub:
        raise ManualRequired("missing")
    customer = CustomerProfile.objects.select_for_update().get(pk=stub["customer_id"])
    row = RelatedAccountRequest.objects.select_for_update().get(pk=row_id)
    if row.customer_id != customer.pk:
        raise ManualRequired("ownership")
    row.customer = customer
    return row


def _local_guard(row):
    if not enabled():
        raise ManualRequired("disabled")
    if row.customer.is_suspended or not row.customer.user.is_active:
        raise ManualRequired("customer_ineligible")
    if not verified_contact(row.customer):
        raise ManualRequired("phone_unverified")
    if not row.auto_requested_at or timezone.now()-row.auto_requested_at > WAIT:
        raise ManualRequired("queue_expired")
    if not row.consent_at or fingerprint(row) != row.auto_fingerprint:
        raise ManualRequired("request_changed")
    if not isinstance(row.details, dict):
        raise ManualRequired("invalid_details")
    form = RelatedAccountForm({**row.details, "title":row.title, "consent":True})
    if not form.is_valid() or set(row.details) != set(form.cleaned_data)-{"title","consent"}:
        raise ManualRequired("invalid_details")
    if row.main_account_id or row.remote_account_id or row.auto_write_at:
        raise ManualRequired("prior_activity")
    if TelegramAdsConnection.objects.filter(customer=row.customer,
            connection_type=TelegramAdsConnection.Type.PLATFORM_MANAGED).exists():
        raise ManualRequired("existing_connection")


@transaction.atomic
def _claim(row_id):
    row = _lock(row_id)
    if row.status != S.PENDING or row.auto_state != A.QUEUED:
        return False
    try:
        _local_guard(row)
    except ManualRequired as exc:
        _record(row, A.MANUAL, str(exc))
        notify_customer(row.customer,"درخواست حساب نیازمند بررسی تکمیلی است",
                        "درخواست شما ثبت شده و نیازی به ثبت دوباره نیست.")
        return False
    _record(row, A.RUNNING, "checking", auto_claimed_at=timezone.now())
    return True


def _central(client):
    result = client.get_account()
    account = result.get("account_id") if isinstance(result, dict) else None
    if not isinstance(account, str) or not account or len(account)>256 or result.get("currency") != "TON":
        raise ManualRequired("central_unverified")
    return account


@transaction.atomic
def _mark_write(row_id, main):
    row = _lock(row_id)
    if row.status != S.PENDING or row.auto_state != A.RUNNING:
        raise ManualRequired("state_changed")
    _local_guard(row)
    _authorization()
    if RelatedAccountRequest.objects.filter(auto_write_at__gte=timezone.now()-timedelta(hours=24)).count() >= settings.GRAMADS_AUTO_ACCOUNT_DAILY_MAX:
        raise ManualRequired("daily_limit")
    if (TelegramAdsConnection.objects.filter(remote_account_id=main).exists()
            or RelatedAccountRequest.objects.filter(remote_account_id=main).exists()
            or RelatedAccountRequest.objects.exclude(main_account_id="").exclude(main_account_id=main).exists()):
        raise ManualRequired("central_unverified")
    _record(row, A.RUNNING, "write_possible", main_account_id=main, status=S.EXECUTING,
            auto_write_at=timezone.now())
    return row


@transaction.atomic
def _receipt(row_id, remote):
    row = _lock(row_id)
    if row.status != S.EXECUTING or row.auto_state != A.RUNNING or not row.auto_write_at:
        raise ManualRequired("state_changed")
    if not isinstance(remote,str) or not remote or len(remote)>256 or remote==row.main_account_id:
        raise ManualRequired("receipt_invalid")
    if (RelatedAccountRequest.objects.exclude(pk=row.pk).filter(remote_account_id=remote).exists()
            or TelegramAdsConnection.objects.filter(remote_account_id=remote).exists()):
        raise ManualRequired("receipt_conflict")
    # Persist the exact receipt before any verification request. No title-only matching.
    _record(row, A.RECOVERY, "receipt_recorded", remote_account_id=remote, status=S.UNCERTAIN,
            note="شناسه حساب دریافت شده؛ تأیید اتصال در حال انجام است.")


@transaction.atomic
def _fail(row_id, reason):
    row = _lock(row_id)
    if row.auto_state != A.RUNNING:
        return
    if row.auto_write_at or row.status == S.EXECUTING:
        _record(row, A.UNCERTAIN, "remote_uncertain", status=S.UNCERTAIN,
                note="نتیجه ایجاد حساب نیازمند تطبیق است؛ درخواست را دوباره اجرا نکنید.")
        notify_customer(row.customer,"نتیجه ایجاد حساب نیازمند بررسی است",
                        "برای جلوگیری از ایجاد حساب تکراری، درخواست دوباره ارسال نمی‌شود.")
    else:
        _record(row, A.MANUAL, reason)
        notify_customer(row.customer,"درخواست حساب نیازمند بررسی تکمیلی است",
                        "درخواست شما ثبت شده و نیازی به ثبت دوباره نیست.")


@transaction.atomic
def _claim_recovery(row_id):
    row = _lock(row_id)
    if (row.auto_state != A.RECOVERY or row.status != S.UNCERTAIN
            or not row.auto_write_at or not row.main_account_id or not row.remote_account_id
            or row.auto_recovery_attempts >= MAX_RECOVERY
            or (row.auto_recovery_at and row.auto_recovery_at > timezone.now()-RETRY)):
        return None
    row.auto_recovery_attempts += 1
    row.auto_recovery_at = timezone.now()
    row.save(update_fields=["auto_recovery_attempts","auto_recovery_at","updated_at"])
    return row


@transaction.atomic
def _complete(row_id, main, remote, title):
    row = _lock(row_id)
    if (row.auto_state != A.RECOVERY or row.status != S.UNCERTAIN
            or row.main_account_id != main or row.remote_account_id != remote or row.title != title
            or row.customer.is_suspended or not row.customer.user.is_active
            or not verified_contact(row.customer) or fingerprint(row) != row.auto_fingerprint):
        raise ManualRequired("binding_changed")
    existing = TelegramAdsConnection.objects.select_for_update().filter(customer=row.customer,
        connection_type=TelegramAdsConnection.Type.PLATFORM_MANAGED).first()
    if existing and (existing.related_account_id != row.pk or existing.remote_account_id != remote
                     or existing.status == TelegramAdsConnection.Status.DISCONNECTED):
        raise ManualRequired("existing_connection")
    if TelegramAdsConnection.objects.filter(remote_account_id=remote).exclude(customer=row.customer).exists():
        raise ManualRequired("receipt_conflict")
    # Existing connector rechecks main identity and child TON/account identity.
    # Both local writes are atomic; a failed link leaves the stored receipt intact.
    row.status = S.PROVISIONED
    row.save(update_fields=["status","updated_at"])
    connection = ensure_platform_managed_connection(row, actor=None)
    if (connection.customer_id != row.customer_id or connection.remote_account_id != remote
            or connection.currency != "TON" or connection.status != TelegramAdsConnection.Status.CONNECTED):
        raise ManualRequired("binding_changed")
    _record(row,A.DONE,"connected",details={},note="")
    AuditLog.objects.create(actor=None,action="telegram_connection.platform_managed_connected",
        entity_type="telegram_ads_connection",entity_id=connection.pk,
        new_state={"connection_type":connection.connection_type,"remote_account_id":remote,"currency":"TON"})
    notify_customer(row.customer,"حساب تبلیغاتی شما آماده است",
                    "حساب ایجاد و اتصال آن تأیید شد. اکنون می‌توانید کمپین خود را بسازید.")


@transaction.atomic
def _recovery_failed(row_id):
    row = _lock(row_id)
    if row.auto_state == A.RECOVERY and row.auto_recovery_attempts >= MAX_RECOVERY:
        _record(row,A.UNCERTAIN,"recovery_exhausted",
                note="شناسه حساب محفوظ است؛ تأیید اتصال نیازمند بررسی مدیر است.")
        notify_customer(row.customer,"اتصال حساب نیازمند بررسی است",
                        "شناسه حساب ثبت شده است؛ درخواست تازه ایجاد نکنید.")


def recover(row_id):
    row = _claim_recovery(row_id)
    if not row:
        return False
    try:
        # Read-only recovery even if the create gate has since been turned off.
        # A suspended or changed customer is never connected automatically.
        client = TelegramAdsClient(token=active_platform_token())
        main = _central(client)
        if main != row.main_account_id:
            raise ManualRequired("central_changed")
        checked = client.get_account_info(account_id=row.remote_account_id)
        if checked.get("account_id") != row.remote_account_id or checked.get("title") != row.title:
            raise ManualRequired("receipt_unverified")
        _complete(row.pk,main,row.remote_account_id,row.title)
        return True
    except Exception:
        logger.warning("auto account receipt verification failed", extra={"event":"auto_account_recovery_failed","operation_id":str(row_id)})
        _recovery_failed(row_id)
        return False


def process_next():
    # Stale claims are fenced before any new create; no automatic replay.
    now = timezone.now()
    stale = list(RelatedAccountRequest.objects.filter(auto_state=A.RUNNING,
        auto_claimed_at__lt=now-WAIT).order_by("auto_claimed_at").values_list("pk",flat=True)[:10])
    for row_id in stale:
        _fail(row_id,"worker_interrupted")
    # Final recovery attempt may have been interrupted before its failure handler.
    exhausted = list(RelatedAccountRequest.objects.filter(auto_state=A.RECOVERY,
        auto_recovery_attempts__gte=MAX_RECOVERY,auto_recovery_at__lt=now-RETRY)
        .values_list("pk",flat=True)[:10])
    for row_id in exhausted:
        _recovery_failed(row_id)
    # One eligible recovery and one new request maximum per tick. Neither is
    # allowed to repeat a remote write.
    recovery_id = RelatedAccountRequest.objects.filter(auto_state=A.RECOVERY,
        auto_recovery_attempts__lt=MAX_RECOVERY).filter(Q(auto_recovery_at__isnull=True) |
        Q(auto_recovery_at__lte=now-RETRY)).order_by("auto_recovery_at","pk").values_list("pk",flat=True).first()
    if recovery_id:
        recover(recovery_id)
    row_id = RelatedAccountRequest.objects.filter(status=S.PENDING,auto_state=A.QUEUED).order_by(
        "auto_requested_at","pk").values_list("pk",flat=True).first()
    if not row_id or not _claim(row_id):
        return "idle"
    try:
        # Freeze the token used for both main identity and create.
        token = active_platform_token()
        if not token:
            raise ManualRequired("central_unverified")
        client = TelegramAdsClient(token=token)
        main = _central(client)
        row = _mark_write(row_id,main)
        if not enabled() or active_platform_token() != token:
            raise ManualRequired("authorization_changed")
        result = client.create_related_account(title=row.title,details=row.details,
            idempotency_key="tmads-account-"+str(row.pk))
        _receipt(row_id,result.get("account_id") if isinstance(result,dict) else None)
        # Leave the receipt for the next tick; recovery is a separate bounded task.
        return "receipt_recorded"
    except ManualRequired as exc:
        _fail(row_id,str(exc))
    except Exception:
        # Do not log business contact data or provider error bodies.
        logger.warning("auto account processing stopped", extra={"event":"auto_account_review","operation_id":str(row_id)})
        _fail(row_id,"execution_error")
    return "review"


REASONS = {
    "phone_unverified":"مالکیت شماره موبایل هنوز تأیید نشده است.",
    "authorization":"مجوز مستند ایجاد حساب برقرار نیست.",
    "disabled":"ایجاد خودکار حساب غیرفعال است.",
    "customer_ineligible":"وضعیت حساب مشتری نیازمند بررسی است.",
    "queue_expired":"زمان مجاز پردازش سپری شده است.",
    "request_changed":"اطلاعات یا رضایت ثبت‌شده تغییر کرده است.",
    "invalid_details":"مشخصات حساب نیازمند بررسی است.",
    "prior_activity":"سابقه عملیات قبلی وجود دارد.",
    "existing_connection":"حساب مدیریت‌شده دیگری یا اتصال قطع‌شده وجود دارد.",
    "central_unverified":"هویت حساب مرکزی قابل تأیید نیست.",
    "daily_limit":"سقف ایجاد خودکار در ۲۴ ساعت اخیر تکمیل شده است.",
    "remote_uncertain":"نتیجه ایجاد نامشخص است؛ دوباره ارسال نکنید.",
    "recovery_exhausted":"شناسه حساب موجود است؛ بررسی اتصال لازم است.",
    "worker_interrupted":"پردازش پیش از ارسال متوقف شده است.",
    "execution_error":"پردازش کامل نشد؛ بررسی لازم است.",
    "manager_claimed":"درخواست به مسیر دستی منتقل شد.",
    "manager_connected":"اتصال از مسیر بررسی مدیر تأیید شد.",
    "manager_rejected":"درخواست توسط مدیر رد شد.",
    "checking":"در حال اعتبارسنجی.",
    "write_possible":"درخواست ایجاد در حال اجراست.",
    "receipt_recorded":"شناسه دریافت شد؛ اتصال در حال تأیید است.",
    "queued":"در انتظار پردازش دوره‌ای.",
    "connected":"اتصال تأیید شد.",
}
