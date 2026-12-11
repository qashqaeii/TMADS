"""Offline payment recovery and lease fencing; no real bank transactions."""
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4
import pytest
from django.urls import reverse
from django.utils import timezone
from django.core.management import call_command
from io import StringIO

from apps.finance import payment_recovery as recovery
from apps.finance.gateways.base import GatewayResult
from apps.finance.models import Payment, PaymentVerification, Invoice, WalletLedgerEntry
from apps.finance.services import ensure_wallet
from apps.finance.zibal_views import verify_zibal

pytestmark = pytest.mark.django_db
AMOUNT=120000
TRACK="45123"


@pytest.fixture
def pending(customer_profile,settings):
    settings.GRAMADS_PAYMENT_RECOVERY_ENABLED=True
    settings.ZIBAL_MERCHANT_ID="test-merchant"
    payment=Payment.objects.create(customer=customer_profile,gateway="zibal",
        status=Payment.Status.REDIRECTED,provider_reference=TRACK,
        amount_irr=AMOUNT,provider_amount_irr=AMOUNT,idempotency_key=str(uuid4()))
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now()-timedelta(minutes=15))
    payment.refresh_from_db()
    return payment


def success():
    return GatewayResult(True,TRACK,{"code":201,"paid_amount_irr":AMOUNT,"bank_reference":"12345"})


def make_due(payment):
    Payment.objects.filter(pk=payment.pk).update(recovery_next_at=timezone.now()-timedelta(minutes=1))
    payment.verifications.update(created_at=timezone.now()-timedelta(minutes=1))


def test_worker_recovers_without_callback_or_new_charge(pending):
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value=success()
        assert recovery.process_next()=="verified"
        assert recovery.process_next()=="idle"
        verify_zibal(pending.pk,expected_track=TRACK)
        gateway.return_value.verify_payment.assert_called_once()
        gateway.return_value.create_payment.assert_not_called()
    pending.refresh_from_db()
    assert pending.status==Payment.Status.VERIFIED
    assert pending.verification_token is None
    assert ensure_wallet(pending.customer).available_irr==AMOUNT
    assert Invoice.objects.filter(payment=pending).count()==1
    assert WalletLedgerEntry.objects.filter(idempotency_key=f"payment-{pending.idempotency_key}").count()==1
    assert pending.verifications.get(success=True).raw_payload["source"]=="automatic"
    assert recovery.summary()["recovered"]==1


def test_gate_and_age_limit(pending,settings):
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        settings.GRAMADS_PAYMENT_RECOVERY_ENABLED=False
        assert recovery.process_next()=="disabled"
        settings.GRAMADS_PAYMENT_RECOVERY_ENABLED=True
        Payment.objects.filter(pk=pending.pk).update(created_at=timezone.now()-timedelta(days=8))
        assert recovery.process_next()=="idle"
        gateway.assert_not_called()


def test_live_claim_blocks_interactive_and_worker(pending):
    claim=recovery._claim(pending.pk,TRACK,False)
    assert claim
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        assert verify_zibal(pending.pk,expected_track=TRACK)=="skipped"
        assert recovery.process_next()=="idle"
        gateway.assert_not_called()
    assert recovery._finalize(pending.pk,claim,TRACK,success(),False)=="verified"


def test_expired_lease_fences_late_response(pending):
    first=recovery._claim(pending.pk,TRACK,False)
    Payment.objects.filter(pk=pending.pk).update(verification_claimed_at=timezone.now()-timedelta(minutes=6))
    second=recovery._claim(pending.pk,TRACK,True)
    assert second and second[0]!=first[0]
    assert recovery._finalize(pending.pk,first,TRACK,success(),False)=="stale_claim"
    assert ensure_wallet(pending.customer).available_irr==0
    assert recovery._finalize(pending.pk,second,TRACK,success(),True)=="verified"
    assert ensure_wallet(pending.customer).available_irr==AMOUNT


