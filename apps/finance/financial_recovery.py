"""Bounded financial reconciliation. No new Telegram mutation or bank refund.

Only an independently verified transfer can change its local state. A wallet
release additionally requires an exact unused reservation and a durable
pre-ad-write barrier. All ambiguous cases remain visible for operator review.
"""
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Q, F
from django.utils import timezone

from apps.campaigns.models import Campaign, RemoteAdOperation
from apps.core.models import AuditLog
from apps.finance.models import AccountFundingTransfer, AdvertisingOrder, Wallet, WalletLedgerEntry
from apps.notifications.services import notify_customer
from apps.telegram_ads.client import TelegramAdsClient

logger=logging.getLogger("gramads.diagnostics")
T=AccountFundingTransfer.Status
O=AdvertisingOrder.Status
MAX_ATTEMPTS=5
DELAYS=(10,30,120,360,720)
STALE=timedelta(minutes=30)


def enabled():
    return bool(getattr(settings,"GRAMADS_AUTO_FINANCIAL_RECONCILIATION_ENABLED",False))


def _decimal(value):
    try:
        result=Decimal(str(value))
        if not result.is_finite() or result<=0:
            raise ValueError
        return result
    except (ValueError,TypeError,InvalidOperation):
        raise ValueError("مبلغ سند انتقال معتبر نیست.") from None


def _source(transfer,campaign):
    conn=transfer.connection
    related=conn.related_account
    if (transfer.direction!=AccountFundingTransfer.Direction.MAIN_TO_RELATED
            or transfer.currency!="TON" or not transfer.amount.is_finite() or transfer.amount<=0
            or not transfer.transaction_id or len(transfer.transaction_id)>256
            or conn.connection_type!="platform_managed" or conn.customer_id!=campaign.customer_id
            or campaign.telegram_connection_id!=conn.pk or conn.currency!="TON"
            or not related or related.status!="provisioned" or related.customer_id!=campaign.customer_id
            or not related.main_account_id or not related.remote_account_id
            or related.remote_account_id!=conn.remote_account_id
            or related.main_account_id==related.remote_account_id
            or (campaign.project_id and campaign.project.customer_id!=campaign.customer_id)
            or bool(transfer.order_id)==bool(transfer.operation_id)
            or AccountFundingTransfer.objects.exclude(pk=transfer.pk).filter(transaction_id=transfer.transaction_id).exists()):
        raise ValueError("هویت سند انتقال قابل تطبیق نیست.")
    if transfer.order_id:
        order=transfer.order
        if (order.customer_id!=campaign.customer_id or order.campaign_id!=campaign.pk
                or order.ton_allocation!=transfer.amount
                or AdvertisingOrder.objects.filter(campaign_id=campaign.pk).count()!=1):
            raise ValueError("سند سفارش با انتقال مطابقت ندارد.")
    else:
        op=transfer.operation
        ad=op.advertisement
        if (ad.campaign_id!=campaign.pk or ad.remote_account_id!=conn.remote_account_id
                or op.action!="increase_budget" or _decimal(op.request_payload.get("amount_ton"))!=transfer.amount):
            raise ValueError("سند عملیات بودجه با انتقال مطابقت ندارد.")
    return {"main_account_id":related.main_account_id,"related_account_id":related.remote_account_id}


def _matches_receipt(transfer,evidence,identity,status):
    if not isinstance(evidence,dict):
        return False
    try:
        return (evidence.get("status")==status and evidence.get("transaction_id")==transfer.transaction_id
                and evidence.get("currency")==transfer.currency and _decimal(evidence.get("amount"))==transfer.amount
                and all(evidence.get(k)==v for k,v in identity.items()))
    except ValueError:
        return False


def assert_order_funding(campaign,order,*,lock=False):
    """Require a separate main-to-child receipt before allocating managed funds."""
    qs=AccountFundingTransfer.objects.filter(order=order)
    if lock:
        qs=qs.select_for_update()
    transfer=qs.first()
    if not transfer or transfer.status!=T.COMPLETED:
        raise ValueError("سند انتقال به حساب مرتبط هنوز تأیید نشده است.")
    identity=_source(transfer,campaign)
    if not _matches_receipt(transfer,transfer.response_payload,identity,"completed"):
        raise ValueError("رسید انتقال با سفارش و حساب تطبیق ندارد.")


