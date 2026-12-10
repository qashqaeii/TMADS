from unittest.mock import patch
import pytest
from django.urls import reverse
from apps.accounts.models import User
from apps.campaigns.models import Campaign, TelegramAdvertisement, RemoteAdOperation
from apps.telegram_ads.services.manage_ad import request_operation, execute_operation, parse_request
from apps.telegram_ads.exceptions import TelegramAdsError


def setup_ad(customer_user):
    campaign=Campaign.objects.create(customer=customer_user.customer_profile,status=Campaign.Status.ACTIVE)
    ad=TelegramAdvertisement.objects.create(campaign=campaign,remote_ad_id="101",remote_status="active")
    return campaign,ad


@pytest.mark.django_db
def test_duplicate_requests_and_disabled_write(customer_user,settings):
    settings.TELEGRAM_ADS_WRITE_ENABLED=False
    campaign,ad=setup_ad(customer_user)
    op=request_operation(campaign.pk,actor=customer_user,action="pause")
    with pytest.raises(ValueError):
        request_operation(campaign.pk,actor=customer_user,action="pause")
    manager=User.objects.create_user(username="ops-remote",role=User.Role.ADMIN)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        with pytest.raises(ValueError):
            execute_operation(op.pk,actor=manager)
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status=="pending"


@pytest.mark.django_db
def test_pause_uncertainty_blocks_retry(customer_user,settings):
    settings.TELEGRAM_ADS_WRITE_ENABLED=settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED=True
    campaign,ad=setup_ad(customer_user)
    op=request_operation(campaign.pk,actor=customer_user,action="pause")
    manager=User.objects.create_user(username="ops-remote",role=User.Role.ADMIN)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_ad.return_value={"ad_id":101,"status":"active","currency":"TON"}
        api.return_value.edit_advertisement.side_effect=TimeoutError
        with pytest.raises(TelegramAdsError):
            execute_operation(op.pk,actor=manager)
        with pytest.raises(ValueError):
            execute_operation(op.pk,actor=manager)
        api.return_value.edit_advertisement.assert_called_once()
    op.refresh_from_db()
    assert op.status=="uncertain"


@pytest.mark.django_db
def test_customer_cannot_open_other_customer_ad(client,customer_user):
    other=User.objects.create_user(username="other-remote",role=User.Role.CUSTOMER)
    campaign,ad=setup_ad(other)
    client.force_login(customer_user)
    assert client.get(reverse("campaigns:remote_management",args=[campaign.pk])).status_code==404
    assert client.get(reverse("operations:remote_operations")).status_code==403


@pytest.mark.parametrize("value",["NaN","-1","0.001","Infinity"])
def test_invalid_cpm(value):
    with pytest.raises(ValueError):
        parse_request("edit_cpm",value)


@pytest.mark.django_db
def test_withdraw_pending_request_never_calls_api(customer_user):
    from apps.telegram_ads.services.manage_ad import withdraw_operation
    campaign,ad=setup_ad(customer_user)
    op=request_operation(campaign.pk,actor=customer_user,action="pause")
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        withdraw_operation(campaign.pk,op.pk,actor=customer_user)
        assert request_operation(campaign.pk,actor=customer_user,action="resume").status=="pending"
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status=="rejected"



@pytest.mark.django_db
def test_uncertain_operation_reconciles_only_when_remote_matches(customer_user):
    from apps.campaigns.models import RemoteAdOperation
    from apps.telegram_ads.services.manage_ad import reconcile_operation_readonly
    from apps.accounts.models import User
    from unittest.mock import patch

    campaign, ad = setup_ad(customer_user)
    op = RemoteAdOperation.objects.create(
        advertisement=ad, action=RemoteAdOperation.Action.EDIT_CPM,
        status=RemoteAdOperation.Status.UNCERTAIN,
        request_payload={"cpm": "1.25"},
    )
    staff = User.objects.create_user(username="ops-check-remote", password="sample",
        role=User.Role.ADMIN)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_ad.return_value = {"ad_id": int(ad.remote_ad_id), "currency": "TON", "cpm": "1.20", "status": "active"}
        with pytest.raises(ValueError):
            reconcile_operation_readonly(op.pk, actor=staff)
        op.refresh_from_db()
        assert op.status == RemoteAdOperation.Status.UNCERTAIN
        api.return_value.get_ad.return_value["cpm"] = "1.25"
        result = reconcile_operation_readonly(op.pk, actor=staff)
        assert result.status == RemoteAdOperation.Status.COMPLETED
        api.return_value.edit_ad.assert_not_called()
        api.return_value.submit_ad_for_review.assert_not_called()


