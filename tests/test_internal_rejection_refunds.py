import pytest
from django.core.management import call_command
from django.urls import reverse
from apps.accounts.models import User
from apps.campaigns.models import Campaign, TelegramAdvertisement
from apps.finance.models import AdvertisingOrder, RefundRequest, WalletLedgerEntry
from apps.finance.services import ensure_wallet, credit_wallet_deposit, reserve_for_order
from apps.finance.rejection_refunds import refund_internal_rejection
from apps.operations.review import review_campaign
from apps.policies.models import OpsPolicyReview
from apps.policies.services.policy_versions import get_active_policy_version


def setup_paid(customer):
    wallet = ensure_wallet(customer)
    credit_wallet_deposit(wallet, 3000000, "reject-seed")
    campaign = Campaign.objects.create(customer=customer, name="Rejected test", status=Campaign.Status.PENDING_REVIEW)
    order = AdvertisingOrder.objects.create(customer=customer, campaign_id=campaign.pk,
        status=AdvertisingOrder.Status.PAID, total_irr=2600000, advertising_budget_irr=2500000, service_fee_irr=100000)
    reserve_for_order(wallet, order.total_irr, order.pk, f"reserve-{order.pk}")
    return campaign, order, wallet


@pytest.mark.django_db
def test_internal_rejection_refunds_full_order_once(client, customer_user):
    campaign, order, wallet = setup_paid(customer_user.customer_profile)
    admin = User.objects.create_user(username="reject-admin", role=User.Role.ADMIN)
    review_campaign(campaign.pk, actor=admin, decision="reject", reason="رد آزمایشی")
    campaign.refresh_from_db()
    order.refresh_from_db()
    wallet.refresh_from_db()
    assert campaign.status == Campaign.Status.REJECTED
    assert order.status == AdvertisingOrder.Status.CANCELLED
    assert wallet.available_irr == 3000000
    assert wallet.reserved_irr == 0
    assert RefundRequest.objects.get(order=order).status == RefundRequest.Status.PAID
    assert refund_internal_rejection(campaign.pk) == 0
    assert WalletLedgerEntry.objects.filter(related_order_id=order.pk,
        entry_type=WalletLedgerEntry.EntryType.RESERVATION_RELEASE).count() == 1
    client.force_login(customer_user)
    assert client.post(reverse("campaigns:delete", args=[campaign.pk])).status_code == 302
    campaign.refresh_from_db()
    assert campaign.customer_hidden_at is not None
    assert AdvertisingOrder.objects.filter(pk=order.pk).exists()
    assert OpsPolicyReview.objects.filter(campaign=campaign).exists()
    assert campaign.name not in client.get(reverse("campaigns:list")).content.decode()


@pytest.mark.django_db
def test_legacy_rejection_dry_run_and_reconcile(customer_user):
    campaign, order, wallet = setup_paid(customer_user.customer_profile)
    admin = User.objects.create_user(username="legacy-admin", role=User.Role.ADMIN)
    campaign.status = Campaign.Status.REJECTED
    campaign.save(update_fields=["status"])
    OpsPolicyReview.objects.create(campaign=campaign, reviewer=admin, decision="reject",
        reason_customer_fa="رد", policy_version_code=get_active_policy_version().code)
    call_command("reconcile_rejected_campaigns")
    wallet.refresh_from_db()
    assert wallet.reserved_irr == order.total_irr
    assert not RefundRequest.objects.filter(order=order).exists()
    call_command("reconcile_rejected_campaigns", apply=True)
    call_command("reconcile_rejected_campaigns", apply=True)
    wallet.refresh_from_db()
    assert wallet.reserved_irr == 0
    assert wallet.available_irr == 3000000


@pytest.mark.django_db
def test_linked_rejection_never_releases_money(customer_user):
    campaign, order, wallet = setup_paid(customer_user.customer_profile)
    admin = User.objects.create_user(username="linked-admin", role=User.Role.ADMIN)
    campaign.status = Campaign.Status.REJECTED
    campaign.save(update_fields=["status"])
    OpsPolicyReview.objects.create(campaign=campaign, reviewer=admin, decision="reject",
        reason_customer_fa="رد", policy_version_code=get_active_policy_version().code)
    TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="123")
    with pytest.raises(ValueError):
        refund_internal_rejection(campaign.pk)
    wallet.refresh_from_db()
    assert wallet.reserved_irr == order.total_irr