def _campaign_id(transfer):
    return transfer.order.campaign_id if transfer.order_id else transfer.operation.advertisement.campaign_id


def _eligible(qs,now):
    return qs.filter(reconcile_attempts__lt=MAX_ATTEMPTS).filter(
        Q(reconcile_next_at__isnull=True)|Q(reconcile_next_at__lte=now))


def allocation_candidates():
    campaigns=Campaign.objects.filter(status__in=[Campaign.Status.AWAITING_TELEGRAM,Campaign.Status.RECONCILIATION]).exclude(
        remote_ads__remote_ad_id="").filter(remote_ads__isnull=False)
    return AdvertisingOrder.objects.filter(status=O.SUBMITTING,campaign_id__in=campaigns.values("pk"))


def transfer_candidates(now=None):
    now=now or timezone.now()
    return AccountFundingTransfer.objects.filter(status=T.UNCERTAIN,
        direction=AccountFundingTransfer.Direction.MAIN_TO_RELATED,updated_at__lte=now-STALE).exclude(transaction_id="")


def _claim(model,pk,qs):
    # A durable next-at timestamp limits duplicate delivery and survives worker loss.
    with transaction.atomic():
        now=timezone.now()
        row=_eligible(qs,now).select_for_update().filter(pk=pk).first()
        if not row:
            return None
        row.reconcile_attempts+=1
        row.reconcile_next_at=now+timedelta(minutes=DELAYS[row.reconcile_attempts-1])
        row.reconcile_reason="checking"
        # Do not change the business updated_at: it is a source-state timestamp.
        row.save(update_fields=["reconcile_attempts","reconcile_next_at","reconcile_reason"])
        return row


def _outcome(model,row,reason):
    model.objects.filter(pk=row.pk,reconcile_attempts=row.reconcile_attempts,
        reconcile_next_at=row.reconcile_next_at,reconcile_reason="checking").update(reconcile_reason=reason)


def settle_next():
    now=timezone.now()
    qs=allocation_candidates()
    pk=_eligible(qs,now).order_by(F("reconcile_next_at").asc(nulls_first=True),"created_at","pk").values_list("pk",flat=True).first()
    if not pk:
        return "idle"
    row=_claim(AdvertisingOrder,pk,qs)
    if not row:
        return "idle"
    try:
        from apps.finance.settlement import settle_confirmed_allocation
        settled=settle_confirmed_allocation(row.campaign_id,actor=None)
        if settled.pk!=row.pk or settled.status!=O.COMPLETED:
            raise ValueError("سند تسویه منطبق نیست.")
        _outcome(AdvertisingOrder,row,"settled")
        return "settled"
    except Exception:
        _outcome(AdvertisingOrder,row,"exhausted" if row.reconcile_attempts>=MAX_ATTEMPTS else "evidence_pending")
        logger.warning("Allocation reconciliation deferred",extra={"operation_id":str(row.pk)})
        return "deferred"


def _provider_evidence(transfer,identity):
    # Check the same platform client that reads the transaction.
    client=TelegramAdsClient()
    account=client.get_account()
    if not isinstance(account,dict) or str(account.get("account_id"))!=identity["main_account_id"] or account.get("currency")!="TON":
        raise ValueError("هویت حساب مرکزی تأیید نشد.")
    raw=client.get_account_transaction_status(transfer.transaction_id)
    if not isinstance(raw,dict):
        raise ValueError("رسید استعلام معتبر نیست.")
    status=raw.get("status")
    if status not in {"completed","failed"}:
        raise ValueError("وضعیت انتقال هنوز قطعی نیست.")
    # No substitution of missing transaction ID, currency, or amount.
    if (raw.get("transaction_id")!=transfer.transaction_id or raw.get("currency")!=transfer.currency
            or _decimal(raw.get("amount"))!=transfer.amount):
        raise ValueError("شناسه یا مبلغ استعلام منطبق نیست.")
    actual={}
    for key in ("main_account","related_account"):
        flat=raw.get(key+"_id")
        nested=raw.get(key)
        if isinstance(nested,dict):
            if flat is not None and flat!=nested.get("account_id"):
                raise ValueError("شناسه حساب در رسید متناقض است.")
            flat=nested.get("account_id")
        actual[key+"_id"]=flat
    original=transfer.response_payload or {}
    # The status API may omit endpoints. A previously persisted matching
    # completed receipt can supply them ONLY for a confirmed completion.
    if status=="completed" and _matches_receipt(transfer,original,identity,"completed"):
        if any(v is not None and v!=identity[k] for k,v in actual.items()):
            raise ValueError("هویت حساب در استعلام تغییر کرده است.")
    elif actual!=identity:
        raise ValueError("مبدأ و مقصد انتقال در استعلام اثبات نشده‌اند.")
    if status=="failed":
        # A prior successful receipt and later failed response are contradictory.
        if original.get("status")=="completed":
            raise ValueError("استعلام با رسید موفق پیشین متناقض است.")
        if raw.get("direction")!=transfer.direction:
            raise ValueError("جهت انتقال ناموفق قابل اثبات نیست.")
    elif raw.get("direction") is not None and raw["direction"]!=transfer.direction:
        raise ValueError("جهت انتقال منطبق نیست.")
    return {"status":status,"transaction_id":transfer.transaction_id,"currency":transfer.currency,
            "amount":str(transfer.amount),**identity,"source":"transaction_status"}