@pytest.mark.django_db
def test_uncertain_operation_never_reconciles_money(customer_user):
    from apps.campaigns.models import RemoteAdOperation
    from apps.telegram_ads.services.manage_ad import operation_matches_remote
    campaign, ad = setup_ad(customer_user)
    op = RemoteAdOperation(advertisement=ad, action=RemoteAdOperation.Action.INCREASE_BUDGET,
        status=RemoteAdOperation.Status.UNCERTAIN, request_payload={"amount_ton": "2.00"})
    assert not operation_matches_remote(op, {"ad_id": int(ad.remote_ad_id), "remaining_budget": "2.00"})


@pytest.mark.django_db
def test_prepare_failure_never_writes_or_leaves_executing(customer_user, settings):
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    op = request_operation(campaign.pk, actor=customer_user, action="pause")
    manager = User.objects.create_user(username="ops-prepare-fail", role=User.Role.ADMIN)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        api.return_value.get_ad.side_effect = TimeoutError("private-provider-error")
        with pytest.raises(TelegramAdsError):
            execute_operation(op.pk, actor=manager)
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.PENDING


@pytest.mark.django_db
def test_claim_lock_conflict_never_calls_provider(customer_user, settings, monkeypatch):
    from django.db import OperationalError
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    op = request_operation(campaign.pk, actor=customer_user, action="pause")
    manager = User.objects.create_user(username="ops-lock-conflict", role=User.Role.ADMIN)
    monkeypatch.setattr(manage_ad.connection, "vendor", "mysql")
    with patch.object(Campaign.objects, "select_for_update") as lock, patch.object(manage_ad, "campaign_client") as api:
        lock.return_value.get.side_effect = OperationalError(3572, "private SQL text")
        with pytest.raises(TelegramAdsError, match="هیچ تغییر تبلیغی"):
            execute_operation(op.pk, actor=manager)
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.PENDING


@pytest.mark.django_db(transaction=True)
def test_remote_strict_preflight_runs_outside_claim_transaction(customer_user, settings):
    from django.db import connection
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    op = request_operation(campaign.pk, actor=customer_user, action="edit_cpm", value="0.60")
    manager = User.objects.create_user(username="ops-preflight-transaction", role=User.Role.ADMIN)
    original_guard = manage_ad._guard
    calls = []

    def guard(campaign, op, *, preflight=True):
        calls.append((preflight, connection.in_atomic_block))
        if preflight:
            assert not connection.in_atomic_block
            assert RemoteAdOperation.objects.get(pk=op.pk).status == RemoteAdOperation.Status.EXECUTING
            raise ValueError("preflight rejected")

    with patch.object(manage_ad, "_guard", side_effect=guard), patch.object(manage_ad, "campaign_client") as api:
        with pytest.raises(TelegramAdsError):
            execute_operation(op.pk, actor=manager)
        api.assert_not_called()
    assert calls == [(False, True), (True, False)]
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.PENDING


@pytest.mark.django_db
@pytest.mark.parametrize("local_status,remote_status", [
    ("active", "active"), ("paused", "stopped"), ("completed", "stopped"),
])
def test_existing_cpm_does_not_repeat_submission_preflight(customer_user, settings, local_status, remote_status):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    campaign.status = local_status
    campaign.save(update_fields=["status"])
    AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk,
                                    status=AdvertisingOrder.Status.COMPLETED)
    op = request_operation(campaign.pk, actor=customer_user, action="edit_cpm", value="0.60")
    manager = User.objects.create_user(username="ops-existing-cpm", role=User.Role.ADMIN)
    with patch.object(manage_ad, "assert_submission_ready", side_effect=AssertionError("unexpected preflight")) as preflight, patch.object(manage_ad, "require_recorded_approval") as approval, patch.object(manage_ad, "campaign_client") as api:
        api.return_value.get_ad.side_effect = [
            {"ad_id":101, "status":remote_status, "currency":"TON", "cpm":"0.80"},
            {"ad_id":101, "status":remote_status, "currency":"TON", "cpm":"0.60"},
        ]
        result = execute_operation(op.pk, actor=manager)
        assert result.status == RemoteAdOperation.Status.COMPLETED
        api.return_value.edit_advertisement.assert_called_once_with("101", {"cpm":0.6})
        preflight.assert_not_called()
        approval.assert_not_called()


