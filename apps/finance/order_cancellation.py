"""Customer-confirmed cancellation of entirely local, unsubmitted orders.

All mutations share the campaign/order/wallet locks and the existing refund release
key. No provider calls, bank refund, deletion or retry of external operations.
"""
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.core.exceptions import PermissionDenied

from apps.campaigns.models import Campaign, CampaignAutoSubmission, CampaignStatusHistory
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, Payment, RefundRequest, Wallet, WalletLedgerEntry
from apps.finance.services import outstanding_order_reservation, release_reservation_for_order
from apps.notifications.services import notify_customer
from apps.telegram_ads.models import APIRequestLog

ELIGIBLE = {Campaign.Status.PENDING_REVIEW, Campaign.Status.READY_FOR_SUBMISSION}
REMOTE_STATES = {Campaign.Status.SUBMITTING, Campaign.Status.AWAITING_TELEGRAM,
    Campaign.Status.ACTIVE, Campaign.Status.PAUSED, Campaign.Status.COMPLETED,
    Campaign.Status.RECONCILIATION}
A = CampaignAutoSubmission.State
R = RefundRequest.Status
UNSAFE = "سابقه ارسال یا انتقال اعتبار نیازمند تطبیق است؛ آزادسازی خودکار رزرو مجاز نیست."


def enabled():
    return bool(getattr(settings, "GRAMADS_AUTO_CANCEL_ENABLED", False))


def assert_unsubmitted(campaign, order):
    if (AdvertisingOrder.objects.filter(campaign_id=campaign.pk).count()!=1
            or order.customer_id != campaign.customer_id or order.campaign_id != campaign.pk
            or campaign.remote_ads.exists()
            or campaign.status_history.filter(Q(from_status__in=REMOTE_STATES)|Q(to_status__in=REMOTE_STATES)).exists()
            or AccountFundingTransfer.objects.filter(order=order).exists()
            or APIRequestLog.objects.filter(operation__in=["create_ad","create_ad_receipt"],
                meta__campaign_id=str(campaign.pk)).exists()
            or CampaignAutoSubmission.objects.filter(campaign=campaign,state__in=[A.SENT,A.UNCERTAIN]).exists()):
        raise ValueError(UNSAFE)
    if (campaign.telegram_connection_id and
            (campaign.telegram_connection.customer_id != campaign.customer_id
             or campaign.telegram_connection.connection_type == "customer_owned")):
        raise ValueError("مدل مالی سفارش نیازمند بررسی است.")
    if Payment.objects.filter(order=order).filter(
            Q(status__in=[Payment.Status.CREATED,Payment.Status.REDIRECTED]) | ~Q(customer_id=campaign.customer_id)).exists():
        raise ValueError("پرداخت در جریان یا مغایرت مالکیت؛ بررسی مالی لازم است.")


def assert_full_reservation(order, wallet):
    rows = WalletLedgerEntry.objects.filter(related_order_id=order.pk)
    if (wallet.customer_id != order.customer_id or order.total_irr <= 0
            or wallet.reserved_irr < order.total_irr
            or rows.exclude(wallet=wallet,entry_type=WalletLedgerEntry.EntryType.RESERVATION).exists()
            or rows.filter(amount_irr__lte=0).exists()
            or outstanding_order_reservation(wallet,order.pk) != order.total_irr
            or WalletLedgerEntry.objects.filter(idempotency_key=f"refund-release-order-{order.pk}").exists()):
        raise ValueError("رزرو کامل و معتبر سفارش یافت نشد؛ بررسی مالی لازم است.")
    latest = wallet.ledger_entries.order_by("-created_at","-pk").first()
    if (not latest or latest.balance_after_available != wallet.available_irr
            or latest.balance_after_reserved != wallet.reserved_irr or wallet.available_irr < 0):
        raise ValueError("موجودی کیف پول نیازمند تطبیق است.")


def _eligible(campaign, order, wallet, *, requests=None):
    if (campaign.status not in ELIGIBLE or campaign.customer_hidden_at
            or order.status != AdvertisingOrder.Status.PAID
            or AdvertisingOrder.objects.filter(campaign_id=campaign.pk).count()!=1
            or campaign.customer.is_suspended or not campaign.customer.user.is_active):
        raise ValueError("این سفارش در وضعیت قابل لغو فوری نیست.")
    if campaign.project_id and campaign.project.customer_id != campaign.customer_id:
        raise ValueError("مالکیت سفارش نیازمند بررسی است.")
    if campaign.telegram_connection_id:
        related=campaign.telegram_connection.related_account
        if related and related.customer_id != campaign.customer_id:
            raise ValueError("مالکیت حساب نیازمند بررسی است.")
    assert_unsubmitted(campaign,order)
    assert_full_reservation(order,wallet)
    # Do not override an operator's earlier decision or an in-review refund.
    if requests is None:
        requests=list(RefundRequest.objects.filter(order=order))
    if (len(requests)>1 or any(r.customer_id!=campaign.customer_id or r.amount_irr!=order.total_irr
            or r.status!=R.OPEN for r in requests)):
        raise ValueError("درخواست بازپرداخت قبلی نیازمند بررسی است.")