def _release_failed_budget(c,op,transfer,identity):
    from apps.finance.automatic_budget import MARKER,binding
    from apps.finance.managed_budget_increase import parse_managed_increase_quote, release_managed_budget_reservation
    meta=(op.result_payload or {}).get("financial") or {}
    if (op.status!=RemoteAdOperation.Status.UNCERTAIN or op.action!="increase_budget"
            or op.result_payload.get("dispatch")!=MARKER or meta.get("stage")!="funding_possible"
            or meta.get("ad_write_possible") or meta.get("ad_receipt") or meta.get("transfer_id")
            or meta.get("binding")!=binding(c,op.advertisement)
            or op.request_payload.get("consent_binding")!=meta.get("binding")
            or op.request_payload.get("automatic_execution") is not True
            or not op.request_payload.get("proposal_key")
            or op.request_payload.get("action")!=op.action
            or op.request_payload.get("campaign_id")!=str(c.pk)
            or op.request_payload.get("ad_id")!=str(op.advertisement_id)
            or op.request_payload.get("customer_id")!=str(c.customer_id)):
        return False
    quote=parse_managed_increase_quote(op.request_payload,allow_expired=True)
    if quote.ton!=transfer.amount:
        return False
    wallet=Wallet.objects.select_for_update().filter(customer=c.customer).first()
    if not wallet or wallet.reserved_irr<quote.total or wallet.available_irr<0:
        return False
    entries=list(WalletLedgerEntry.objects.filter(idempotency_key__startswith=f"budget-{op.pk}-")[:2])
    if (len(entries)!=1 or entries[0].wallet_id!=wallet.pk or entries[0].related_order_id is not None
            or entries[0].idempotency_key!=f"budget-{op.pk}-reserve"
            or entries[0].entry_type!=WalletLedgerEntry.EntryType.RESERVATION or entries[0].amount_irr!=quote.total):
        return False
    latest=wallet.ledger_entries.order_by("-created_at","-pk").first()
    if not latest or (latest.balance_after_available,latest.balance_after_reserved)!=(wallet.available_irr,wallet.reserved_irr):
        return False
    release_managed_budget_reservation(c.customer,op.pk,amount_irr=quote.total)
    op.status=RemoteAdOperation.Status.REJECTED
    op.note="عدم انتقال اعتبار تأیید شد؛ رزرو استفاده‌نشده به کیف پول بازگشت."
    op.result_payload={**op.result_payload,"financial":{**meta,"stage":"failed_released","release_irr":quote.total}}
    op.save(update_fields=["status","note","result_payload","updated_at"])
    AuditLog.objects.create(actor=None,action="remote_ad.budget_failed_released",
        entity_type="remote_ad_operation",entity_id=op.pk,new_state={"amount_irr":quote.total,"transfer_id":str(transfer.pk)})
    notify_customer(c.customer,"رزرو افزایش اعتبار آزاد شد",op.note,related_campaign_id=c.pk)
    return True