@pytest.mark.django_db
def test_existing_cpm_rejects_unapproved_remote_ad(customer_user, settings):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk,
                                    status=AdvertisingOrder.Status.COMPLETED)
    op = request_operation(campaign.pk, actor=customer_user, action="edit_cpm", value="0.60")
    manager = User.objects.create_user(username="ops-unapproved-cpm", role=User.Role.ADMIN)
    with patch.object(manage_ad, "campaign_client") as api:
        api.return_value.get_ad.return_value = {"ad_id":101, "status":"ready_for_review", "currency":"TON"}
        with pytest.raises(TelegramAdsError):
            execute_operation(op.pk, actor=manager)
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.PENDING


@pytest.mark.django_db
def test_customer_cpm_post_executes_without_manager(customer_user, client, settings):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.services import manage_ad
    from apps.core.models import AuditLog
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk,
                                    status=AdvertisingOrder.Status.COMPLETED)
    client.force_login(customer_user)
    with patch.object(manage_ad, "assert_submission_ready") as preflight, patch.object(manage_ad, "campaign_client") as api:
        api.return_value.get_ad.side_effect = [
            {"ad_id":101, "status":"active", "currency":"TON", "cpm":"0.80"},
            {"ad_id":101, "status":"active", "currency":"TON", "cpm":"0.60"},
        ]
        response = client.post(reverse("campaigns:remote_management", args=[campaign.pk]),
                               {"action":"edit_cpm","value":"0.60"})
        assert response.status_code == 302
        api.assert_not_called()
        from apps.telegram_ads.tasks import task_execute_customer_settings
        queued = ad.operations.get()
        assert queued.status == RemoteAdOperation.Status.PENDING
        task_execute_customer_settings.run(str(queued.pk))
        api.return_value.edit_advertisement.assert_called_once_with("101", {"cpm":0.6})
        preflight.assert_not_called()
    op = ad.operations.get()
    assert op.status == RemoteAdOperation.Status.COMPLETED
    assert AuditLog.objects.filter(actor=customer_user, entity_id=op.pk, action="remote_ad.self_service_completed").exists()


@pytest.mark.django_db
def test_customer_execution_cannot_execute_other_actions_or_other_customer(customer_user, settings):
    from django.core.exceptions import PermissionDenied
    from apps.telegram_ads.services.manage_ad import execute_customer_cpm
    campaign, ad = setup_ad(customer_user)
    op = request_operation(campaign.pk, actor=customer_user, action="pause")
    other = User.objects.create_user(username="other-self-service", role=User.Role.CUSTOMER)
    with patch("apps.telegram_ads.services.manage_ad.campaign_client") as api:
        with pytest.raises(PermissionDenied):
            execute_customer_cpm(op.pk, actor=customer_user)
        op.action = RemoteAdOperation.Action.EDIT_CPM
        op.save(update_fields=["action"])
        with pytest.raises(PermissionDenied):
            execute_customer_cpm(op.pk, actor=other)
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.PENDING


