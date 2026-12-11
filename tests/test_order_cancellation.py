import pytest
from unittest.mock import patch
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign, CampaignAutoSubmission, CampaignStatusHistory, TelegramAdvertisement
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer, Payment, RefundRequest, WalletLedgerEntry
from apps.finance.services import ensure_wallet, credit_wallet_deposit, reserve_for_order
from apps.finance.order_cancellation import cancel_paid_order, can_cancel
from apps.finance.refunds import create_refund_request, approve_refund
from apps.telegram_ads.models import APIRequestLog
from apps.operations.autonomous_submission import _claim_job

A=CampaignAutoSubmission.State
R=RefundRequest.Status


@pytest.fixture
def paid(customer_user,settings):
    settings.GRAMADS_AUTO_CANCEL_ENABLED=True
    customer=customer_user.customer_profile
    campaign=Campaign.objects.create(customer=customer,status=Campaign.Status.PENDING_REVIEW,name="Cancellation")
    order=AdvertisingOrder.objects.create(customer=customer,campaign_id=campaign.pk,
        status=AdvertisingOrder.Status.PAID,total_irr=600000,advertising_budget_irr=500000,service_fee_irr=100000)
    wallet=ensure_wallet(customer)
    credit_wallet_deposit(wallet,1000000,"cancel-seed")
    reserve_for_order(wallet,order.total_irr,order.pk,"cancel-reserve")
    return campaign,order,wallet


def cancel(user,paid):
    campaign,order,_=paid
    return cancel_paid_order(actor=user,campaign_id=campaign.pk,order_id=order.pk,expected_total_irr=order.total_irr)


@pytest.mark.django_db
def test_full_release_exactly_once(customer_user,paid):
    campaign,order,wallet=paid
    assert can_cancel(campaign,order)
    with patch("apps.telegram_ads.client.TelegramAdsClient._run") as provider:
        first=cancel(customer_user,paid)
        second=cancel(customer_user,paid)
        provider.assert_not_called()
    assert first.pk==second.pk
    campaign.refresh_from_db()
    order.refresh_from_db()
    wallet.refresh_from_db()
    assert first.status==R.PAID and first.amount_irr==600000
    assert campaign.status==Campaign.Status.CANCELLED and order.status==AdvertisingOrder.Status.CANCELLED
    assert wallet.available_irr==1000000 and wallet.reserved_irr==0
    assert WalletLedgerEntry.objects.filter(related_order_id=order.pk,
        entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE).count()==1
    assert RefundRequest.objects.filter(order=order).count()==1
    assert not AccountFundingTransfer.objects.exists()


@pytest.mark.django_db
def test_closes_queued_and_running_before_submission(customer_user,paid):
    campaign,order,wallet=paid
    job=CampaignAutoSubmission.objects.create(campaign=campaign,order_id=order.pk,
        acceptance_id=order.pk,fingerprint="a"*64,state=A.QUEUED)
    assert _claim_job(job.pk)
    cancel(customer_user,paid)
    job.refresh_from_db()
    assert job.state==A.CLOSED and job.reason=="customer_cancelled"
    assert not _claim_job(job.pk)


@pytest.mark.django_db
def test_open_refund_reused(customer_user,paid):
    campaign,order,wallet=paid
    refund=create_refund_request(customer=campaign.customer,order=order,reason="test")
    assert cancel(customer_user,paid).pk==refund.pk
    assert RefundRequest.objects.filter(order=order).count()==1


@pytest.mark.django_db
@pytest.mark.parametrize("risk",["remote","history","api","pending_payment","other_order","review","wallet","claimed","disabled"])
def test_unsafe_cancel_preserves_reserve(customer_user,paid,settings,risk):
    campaign,order,wallet=paid
    if risk=="remote":
        TelegramAdvertisement.objects.create(campaign=campaign,remote_ad_id="123")
    elif risk=="history":
        CampaignStatusHistory.objects.create(campaign=campaign,from_status="submitting",to_status="pending_review")
    elif risk=="api":
        APIRequestLog.objects.create(operation="create_ad",success=False,meta={"campaign_id":str(campaign.pk)})
    elif risk=="pending_payment":
        Payment.objects.create(customer=campaign.customer,order=order,amount_irr=order.total_irr,
            status=Payment.Status.REDIRECTED,idempotency_key="pending-payment")
    elif risk=="other_order":
        AdvertisingOrder.objects.create(customer=campaign.customer,campaign_id=campaign.pk)
    elif risk=="review":
        RefundRequest.objects.create(customer=campaign.customer,order=order,amount_irr=order.total_irr,status=R.REVIEW)
    elif risk=="wallet":
        type(wallet).objects.filter(pk=wallet.pk).update(available_irr=400001)
    elif risk=="claimed":
        campaign.status=Campaign.Status.SUBMITTING
        campaign.save(update_fields=["status"])
    else:
        settings.GRAMADS_AUTO_CANCEL_ENABLED=False
    with pytest.raises(ValueError):
        cancel(customer_user,paid)
    wallet.refresh_from_db()
    assert wallet.reserved_irr==600000
    assert not WalletLedgerEntry.objects.filter(related_order_id=order.pk,entry_type="reservation_release").exists()


@pytest.mark.django_db
def test_wrong_owner_and_amount(customer_user,paid):
    campaign,order,wallet=paid
    other=User.objects.create_user(username="cancel-other")
    with pytest.raises(PermissionDenied):
        cancel(other,paid)
    with pytest.raises(ValueError):
        cancel_paid_order(actor=customer_user,campaign_id=campaign.pk,order_id=order.pk,expected_total_irr=1)
    wallet.refresh_from_db()
    assert wallet.reserved_irr==600000


@pytest.mark.django_db
def test_rollback_on_failure(customer_user,paid):
    campaign,order,wallet=paid
    with patch("apps.finance.order_cancellation.notify_customer",side_effect=RuntimeError("test")):
        with pytest.raises(RuntimeError):
            cancel(customer_user,paid)
    wallet.refresh_from_db()
    order.refresh_from_db()
    campaign.refresh_from_db()
    assert wallet.reserved_irr==600000 and wallet.available_irr==400000
    assert order.status==AdvertisingOrder.Status.PAID and campaign.status==Campaign.Status.PENDING_REVIEW
    assert not RefundRequest.objects.filter(order=order).exists()


@pytest.mark.django_db
def test_post_only_and_customer_owned(client,customer_user,paid):
    campaign,order,wallet=paid
    url=reverse("finance:cancel_order",args=[order.pk])
    client.force_login(User.objects.create_user(username="cancel-intruder"))
    assert client.post(url,{"expected_total_irr":order.total_irr}).status_code==404
    client.force_login(customer_user)
    assert client.get(url).status_code==405
    assert client.get(reverse("finance:refunds")).status_code==200
    assert client.post(url,{"expected_total_irr":order.total_irr,"return_to":"campaign"}).status_code==302
    order.refresh_from_db()
    assert order.status==AdvertisingOrder.Status.CANCELLED


@pytest.mark.django_db
def test_manual_approval_also_blocks_ambiguous_send(customer_user,paid):
    campaign,order,wallet=paid
    refund=create_refund_request(customer=campaign.customer,order=order,reason="test")
    APIRequestLog.objects.create(operation="create_ad",success=False,meta={"campaign_id":str(campaign.pk)})
    manager=User.objects.create_user(username="cancel-manager",role=User.Role.ADMIN)
    with pytest.raises(ValueError):
        approve_refund(refund,actor=manager)
    wallet.refresh_from_db()
    assert wallet.reserved_irr==600000
