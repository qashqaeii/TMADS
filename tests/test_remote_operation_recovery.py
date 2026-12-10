from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.campaigns.models import RemoteAdOperation
from apps.telegram_ads.models import TelegramAdsPlatformCredential
from apps.telegram_ads.services import operation_recovery as recovery
from tests.test_remote_ad_management import setup_ad


def make_operation(customer_user, stage, *, status="executing", action="edit_cpm"):
    campaign, ad = setup_ad(customer_user)
    TelegramAdsPlatformCredential.objects.create(remote_account_id="42")
    op = RemoteAdOperation.objects.create(
        advertisement=ad, action=action, status=status,
        request_payload={"cpm": "0.60"},
        result_payload={"dispatch": "self_service_v1", "recovery": {
            "stage": stage, "attempts": 0,
            "binding": recovery.account_binding(campaign, ad.remote_ad_id),
        }},
    )
    RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now() - timedelta(hours=1))
    return op


@pytest.mark.django_db
@pytest.mark.parametrize("stage,expected", [("preparing", "rejected"), ("write_possible", "uncertain"), ("legacy", "executing")])
def test_stale_fencing(customer_user, stage, expected):
    op = make_operation(customer_user, stage)
    with patch.object(recovery, "campaign_client") as api:
        recovery.fence_stale(op.pk, cutoff=timezone.now() - recovery.STALE_AFTER)
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status == expected


@pytest.mark.django_db
@pytest.mark.parametrize("account,cpm,expected", [("42", "0.60", "completed"), ("42", "0.80", "uncertain"), ("43", "0.60", "uncertain")])
def test_recovery_is_read_only(customer_user, account, cpm, expected):
    op = make_operation(customer_user, "write_possible", status="uncertain")
    with patch.object(recovery, "campaign_client") as api:
        api.return_value.get_account.return_value = {"account_id": account}
        api.return_value.get_ad.return_value = {"ad_id": 101, "currency": "TON", "cpm": cpm, "status": "active"}
        recovery.reconcile_queued(op.pk, cutoff=timezone.now() - recovery.READ_INTERVAL)
        recovery.reconcile_queued(op.pk, cutoff=timezone.now() - recovery.READ_INTERVAL)
        api.return_value.get_account.assert_called_once()
        api.return_value.edit_advertisement.assert_not_called()
        api.return_value.increase_ad_budget.assert_not_called()
        api.return_value.decrease_ad_budget.assert_not_called()
        if account != "42":
            api.return_value.get_ad.assert_not_called()
    op.refresh_from_db()
    assert op.status == expected


@pytest.mark.django_db
def test_financial_operations_never_recovered(customer_user):
    op = make_operation(customer_user, "write_possible", action="increase_budget")
    with patch.object(recovery, "campaign_client") as api:
        assert not recovery.fence_stale(op.pk, cutoff=timezone.now())
        assert not recovery.reconcile_queued(op.pk, cutoff=timezone.now())
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status == "executing"


@pytest.mark.django_db
def test_unconfirmed_pause_not_inferred_from_status(customer_user):
    op = make_operation(customer_user, "write_possible", status="uncertain", action="pause")
    assert not recovery._matches(op, {"status": "on_hold"})
    assert recovery._matches(op, {"status": "stopped", "is_paused": True})


@pytest.mark.django_db
def test_legacy_requires_explicit_operator_confirmation(customer_user):
    from django.core.management import call_command, CommandError
    op = make_operation(customer_user, "legacy")
    with pytest.raises(CommandError):
        call_command("recover_legacy_remote_settings", operation=str(op.pk))
    with patch.object(recovery, "campaign_client") as api:
        call_command("recover_legacy_remote_settings", operation=str(op.pk), confirm_workers_stopped=True)
        api.assert_not_called()
    op.refresh_from_db()
    assert op.status == "uncertain"


@pytest.mark.django_db
def test_recovery_attempt_limit(customer_user):
    op = make_operation(customer_user, "write_possible", status="uncertain")
    with patch.object(recovery, "campaign_client") as api:
        api.return_value.get_account.side_effect = TimeoutError
        for _ in range(recovery.MAX_ATTEMPTS + 1):
            RemoteAdOperation.objects.filter(pk=op.pk).update(updated_at=timezone.now() - timedelta(hours=1))
            recovery.reconcile_queued(op.pk, cutoff=timezone.now() - recovery.READ_INTERVAL)
        assert api.return_value.get_account.call_count == recovery.MAX_ATTEMPTS
        api.return_value.edit_advertisement.assert_not_called()
    op.refresh_from_db()
    assert op.status == "uncertain"