@transaction.atomic
def _apply(row,evidence,campaign_id,identity,*,actor=None):
    c=Campaign.objects.select_for_update().get(pk=campaign_id)
    op=None
    if row.operation_id:
        op=RemoteAdOperation.objects.select_for_update().get(pk=row.operation_id)
    elif row.order_id:
        AdvertisingOrder.objects.select_for_update().get(pk=row.order_id)
    t=AccountFundingTransfer.objects.select_for_update().get(pk=row.pk)
    if (actor is None and not enabled()):
        return False
    if (t.status!=T.UNCERTAIN or t.reconcile_attempts!=row.reconcile_attempts
            or t.reconcile_next_at!=row.reconcile_next_at or (actor is None and t.reconcile_reason!="checking")
            or t.updated_at!=row.updated_at or t.transaction_id!=row.transaction_id
            or _source(t,c)!=identity or evidence.get("status") not in {"completed","failed"}
            or not _matches_receipt(t,evidence,identity,evidence["status"])):
        return False
    if evidence["status"]=="completed":
        t.status=T.COMPLETED
        t.confirmed_at=timezone.now()
        # Normalized top-level receipt is required by allocation and budget settlement.
        t.response_payload={**t.response_payload,**evidence,"reconciliation":evidence}
        t.reconcile_reason="confirmed"
    else:
        if (t.response_payload or {}).get("status")=="completed":
            raise ValueError("رسید موفق قبلی وجود دارد.")
        t.status=T.FAILED
        t.response_payload={**t.response_payload,"reconciliation":evidence}
        released=bool(op and _release_failed_budget(c,op,t,identity))
        t.reconcile_reason="released" if released else "failed_review"
    t.save(update_fields=["status","confirmed_at","response_payload","reconcile_reason","updated_at"])
    AuditLog.objects.create(actor=actor,action="account_funding_transfer.auto_reconciled" if actor is None else "account_funding_transfer.reconciled",
        entity_type="account_funding_transfer",entity_id=t.pk,
        new_state={"status":t.status,"reason":t.reconcile_reason,"transaction_id":t.transaction_id})
    return True


def reconcile_next():
    if not enabled():
        return "disabled"
    qs=transfer_candidates()
    pk=_eligible(qs,timezone.now()).order_by(F("reconcile_next_at").asc(nulls_first=True),"created_at","pk").values_list("pk",flat=True).first()
    if not pk:
        return "idle"
    row=_claim(AccountFundingTransfer,pk,qs)
    if not row:
        return "idle"
    try:
        campaign_id=_campaign_id(row)
        c=Campaign.objects.get(pk=campaign_id)
        identity=_source(row,c)
        evidence=_provider_evidence(row,identity)
        if _apply(row,evidence,campaign_id,identity):
            return "reconciled"
        _outcome(AccountFundingTransfer,row,"context_changed")
        return "deferred"
    except Exception:
        _outcome(AccountFundingTransfer,row,"exhausted" if row.reconcile_attempts>=MAX_ATTEMPTS else "evidence_pending")
        logger.warning("Funding reconciliation deferred",extra={"operation_id":str(row.pk)})
        return "deferred"


def allocation_review():
    return AdvertisingOrder.objects.filter(status=O.SUBMITTING).filter(
        Q(reconcile_attempts__gte=MAX_ATTEMPTS)|Q(updated_at__lte=timezone.now()-STALE))


def transfer_review():
    qs=AccountFundingTransfer.objects.filter(
        Q(status=T.UNCERTAIN,transaction_id="")|Q(status=T.UNCERTAIN,reconcile_attempts__gte=MAX_ATTEMPTS)
        |Q(status=T.UNCERTAIN)&~Q(direction=AccountFundingTransfer.Direction.MAIN_TO_RELATED)
        |Q(status=T.EXECUTING,updated_at__lte=timezone.now()-STALE)|Q(status=T.FAILED,reconcile_reason="failed_review"))
    if not enabled():
        return AccountFundingTransfer.objects.filter(Q(pk__in=qs.values("pk"))|Q(status=T.UNCERTAIN))
    return qs


def summary():
    return {"enabled":enabled(),
        "allocation_due":_eligible(allocation_candidates(),timezone.now()).count(),
        "allocation_review":allocation_review().count(),
        "transfer_due":_eligible(transfer_candidates(),timezone.now()).count(),
        "transfer_review":transfer_review().count(),
        "transfers_confirmed":AuditLog.objects.filter(action="account_funding_transfer.auto_reconciled",new_state__status=T.COMPLETED).count(),
        "reserves_released":AccountFundingTransfer.objects.filter(reconcile_reason="released",status=T.FAILED).count()}
