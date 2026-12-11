from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns.models import Campaign, AdvertisingProject, TelegramAdvertisement, RemoteAdOperation
from apps.campaigns.ownership import get_customer_campaign
from apps.finance.models import Payment, AdvertisingOrder, AccountFundingTransfer
from apps.finance.account_funding import fund_platform_managed_transfer
from apps.notifications.models import Notification
from apps.telegram_ads.models import TelegramAdsConnection, RelatedAccountRequest, AccountAssetOperation
from apps.telegram_bot.models import TelegramUserLink, TelegramStaffLink
from apps.operations.integrity_checks import duplicate_groups, missing_unique_indexes, ownership_flags


def rejected(fn):
    with pytest.raises(IntegrityError), transaction.atomic():
        fn()


@pytest.mark.django_db
def test_ad_binding_and_open_operations(customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile)
    def ad(account, remote):
        return TelegramAdvertisement.objects.create(campaign=campaign, remote_account_id=account, remote_ad_id=remote)
    ad("", "")
    ad("", "")
    ad("", "9")
    rejected(lambda: ad("", "9"))
    a = ad("account-a", "9")
    ad("account-b", "9")
    rejected(lambda: ad("account-a", "9"))
    RemoteAdOperation.objects.create(advertisement=a, action="pause", status="completed")
    op = RemoteAdOperation.objects.create(advertisement=a, action="pause", status="pending")
    rejected(lambda: RemoteAdOperation.objects.create(advertisement=a, action="resume", status="uncertain"))
    op.status = "completed"
    op.save(update_fields=["status"])
    RemoteAdOperation.objects.create(advertisement=a, action="resume", status="executing")
    rejected(lambda: RemoteAdOperation.objects.filter(pk=op.pk).update(status="pending"))


@pytest.mark.django_db
def test_payment_and_notification_guards(customer_user):
    customer = customer_user.customer_profile
    def pay(ref, gateway="fake"):
        return Payment.objects.create(customer=customer, provider_reference=ref,
            gateway=gateway, amount_irr=1000, idempotency_key=str(uuid4()))
    pay("")
    pay("")
    pay("ref-1")
    pay("ref-1", "zibal")
    rejected(lambda: pay("ref-1"))
    def notification(key):
        return Notification.objects.create(customer=customer, title="test", event_key=key)
    notification("")
    notification("")
    notification("once")
    rejected(lambda: notification("once"))


@pytest.mark.django_db
def test_account_binding_and_unresolved_asset_guard(customer_user):
    customer = customer_user.customer_profile
    other = User.objects.create_user(username="other-guard").customer_profile
    def related(owner, remote):
        return RelatedAccountRequest.objects.create(customer=owner, main_account_id="central",
            remote_account_id=remote, title="test", consent_at=timezone.now())
    row = related(customer, "child")
    rejected(lambda: related(other, "child"))
    def asset(state):
        return AccountAssetOperation.objects.create(account=row, action="create", state=state)
    asset("completed")
    active = asset("executing")
    rejected(lambda: asset("uncertain"))
    active.state = "completed"
    active.save(update_fields=["state"])
    asset("uncertain")
    def connection(owner, remote, fingerprint, default=False):
        return TelegramAdsConnection.objects.create(customer=owner, connection_type="customer_owned",
            remote_account_id=remote, token_fingerprint=fingerprint, encrypted_access_token="test", is_default=default)
    connection(customer, "owned", "a"*64, True)
    rejected(lambda: connection(other, "owned", "b"*64))
    rejected(lambda: connection(other, "owned-2", "a"*64))
    rejected(lambda: TelegramAdsConnection.objects.create(customer=customer, connection_type="platform_managed",
        remote_account_id="child", related_account=row, is_default=True))
    TelegramAdsConnection.objects.create(customer=customer, connection_type="platform_managed",
        remote_account_id="child", related_account=row, is_default=False)


@pytest.mark.django_db
def test_active_bot_links_only(customer_user):
    customer = customer_user.customer_profile
    for model, owner in [(TelegramUserLink, {"customer":customer}), (TelegramStaffLink, {"user":customer_user})]:
        model.objects.create(**owner, telegram_user_id=8, chat_id=8, is_active=False)
        model.objects.create(**owner, telegram_user_id=8, chat_id=8, is_active=False)
        row = model.objects.create(**owner, telegram_user_id=8, chat_id=8)
        rejected(lambda: model.objects.create(**owner, telegram_user_id=8, chat_id=8))
        model.objects.filter(pk=row.pk).update(is_active=False)
        model.objects.create(**owner, telegram_user_id=8, chat_id=8)