def test_unconfirmed_backoff_and_exhaustion(pending):
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value=GatewayResult(False,TRACK,{"code":202})
        for i in range(recovery.MAX_ATTEMPTS):
            assert recovery.process_next()=="unconfirmed"
            pending.refresh_from_db()
            assert pending.recovery_attempts==i+1
            assert pending.recovery_next_at>timezone.now()
            assert recovery.process_next()=="idle"
            make_due(pending)
        assert recovery.process_next()=="idle"
        assert gateway.return_value.verify_payment.call_count==recovery.MAX_ATTEMPTS
    pending.refresh_from_db()
    assert pending.status==Payment.Status.REDIRECTED
    assert pending.recovery_reason=="unconfirmed_exhausted"
    assert recovery.needs_review().count()==0
    assert ensure_wallet(pending.customer).available_irr==0


@pytest.mark.parametrize("result",[
    GatewayResult(True,TRACK,{"code":100,"paid_amount_irr":AMOUNT+1,"bank_reference":"abc"}),
    GatewayResult(True,"999",{"code":100,"paid_amount_irr":AMOUNT,"bank_reference":"abc"}),
    GatewayResult(False,TRACK,{"code":100,"error":"amount_or_receipt_mismatch"}),
    GatewayResult(True,TRACK,{"code":100,"paid_amount_irr":AMOUNT,"bank_reference":"<bad>"}),
])
def test_receipt_mismatch_routes_to_manager(pending,result):
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value=result
        assert recovery.process_next()=="receipt_mismatch"
        make_due(pending)
        assert recovery.process_next()=="idle"
        gateway.return_value.verify_payment.assert_called_once()
    assert recovery.needs_review().filter(pk=pending.pk).exists()
    assert ensure_wallet(pending.customer).available_irr==0
    assert not Invoice.objects.filter(payment=pending).exists()


def test_local_amount_mismatch_does_not_call_gateway(pending):
    Payment.objects.filter(pk=pending.pk).update(provider_amount_irr=AMOUNT+1)
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        assert recovery.process_next()=="skipped"
        gateway.assert_not_called()
    assert recovery.needs_review().filter(pk=pending.pk).exists()


def test_partial_local_invoice_requires_review(pending):
    Invoice.objects.create(payment=pending,customer=pending.customer,amount_irr=AMOUNT,invoice_number="existing-invoice")
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value=success()
        assert recovery.process_next()=="local_mismatch"
    assert ensure_wallet(pending.customer).available_irr==0
    assert recovery.needs_review().filter(pk=pending.pk).exists()


def test_local_failure_rolls_back_and_recovers(pending):
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value=success()
        with patch("apps.finance.services.issue_invoice_for_payment",side_effect=RuntimeError("test")):
            assert recovery.process_next()=="deferred"
        pending.refresh_from_db()
        assert pending.verification_token is None
        assert pending.recovery_reason=="finalization_error"
        assert not pending.verifications.exists()
        assert ensure_wallet(pending.customer).available_irr==0
        make_due(pending)
        assert recovery.process_next()=="verified"
    assert ensure_wallet(pending.customer).available_irr==AMOUNT


def test_final_interrupted_attempt_is_visible(pending):
    Payment.objects.filter(pk=pending.pk).update(recovery_attempts=recovery.MAX_ATTEMPTS-1)
    claim=recovery._claim(pending.pk,TRACK,True)
    assert claim
    Payment.objects.filter(pk=pending.pk).update(verification_claimed_at=timezone.now()-timedelta(minutes=6))
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        assert recovery.process_next()=="idle"
        gateway.assert_not_called()
    assert recovery.needs_review().filter(pk=pending.pk).exists()
    assert recovery._finalize(pending.pk,claim,TRACK,success(),True)=="stale_claim"


def test_status_read_only_and_customer_notice(client,pending,customer_user):
    client.force_login(customer_user)
    with patch("apps.finance.zibal_views.get_payment_gateway") as gateway:
        output=StringIO()
        call_command("payment_recovery_status",stdout=output)
        assert '"due": 1' in output.getvalue()
        response=client.get(reverse("finance:payment_result",args=[pending.pk]))
        assert response.status_code==200
        assert response.context["automatic_pending"]
        gateway.assert_not_called()