@pytest.mark.django_db
@pytest.mark.parametrize("action,value,before,after,payload", [
    ("pause", "", {"status":"active","is_paused":False}, {"status":"stopped","is_paused":True}, {"is_paused":True}),
    ("resume", "", {"status":"stopped","is_paused":True,"remaining_budget":"1.0"}, {"status":"active","is_paused":False}, {"is_paused":False}),
    ("edit_daily_limit", "0.50", {"status":"active","daily_budget_limit":"1.0"}, {"status":"active","daily_budget_limit":"0.50"}, {"daily_budget_limit":0.5}),
    ("edit_title", "New title", {"status":"active","title":"Old title"}, {"status":"active","title":"New title"}, {"title":"New title"}),
])
def test_customer_self_service_settings(customer_user, client, settings, action, value, before, after, payload):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.services import manage_ad
    from apps.core.models import AuditLog
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk, status=AdvertisingOrder.Status.COMPLETED)
    client.force_login(customer_user)
    with patch.object(manage_ad, "assert_submission_ready", side_effect=AssertionError("unexpected preflight")) as preflight, patch.object(manage_ad, "require_recorded_approval", side_effect=AssertionError("unexpected approval")) as approval, patch.object(manage_ad, "campaign_client") as api:
        api.return_value.get_ad.side_effect = [
            {"ad_id":101,"currency":"TON",**before}, {"ad_id":101,"currency":"TON",**after},
        ]
        response = client.post(reverse("campaigns:remote_management", args=[campaign.pk]), {"action":action,"value":value})
        assert response.status_code == 302
        api.assert_not_called()
        from apps.telegram_ads.tasks import task_execute_customer_settings
        queued = ad.operations.get()
        assert queued.status == RemoteAdOperation.Status.PENDING
        task_execute_customer_settings.run(str(queued.pk))
        api.return_value.edit_advertisement.assert_called_once_with("101", payload)
        preflight.assert_not_called()
        approval.assert_not_called()
    op = ad.operations.get()
    assert op.status == RemoteAdOperation.Status.COMPLETED
    assert AuditLog.objects.filter(actor=customer_user, entity_id=op.pk, action="remote_ad.self_service_completed").exists()


@pytest.mark.django_db
def test_self_service_resume_requires_positive_remote_budget(customer_user, settings):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    AdvertisingOrder.objects.create(customer=campaign.customer, campaign_id=campaign.pk,status=AdvertisingOrder.Status.COMPLETED)
    op = request_operation(campaign.pk, actor=customer_user, action="resume", self_service=True)
    with patch.object(manage_ad, "campaign_client") as api:
        api.return_value.get_ad.return_value = {"ad_id":101,"status":"stopped","currency":"TON","remaining_budget":"0"}
        with pytest.raises(TelegramAdsError):
            manage_ad.execute_customer_settings(op.pk, actor=customer_user)
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.REJECTED


@pytest.mark.django_db
@pytest.mark.parametrize("action", ["review","increase_budget","decrease_budget"])
def test_self_service_cannot_execute_admin_actions(customer_user, action):
    from django.core.exceptions import PermissionDenied
    from apps.telegram_ads.services import manage_ad
    campaign, ad = setup_ad(customer_user)
    op = RemoteAdOperation.objects.create(advertisement=ad,action=action)
    with patch.object(manage_ad, "campaign_client") as api:
        with pytest.raises(PermissionDenied):
            manage_ad.execute_customer_settings(op.pk,actor=customer_user)
        api.assert_not_called()


@pytest.mark.django_db
def test_queued_operation_is_not_replayed(customer_user, settings):
    from apps.finance.models import AdvertisingOrder
    from apps.telegram_ads.tasks import task_execute_customer_settings
    from apps.telegram_ads.services import manage_ad
    settings.TELEGRAM_ADS_WRITE_ENABLED = settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, ad = setup_ad(customer_user)
    AdvertisingOrder.objects.create(customer=campaign.customer,campaign_id=campaign.pk,status=AdvertisingOrder.Status.COMPLETED)
    op = request_operation(campaign.pk, actor=customer_user, action="edit_cpm", value="0.60", self_service=True)
    with patch.object(manage_ad,"campaign_client") as api:
        api.return_value.get_ad.side_effect = [
            {"ad_id":101,"status":"active","currency":"TON","cpm":"0.80"},
            {"ad_id":101,"status":"active","currency":"TON","cpm":"0.60"},
        ]
        task_execute_customer_settings.run(str(op.pk))
        task_execute_customer_settings.run(str(op.pk))
        api.return_value.edit_advertisement.assert_called_once()
    op.refresh_from_db()
    assert op.status == RemoteAdOperation.Status.COMPLETED
