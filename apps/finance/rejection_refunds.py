"""Release a fully reserved, internally rejected campaign order exactly once."""
from django.db import transaction

from apps.campaigns.models import Campaign
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, Payment, RefundRequest, Wallet, WalletLedgerEntry
from apps.finance.services import outstanding_order_reservation, release_reservation_for_order
from apps.notifications.services import notify_customer


@transaction.atomic
def refund_internal_rejection(campaign_id, *, actor=None, apply=True):
    """Return amount in IRR; dry run validates without writing any records."""
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    if campaign.status != Campaign.Status.REJECTED:
        raise ValueError("کمپین در وضعیت رد شده نیست.")
    review = campaign.ops_policy_reviews.first()
    if not review or review.decision != "reject":
        raise ValueError("رد داخلی مستند یافت نشد.")
    if campaign.remote_ads.exclude(remote_ad_id="").exists() or campaign.status_history.filter(
        to_status__in=[Campaign.Status.SUBMITTING, Campaign.Status.AWAITING_TELEGRAM,
                       Campaign.Status.ACTIVE, Campaign.Status.RECONCILIATION]
    ).exists():
        raise ValueError("کمپین سابقه ارسال دارد؛ تطبیق دستی لازم است.")
    orders = list(AdvertisingOrder.objects.select_for_update().filter(campaign_id=campaign.pk)[:2])
    if len(orders) != 1 or orders[0].customer_id != campaign.customer_id:
        raise ValueError("سفارش یکتای معتبر یافت نشد.")
    order = orders[0]
    wallet = Wallet.objects.select_for_update().filter(customer_id=campaign.customer_id).first()
    if wallet is None:
        raise ValueError("کیف پول یافت نشد.")
    key = f"refund-release-order-{order.pk}"
    existing = WalletLedgerEntry.objects.filter(idempotency_key=key).first()
    if order.status == AdvertisingOrder.Status.CANCELLED:
        if (existing and existing.wallet_id == wallet.pk and existing.related_order_id == order.pk
                and existing.entry_type == WalletLedgerEntry.EntryType.RESERVATION_RELEASE
                and existing.amount_irr == order.total_irr and order.total_irr > 0
                and outstanding_order_reservation(wallet, order.pk) == 0):
            return 0
        raise ValueError("سفارش لغوشده نیازمند تطبیق است.")
    if order.status != AdvertisingOrder.Status.PAID or existing:
        raise ValueError("وضعیت سفارش برای بازپرداخت خودکار معتبر نیست.")
    from apps.finance.order_cancellation import assert_unsubmitted, assert_full_reservation
    assert_unsubmitted(campaign,order)
    assert_full_reservation(order,wallet)
    if AccountFundingTransfer.objects.filter(order=order).exists() or Payment.objects.filter(
        order=order, status=Payment.Status.REDIRECTED
    ).exists():
        raise ValueError("انتقال اعتبار یا پرداخت در جریان؛ تطبیق دستی لازم است.")
    if WalletLedgerEntry.objects.filter(related_order_id=order.pk).exclude(
        wallet=wallet, entry_type=WalletLedgerEntry.EntryType.RESERVATION
    ).exists():
        raise ValueError("سابقه مالی سفارش نیازمند تطبیق است.")
    if (order.total_irr <= 0 or wallet.reserved_irr < order.total_irr
            or outstanding_order_reservation(wallet, order.pk) != order.total_irr):
        raise ValueError("رزرو کامل سفارش یافت نشد.")
    requests = list(RefundRequest.objects.select_for_update().filter(order=order).exclude(
        status=RefundRequest.Status.REJECTED
    ))
    if len(requests) > 1 or any(r.customer_id != campaign.customer_id or r.amount_irr != order.total_irr
        or r.status not in {RefundRequest.Status.OPEN, RefundRequest.Status.REVIEW} for r in requests):
        raise ValueError("درخواست بازپرداخت نیازمند تطبیق دستی است.")
    if not apply:
        return order.total_irr
    release_reservation_for_order(wallet, order.total_irr, order.pk, key,
                                  description="بازپرداخت خودکار رد داخلی کمپین")
    if requests:
        refund = requests[0]
        refund.status = RefundRequest.Status.PAID
        refund.save(update_fields=["status", "updated_at"])
    else:
        refund = RefundRequest.objects.create(customer=campaign.customer, order=order,
            amount_irr=order.total_irr, status=RefundRequest.Status.PAID,
            reason="بازپرداخت خودکار رد داخلی کمپین")
    order.status = AdvertisingOrder.Status.CANCELLED
    order.save(update_fields=["status", "updated_at"])
    from apps.finance.order_cancellation import close_auto_job
    close_auto_job(campaign)
    AuditLog.objects.create(actor=actor, action="refund.internal_rejection",
        entity_type="refund", entity_id=refund.pk,
        new_state={"campaign_id": str(campaign.pk), "order_id": str(order.pk), "amount_irr": order.total_irr})
    amount = f"{order.total_irr // 10:,}".translate(str.maketrans("0123456789,", "۰۱۲۳۴۵۶۷۸۹٬"))
    notify_customer(campaign.customer, "بازپرداخت کمپین رد شده",
        f"مبلغ {amount} تومان به موجودی قابل استفاده کیف پول شما بازگشت.",
        level="success", related_campaign_id=campaign.pk)
    return order.total_irr
