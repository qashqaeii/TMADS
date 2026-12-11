"""Bounded Zibal recovery. Never starts a new payment or credits callback data.

A short durable lease serializes gateway verification, without holding a DB lock
over HTTP. Lease tokens fence late responses; wallet settlement remains atomic.
"""
import logging
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone

from .models import Payment, PaymentVerification, Invoice, WalletLedgerEntry
from .gateways.zibal import track_id
from .services import complete_topup_payment

logger = logging.getLogger("gramads.diagnostics")
MAX_AGE = timedelta(days=7)
MIN_AGE = timedelta(minutes=5)
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 6
DELAYS = (5, 20, 60, 240, 720, 1440)
review_required = {"local_mismatch", "receipt_mismatch", "finalization_error", "attempts_exhausted"}
STOP = {"local_mismatch", "receipt_mismatch", "attempts_exhausted", "unconfirmed_exhausted"}


def enabled():
    merchant = str(settings.ZIBAL_MERCHANT_ID or "").strip()
    return bool(getattr(settings, "GRAMADS_PAYMENT_RECOVERY_ENABLED", False)
        and merchant and not (settings.APP_ENV.upper()=="PRODUCTION" and merchant.lower()=="zibal"))


def pending():
    return Payment.objects.filter(gateway="zibal", order__isnull=True, status=Payment.Status.REDIRECTED)


def due(now=None):
    now=now or timezone.now()
    return pending().filter(created_at__gte=now-MAX_AGE, created_at__lte=now-MIN_AGE,
        recovery_attempts__lt=MAX_ATTEMPTS).exclude(recovery_reason__in=STOP).filter(
        Q(recovery_next_at__isnull=True)|Q(recovery_next_at__lte=now)).filter(
        Q(verification_token__isnull=True)|Q(verification_claimed_at__lte=now-LEASE))


def needs_review(now=None):
    now=now or timezone.now()
    return pending().filter(Q(recovery_reason__in=review_required) |
        Q(verification_token__isnull=False,verification_claimed_at__isnull=True) |
        Q(created_at__lt=now-MAX_AGE,recovery_reason="provider_uncertain"))


def _save(payment, *fields):
    payment.save(update_fields=[*fields,"updated_at"])


def _local_valid(payment):
    return (type(payment.amount_irr) is int and payment.amount_irr>0
        and payment.provider_amount_irr==payment.amount_irr
        and bool(track_id(payment.provider_reference))
        and track_id(payment.provider_reference)==payment.provider_reference)


@transaction.atomic
def _claim(payment_id, expected_track, automatic):
    now=timezone.now()
    payment=pending().select_for_update().filter(pk=payment_id).first()
    if not payment or not expected_track or payment.provider_reference!=expected_track:
        return None
    if automatic and (not enabled() or not due(now).filter(pk=payment_id).exists()):
        return None
    if payment.verification_token and (not payment.verification_claimed_at or payment.verification_claimed_at>now-LEASE):
        return None
    if not _local_valid(payment):
        payment.recovery_reason="local_mismatch"
        _save(payment,"recovery_reason")
        return None
    latest=payment.verifications.order_by("-created_at","-pk").first()
    if latest and latest.created_at>now-timedelta(seconds=10):
        return None
    token=uuid.uuid4()
    payment.verification_token=token
    payment.verification_claimed_at=now
    if automatic:
        payment.recovery_attempts+=1
        payment.recovery_next_at=now+timedelta(minutes=DELAYS[payment.recovery_attempts-1])
    _save(payment,"verification_token","verification_claimed_at","recovery_attempts","recovery_next_at")
    return token,payment.amount_irr,payment.customer_id,payment.idempotency_key


def _receipt(result, expected_track, amount):
    raw=result.raw if isinstance(result.raw,dict) else {}
    code=raw.get("code")
    code=code if type(code) is int else None
    paid=raw.get("paid_amount_irr")
    paid=paid if type(paid) is int and 0<=paid<=9223372036854775807 else None
    bank=raw.get("bank_reference")
    bank=bank if isinstance(bank,str) and re.fullmatch(r"[0-9A-Za-z_-]{1,128}",bank) else ""
    error=raw.get("error")
    allowed={"merchant_not_configured","gateway_unavailable","invalid_response","not_verified",
        "amount_or_receipt_mismatch","reference_mismatch","inquiry_not_confirmed","invalid_reference_or_amount"}
    error=error if isinstance(error,str) and error in allowed else ""
    matches=bool(result.success and code in (100,201) and result.provider_reference==expected_track
        and paid==amount and bank)
    if matches:
        reason="verified"
    elif result.success or error in {"amount_or_receipt_mismatch","reference_mismatch","invalid_reference_or_amount"} or code==100:
        reason="receipt_mismatch"
    elif code==202 and error in {"","not_verified"}:
        reason="unconfirmed"
    else:
        reason="provider_uncertain"
    return matches,reason,{"code":code,"paid_amount_irr":paid,"bank_reference":bank,"error":error}


def _clear(payment):
    payment.verification_token=None
    payment.verification_claimed_at=None