def can_cancel(campaign, order):
    """Display hint only; authoritative checks run inside the mutation transaction."""
    if not enabled() or not order or campaign.status not in ELIGIBLE or order.status!=AdvertisingOrder.Status.PAID:
        return False
    wallet=Wallet.objects.filter(customer_id=campaign.customer_id).first()
    if wallet is None:
        return False
    try:
        _eligible(campaign,order,wallet)
    except ValueError:
        return False
    return True


def _completed(campaign,order,wallet):
    """A duplicate POST can return the original receipt, never credit again."""
    if campaign.status!=Campaign.Status.CANCELLED or order.status!=AdvertisingOrder.Status.CANCELLED:
        return None
    refund=RefundRequest.objects.filter(order=order,customer_id=campaign.customer_id,status=R.PAID,
        amount_irr=order.total_irr).first()
    if (refund and order.total_irr>0 and AuditLog.objects.filter(action="refund.customer_cancelled",
            entity_type="refund",entity_id=refund.pk).exists()
            and WalletLedgerEntry.objects.filter(wallet=wallet,related_order_id=order.pk,
                entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE,
                amount_irr=order.total_irr,idempotency_key=f"refund-release-order-{order.pk}").exists()
            and outstanding_order_reservation(wallet,order.pk)==0):
        return refund
    return None


def close_auto_job(campaign):
    """Under the campaign lock: no worker may subsequently claim a cancelled order."""
    job=CampaignAutoSubmission.objects.select_for_update().filter(campaign=campaign,
        state__in=[A.QUEUED,A.RUNNING,A.MANUAL]).first()
    if job:
        job.state=A.CLOSED
        job.reason="customer_cancelled"
        job.save(update_fields=["state","reason","updated_at"])
        AuditLog.objects.create(actor=None,action="campaign.auto_submission.closed",
            entity_type="campaign",entity_id=campaign.pk,new_state={"job_id":str(job.pk),"reason":"customer_cancelled"})


@transaction.atomic
def cancel_paid_order(*, actor, campaign_id, order_id, expected_total_irr):
    customer=getattr(actor,"customer_profile",None)
    if not getattr(actor,"is_authenticated",False) or not actor.is_active or not customer or customer.is_suspended:
        raise PermissionDenied
    campaign=Campaign.objects.select_for_update().filter(pk=campaign_id,customer=customer,customer_hidden_at__isnull=True).first()
    if not campaign:
        raise PermissionDenied
    # Campaign lock serializes against both automatic and manual submission claims.
    # Lock job before order to match automatic approval's lock order.
    list(CampaignAutoSubmission.objects.select_for_update().filter(campaign=campaign))
    order=AdvertisingOrder.objects.select_for_update().filter(pk=order_id,campaign_id=campaign.pk,customer=customer).first()
    if not order:
        raise PermissionDenied
    if type(expected_total_irr) is not int or expected_total_irr!=order.total_irr:
        raise ValueError("مبلغ سفارش تغییر کرده است؛ صفحه را دوباره باز کنید.")
    wallet=Wallet.objects.select_for_update().filter(customer=customer).first()
    if not wallet:
        raise ValueError("کیف پول یافت نشد.")
    existing=_completed(campaign,order,wallet)
    if existing:
        return existing
    if not enabled():
        raise ValueError("لغو فوری در حال حاضر فعال نیست.")
    requests=list(RefundRequest.objects.select_for_update().filter(order=order))
    _eligible(campaign,order,wallet,requests=requests)
    release_reservation_for_order(wallet,order.total_irr,order.pk,f"refund-release-order-{order.pk}",
        description="لغو سفارش به درخواست مشتری؛ آزادسازی رزرو")
    if requests:
        refund=requests[0]
        refund.status=R.PAID
        refund.save(update_fields=["status","updated_at"])
    else:
        refund=RefundRequest.objects.create(customer=customer,order=order,amount_irr=order.total_irr,
            status=R.PAID,reason="لغو سفارش به درخواست مشتری پیش از ارسال")
    order.status=AdvertisingOrder.Status.CANCELLED
    order.save(update_fields=["status","updated_at"])
    previous=campaign.status
    campaign.status=Campaign.Status.CANCELLED
    campaign.save(update_fields=["status","updated_at"])
    close_auto_job(campaign)
    CampaignStatusHistory.objects.create(campaign=campaign,from_status=previous,to_status=campaign.status,
        note="لغو به درخواست مشتری؛ رزرو به کیف پول بازگشت")
    AuditLog.objects.create(actor=actor,action="refund.customer_cancelled",entity_type="refund",entity_id=refund.pk,
        new_state={"campaign_id":str(campaign.pk),"order_id":str(order.pk),"amount_irr":order.total_irr})
    notify_customer(customer,"سفارش لغو شد","تمام مبلغ رزروشده به موجودی قابل استفاده کیف پول بازگشت.",
        level="success",related_campaign_id=campaign.pk)
    return refund
