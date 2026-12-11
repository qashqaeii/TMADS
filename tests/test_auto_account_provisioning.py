from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.core.models import AuditLog
from apps.finance.models import AccountFundingTransfer, WalletLedgerEntry
from apps.notifications.models import SmsContact
from apps.policies.constants import OperatorAuthorizationState
from apps.policies.models import OperatorAdvertisingAuthorization
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection
from apps.telegram_ads.services import auto_provisioning as auto
from apps.telegram_ads.services.related_accounts import request_account, execute_account, reject_account

A, S = RelatedAccountRequest.AutoState, RelatedAccountRequest.Status
DATA = {"title":"Company","full_name":"Company Ltd","email":"test@example.invalid",
        "phone_number":"+989121234567","country":"Iran","city":"Tehran","consent":"on"}


@pytest.fixture
def ready(customer_user, settings):
    settings.GRAMADS_AUTO_ACCOUNT_ENABLED = True
    settings.GRAMADS_AUTO_ACCOUNT_DAILY_MAX = 5
    settings.TELEGRAM_ADS_WRITE_ENABLED = True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    settings.TELEGRAM_ADS_RELATED_ACCOUNTS_ENABLED = True
    settings.TELEGRAM_ADS_API_TOKEN = "test-token"
    OperatorAdvertisingAuthorization.objects.filter(is_current=True).update(is_current=False)
    OperatorAdvertisingAuthorization.objects.create(state=OperatorAuthorizationState.APPROVED,
        documented_basis="test approval",is_current=True)
    customer_user.mobile = "09121234567"
    customer_user.save(update_fields=["mobile"])
    SmsContact.objects.create(customer=customer_user.customer_profile,phone=customer_user.mobile)
    return customer_user


def requested(user):
    return request_account(user,DATA,automatic_consent=True)


def provider(api):
    api.return_value.get_account.return_value={"account_id":"central","currency":"TON"}
    api.return_value.create_related_account.return_value={"account_id":"child"}
    api.return_value.get_account_info.return_value={"account_id":"child","title":"Company"}


def connector(row, *, actor=None):
    assert actor is None
    return TelegramAdsConnection.objects.create(customer=row.customer,related_account=row,
        remote_account_id=row.remote_account_id,connection_type="platform_managed",
        currency="TON",status="connected")


@pytest.mark.django_db
def test_opt_in_and_no_backfill(ready,settings):
    row=request_account(ready,DATA)
    assert not row.auto_state
    assert auto.process_next()=="idle"
    settings.GRAMADS_AUTO_ACCOUNT_ENABLED=False
    assert not auto.enabled()
    assert auto.process_next()=="idle"


@pytest.mark.django_db
def test_unverified_contact_can_resume_after_otp(ready):
    SmsContact.objects.filter(customer=ready.customer_profile).delete()
    row=requested(ready)
    assert row.auto_state==A.MANUAL and row.auto_reason=="phone_unverified"
    with pytest.raises(ValueError):
        auto.resume_verified(ready)
    SmsContact.objects.create(customer=ready.customer_profile,phone=ready.mobile,enabled=False)
    auto.resume_verified(ready)
    row.refresh_from_db()
    assert row.auto_state==A.QUEUED
    with pytest.raises(ValueError):
        auto.resume_verified(ready)


@pytest.mark.django_db
def test_receipt_then_connection_no_repeat_no_financial_write(ready):
    row=requested(ready)
    with patch.object(auto,"TelegramAdsClient") as api, patch.object(auto,"ensure_platform_managed_connection",side_effect=connector):
        provider(api)
        assert auto.process_next()=="receipt_recorded"
        row.refresh_from_db()
        assert row.status==S.UNCERTAIN and row.auto_state==A.RECOVERY and row.remote_account_id=="child"
        assert not TelegramAdsConnection.objects.exists()
        auto.process_next()
        auto.process_next()
        api.return_value.create_related_account.assert_called_once_with(title=row.title,
            details=row.details,idempotency_key="tmads-account-"+str(row.pk))
    row.refresh_from_db()
    assert row.status==S.PROVISIONED and row.auto_state==A.DONE and row.details=={}
    assert TelegramAdsConnection.objects.filter(customer=row.customer,remote_account_id="child").count()==1
    assert AuditLog.objects.filter(action="related_account.auto.done",actor__isnull=True).count()==1
    assert not AccountFundingTransfer.objects.exists() and not WalletLedgerEntry.objects.exists()