def _schedule_result(payment, reason):
    payment.recovery_reason=reason
    if reason=="verified":
        payment.recovery_next_at=None
    elif payment.recovery_attempts>=MAX_ATTEMPTS and reason not in {"receipt_mismatch","local_mismatch","finalization_error"}:
        payment.recovery_reason="unconfirmed_exhausted" if reason=="unconfirmed" else "attempts_exhausted"
    _clear(payment)
    _save(payment,"verification_token","verification_claimed_at","recovery_reason","recovery_next_at")


@transaction.atomic
def _finalize(payment_id, claim, expected_track, result, automatic):
    token,amount,customer_id,key=claim
    payment=Payment.objects.select_for_update().filter(pk=payment_id,verification_token=token).first()
    if not payment:
        return "stale_claim"
    if (payment.status!=Payment.Status.REDIRECTED or payment.gateway!="zibal" or payment.order_id is not None
            or payment.provider_reference!=expected_track or payment.amount_irr!=amount
            or payment.customer_id!=customer_id or payment.idempotency_key!=key or not _local_valid(payment)):
        _schedule_result(payment,"local_mismatch")
        return "local_mismatch"
    matches,reason,audit=_receipt(result,expected_track,amount)
    if matches:
        # Existing partial or contradictory receipts are not automatically repaired.
        invoices=list(Invoice.objects.filter(payment=payment)[:2])
        ledger=WalletLedgerEntry.objects.filter(idempotency_key=f"payment-{key}").first()
        if invoices or ledger or payment.verifications.filter(success=True).exists():
            matches,reason=False,"local_mismatch"
    PaymentVerification.objects.create(payment=payment,success=matches,
        raw_payload={**audit,"source":"automatic" if automatic else "interactive","outcome":reason})
    if matches:
        complete_topup_payment(payment,deposit_description="شارژ کیف پول (زیبال)")
    _schedule_result(payment,reason)
    return reason


@transaction.atomic
def _failed_claim(payment_id, token, reason):
    payment=pending().select_for_update().filter(pk=payment_id,verification_token=token).first()
    if payment:
        _schedule_result(payment,reason)


def verify(payment_id, *, expected_track, automatic=False, gateway_factory):
    claim=_claim(payment_id,expected_track,automatic)
    if not claim:
        return "skipped"
    try:
        result=gateway_factory("zibal").verify_payment(provider_reference=expected_track,amount_irr=claim[1])
    except Exception:
        _failed_claim(payment_id,claim[0],"provider_uncertain")
        raise
    try:
        return _finalize(payment_id,claim,expected_track,result,automatic)
    except Exception:
        # Settlement and verification receipt roll back together. A new authenticated
        # verification can recover, including an already-verified provider response.
        _failed_claim(payment_id,claim[0],"finalization_error")
        raise


def process_next():
    if not enabled():
        return "disabled"
    now=timezone.now()
    # A worker lost on its final attempt must not disappear from the review queue.
    # Conditional update cannot overwrite a fresh claim.
    pending().filter(recovery_attempts__gte=MAX_ATTEMPTS,verification_token__isnull=False,
        verification_claimed_at__lte=now-LEASE).exclude(recovery_reason__in=STOP).update(
            verification_token=None,verification_claimed_at=None,recovery_reason="attempts_exhausted",updated_at=now)
    row=due(now).order_by(F("recovery_next_at").asc(nulls_first=True),"created_at","pk").values("pk","provider_reference").first()
    if not row:
        return "idle"
    if not row["provider_reference"]:
        pending().filter(pk=row["pk"],provider_reference="").update(recovery_reason="local_mismatch",updated_at=now)
        return "local_mismatch"
    from .zibal_views import verify_zibal
    try:
        return verify_zibal(row["pk"],expected_track=row["provider_reference"],automatic=True)
    except Exception:
        # No gateway body, merchant credential, bank reference or customer data in logs.
        logger.warning("Zibal recovery deferred",extra={"event":"payment_recovery_deferred","operation_id":str(row["pk"])})
        return "deferred"


def summary(now=None):
    now=now or timezone.now()
    rows=pending()
    return {"enabled":enabled(),"due":due(now).count(),"pending":rows.count(),
        "review":needs_review(now).count(),
        "older_than_window":rows.filter(created_at__lt=now-MAX_AGE).count(),
        "unconfirmed_exhausted":rows.filter(recovery_reason="unconfirmed_exhausted").count(),
        "checking":rows.filter(verification_token__isnull=False,verification_claimed_at__gt=now-LEASE).count(),
        "stale_claims":rows.filter(verification_token__isnull=False).filter(
            Q(verification_claimed_at__isnull=True)|Q(verification_claimed_at__lte=now-LEASE)).count(),
        "recovered":PaymentVerification.objects.filter(payment__gateway="zibal",payment__status=Payment.Status.VERIFIED,
            success=True,raw_payload__source="automatic").count()}


REASON_LABELS = {
    "local_mismatch":"مغایرت اطلاعات یا اسناد محلی",
    "receipt_mismatch":"مغایرت مبلغ یا رسید درگاه",
    "finalization_error":"ثبت نهایی محلی کامل نشد",
    "attempts_exhausted":"تلاش‌های خودکار بدون نتیجه قطعی پایان یافت",
    "unconfirmed_exhausted":"پرداخت در استعلام‌ها تأیید نشد",
    "provider_uncertain":"پاسخ قطعی درگاه موجود نیست",
    "unconfirmed":"پرداخت هنوز تأیید نشده",
    "verified":"پرداخت تأیید شد",
}