@pytest.mark.django_db
def test_schema_and_cross_owner_audit(customer_user):
    customer = customer_user.customer_profile
    other = User.objects.create_user(username="other-audit").customer_profile
    project = AdvertisingProject.objects.create(customer=other, name="test")
    campaign = Campaign.objects.create(customer=customer, project=project)
    assert ownership_flags()["campaign_project"] == 1
    assert not any(duplicate_groups().values())
    assert missing_unique_indexes() == []
    with pytest.raises(Http404):
        get_customer_campaign(customer, campaign.pk)


@pytest.mark.django_db
def test_wrong_order_stops_before_transfer(customer_user):
    customer = customer_user.customer_profile
    other = User.objects.create_user(username="other-funding").customer_profile
    row = RelatedAccountRequest.objects.create(customer=customer, status="provisioned", title="test",
        consent_at=timezone.now(), main_account_id="main", remote_account_id="child")
    conn = TelegramAdsConnection.objects.create(customer=customer, connection_type="platform_managed",
        remote_account_id="child", related_account=row, currency="TON")
    campaign = Campaign.objects.create(customer=customer, telegram_connection=conn)
    order = AdvertisingOrder.objects.create(customer=other, campaign_id=campaign.pk)
    with patch("apps.finance.account_funding.TelegramAdsClient") as api:
        with pytest.raises(ValueError):
            fund_platform_managed_transfer(campaign, amount=Decimal("1"), idempotency_key="invalid", order=order)
        api.assert_not_called()
    assert not AccountFundingTransfer.objects.exists()


@pytest.mark.django_db
def test_setup_beat_uses_config_and_preserves_disabled(settings):
    from django.core.management import call_command
    from django_celery_beat.models import PeriodicTask
    from apps.operations.integrity_checks import periodic_task_flags
    settings.CELERY_BEAT_SCHEDULE = {
        "test-periodic": {"task": "apps.operations.tasks.task_refresh_system_health",
                          "schedule": 180.0, "options": {"expire_seconds": 170}},
    }
    call_command("setup_beat", "--dry-run")
    assert not PeriodicTask.objects.filter(name="test-periodic").exists()
    call_command("setup_beat")
    row = PeriodicTask.objects.get(name="test-periodic")
    assert row.interval.every == 180 and row.expire_seconds == 170
    assert not any(periodic_task_flags().values())
    row.enabled = False
    row.save(update_fields=["enabled"])
    call_command("setup_beat")
    row.refresh_from_db()
    assert not row.enabled
    assert periodic_task_flags()["disabled"] == ["test-periodic"]


@pytest.mark.django_db
def test_database_scheduler_import_keeps_expiry_and_audit_clean(settings):
    from celery import Celery
    from django.core.management import call_command
    from django_celery_beat.models import PeriodicTask
    from django_celery_beat.schedulers import ModelEntry
    from apps.operations.integrity_checks import periodic_task_flags

    # Exercise the same importer as DatabaseScheduler.update_from_dict on startup.
    entries = dict(settings.CELERY_BEAT_SCHEDULE)
    assert any(item.get("options", {}).get("expire_seconds") for item in entries.values())
    call_command("setup_beat")
    app = Celery("gramads-test-beat", broker="memory://")
    try:
        for name, item in entries.items():
            entry = ModelEntry.from_entry(name, app=app, **item)
            row = PeriodicTask.objects.get(name=name)
            expected = item.get("options", {}).get("expire_seconds")
            assert row.expire_seconds == expected
            assert entry.options.get("expires") == expected
        assert not any(periodic_task_flags().values())
        name = next(n for n, item in entries.items() if item.get("options", {}).get("expire_seconds"))
        PeriodicTask.objects.filter(name=name).update(expire_seconds=None)
        assert name in periodic_task_flags()["schedule_drift"]
        call_command("setup_beat")
        assert not any(periodic_task_flags().values())
    finally:
        app.close()


@pytest.mark.django_db
def test_setup_beat_rejects_legacy_expiry_spelling(settings):
    from django.core.management import call_command, CommandError
    from django_celery_beat.models import PeriodicTask
    settings.CELERY_BEAT_SCHEDULE = {
        "legacy-expiry": {"task": "apps.operations.tasks.task_refresh_system_health",
                          "schedule": 180.0, "options": {"expires": 170}},
    }
    with pytest.raises(CommandError):
        call_command("setup_beat")
    assert not PeriodicTask.objects.filter(name="legacy-expiry").exists()