@pytest.mark.django_db
def test_ambiguous_create_never_replayed(ready):
    row=requested(ready)
    with patch.object(auto,"TelegramAdsClient") as api:
        provider(api)
        api.return_value.create_related_account.side_effect=TimeoutError
        auto.process_next()
        auto.process_next()
        api.return_value.create_related_account.assert_called_once()
    row.refresh_from_db()
    assert row.status==S.UNCERTAIN and row.auto_state==A.UNCERTAIN and row.auto_write_at
    assert not row.remote_account_id
    with pytest.raises(ValueError):
        requested(ready)


@pytest.mark.django_db
def test_known_receipt_retries_read_only(ready):
    row=requested(ready)
    with patch.object(auto,"TelegramAdsClient") as api, patch.object(auto,"ensure_platform_managed_connection",side_effect=connector):
        provider(api)
        auto.process_next()
        api.return_value.get_account_info.side_effect=TimeoutError
        auto.process_next()
        row.refresh_from_db()
        assert row.auto_state==A.RECOVERY and row.remote_account_id=="child"
        RelatedAccountRequest.objects.filter(pk=row.pk).update(auto_recovery_at=timezone.now()-timedelta(minutes=6))
        api.return_value.get_account_info.side_effect=None
        auto.process_next()
        api.return_value.create_related_account.assert_called_once()
    row.refresh_from_db()
    assert row.auto_state==A.DONE and row.auto_recovery_attempts==2


@pytest.mark.django_db
@pytest.mark.parametrize("change",["disabled","content","expired","suspended","quota"])
def test_ineligible_does_not_create(ready,settings,change):
    row=requested(ready)
    if change=="disabled":
        settings.GRAMADS_AUTO_ACCOUNT_ENABLED=False
    elif change=="content":
        RelatedAccountRequest.objects.filter(pk=row.pk).update(title="changed")
    elif change=="expired":
        RelatedAccountRequest.objects.filter(pk=row.pk).update(auto_requested_at=timezone.now()-timedelta(hours=1))
    elif change=="suspended":
        ready.customer_profile.is_suspended=True
        ready.customer_profile.save(update_fields=["is_suspended"])
    else:
        other=User.objects.create_user(username="quota-other")
        RelatedAccountRequest.objects.create(customer=other.customer_profile,title="Other",
            consent_at=timezone.now(),auto_write_at=timezone.now())
        settings.GRAMADS_AUTO_ACCOUNT_DAILY_MAX=1
    with patch.object(auto,"TelegramAdsClient") as api:
        provider(api)
        auto.process_next()
        api.return_value.create_related_account.assert_not_called()
    row.refresh_from_db()
    assert row.auto_state==A.MANUAL and row.status==S.PENDING


@pytest.mark.django_db
def test_stale_and_manager_competition(ready):
    row=requested(ready)
    assert auto._claim(row.pk)
    assert not auto._claim(row.pk)
    manager=User.objects.create_user(username="account-manager",role=User.Role.ADMIN)
    with pytest.raises(ValueError):
        execute_account(row.pk,manager)
    with pytest.raises(ValueError):
        reject_account(row.pk,manager,"test")
    auto._mark_write(row.pk,"central")
    RelatedAccountRequest.objects.filter(pk=row.pk).update(auto_claimed_at=timezone.now()-timedelta(hours=1))
    with patch.object(auto,"TelegramAdsClient") as api:
        auto.process_next()
        api.assert_not_called()
    row.refresh_from_db()
    assert row.auto_state==A.UNCERTAIN and row.status==S.UNCERTAIN


@pytest.mark.django_db
def test_manager_exception_queue_and_customer_page(client,ready):
    row=requested(ready)
    client.force_login(ready)
    assert client.get(reverse("accounts:related_account")).status_code==200
    manager=User.objects.create_user(username="queue-manager",role=User.Role.ADMIN)
    client.force_login(manager)
    url=reverse("operations:related_accounts")
    assert row not in list(client.get(url).context["page_obj"])
    assert row in list(client.get(url,{"status":"pending"}).context["page_obj"])
    row.auto_state=A.MANUAL
    row.save(update_fields=["auto_state"])
    assert row in list(client.get(url).context["page_obj"])
