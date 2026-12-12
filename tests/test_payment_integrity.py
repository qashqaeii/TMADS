from unittest.mock import patch
from uuid import uuid4

import pytest
from django.urls import reverse
from apps.finance.models import Payment, Invoice
from apps.finance.services import complete_topup_payment, credit_wallet_deposit, ensure_wallet, reserve_for_order, release_reservation_for_order


@pytest.mark.django_db
def test_wallet_release_cannot_use_another_orders_reservation(customer_profile):
    wallet = ensure_wallet(customer_profile)
    credit_wallet_deposit(wallet, 100_000, "seed")
    reserve_for_order(wallet, 80_000, uuid4(), "reserve")
    with pytest.raises(ValueError):
        release_reservation_for_order(wallet, 10_000, uuid4(), "wrong-order")


@pytest.mark.django_db
def test_payment_completion_rolls_back_on_invoice_failure(customer_profile):
    payment = Payment.objects.create(customer=customer_profile, amount_irr=50_000, gateway="fake", idempotency_key="atomic")
    with patch("apps.finance.services.issue_invoice_for_payment", side_effect=RuntimeError("failure")):
        with pytest.raises(RuntimeError):
            complete_topup_payment(payment)
    payment.refresh_from_db()
    assert payment.status != Payment.Status.VERIFIED
    assert ensure_wallet(customer_profile).available_irr == 0
    assert complete_topup_payment(payment)
    assert complete_topup_payment(payment)
    assert ensure_wallet(customer_profile).available_irr == 50_000
    assert Invoice.objects.filter(payment=payment).count() == 1


@pytest.mark.django_db
def test_callback_rejects_wrong_authority_without_provider_call(client, customer_user):
    payment = Payment.objects.create(customer=customer_user.customer_profile, amount_irr=50_000,
        gateway="zarinpal", provider_reference="stored", idempotency_key="authority", status=Payment.Status.REDIRECTED)
    client.force_login(customer_user)
    with patch("apps.finance.views.get_payment_gateway") as gateway:
        client.get(reverse("finance:topup_callback", args=[payment.id]), {"Authority": "different", "Status": "OK"})
        gateway.assert_not_called()
    payment.refresh_from_db()
    assert payment.provider_reference == "stored"
    assert payment.status != Payment.Status.VERIFIED


@pytest.mark.django_db
def test_zarinpal_callback_verifies_without_browser_session(client, customer_user):
    payment = Payment.objects.create(
        customer=customer_user.customer_profile,
        amount_irr=50_000,
        provider_amount_irr=50_000,
        gateway="zarinpal",
        provider_reference="auth-sessionless",
        idempotency_key="sessionless",
        status=Payment.Status.REDIRECTED,
    )

    class Result:
        success = True
        provider_reference = "auth-sessionless"
        raw = {"response": {"data": {"code": 100}}}

    with patch("apps.finance.views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value = Result()
        response = client.get(
            reverse("finance:topup_callback", args=[payment.id]),
            {"Authority": "auth-sessionless", "Status": "OK"},
        )
    assert response.status_code in {302, 303}
    payment.refresh_from_db()
    assert payment.status == Payment.Status.VERIFIED



@pytest.mark.django_db
@pytest.mark.parametrize("field,value", [
    ("amount_irr", 90000), ("provider_amount_irr", 90000),
    ("provider_reference", "changed-authority"), ("idempotency_key", "changed-key"),
])
def test_zarinpal_receipt_cannot_credit_changed_binding(customer_profile, field, value):
    from apps.finance.views import verify_zarinpal_topup
    from apps.finance.gateways.base import GatewayResult
    from apps.finance.models import PaymentVerification
    payment = Payment.objects.create(customer=customer_profile, gateway="zarinpal",
        amount_irr=50000, provider_amount_irr=50000, provider_reference="original",
        idempotency_key="original-key", status=Payment.Status.REDIRECTED)

    def verify(**kwargs):
        Payment.objects.filter(pk=payment.pk).update(**{field: value})
        return GatewayResult(True, "original", {"response":{"data":{"code":100}}})

    with patch("apps.finance.views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.side_effect = verify
        verify_zarinpal_topup(payment.pk, expected_authority="original")
    payment.refresh_from_db()
    assert payment.status == Payment.Status.REDIRECTED
    assert ensure_wallet(customer_profile).available_irr == 0
    assert not Invoice.objects.filter(payment=payment).exists()
    assert not PaymentVerification.objects.filter(payment=payment, success=True).exists()


@pytest.mark.django_db
def test_zarinpal_mismatched_reference_not_successful_receipt(customer_profile):
    from apps.finance.views import verify_zarinpal_topup
    from apps.finance.gateways.base import GatewayResult
    from apps.finance.models import PaymentVerification
    payment = Payment.objects.create(customer=customer_profile, gateway="zarinpal",
        amount_irr=50000, provider_amount_irr=50000, provider_reference="original",
        idempotency_key="wrong-receipt", status=Payment.Status.REDIRECTED)
    with patch("apps.finance.views.get_payment_gateway") as gateway:
        gateway.return_value.verify_payment.return_value = GatewayResult(True, "other")
        verify_zarinpal_topup(payment.pk, expected_authority="original")
    assert PaymentVerification.objects.get(payment=payment).success is False
    assert ensure_wallet(customer_profile).available_irr == 0


@pytest.mark.parametrize("raw,expected", [
    ("۵۰٬۰۰۰", 50000), ("50,000", 50000), ("٥٠٠٠٠", 50000),
    (" 50 000 ", 50000), ("۱٬۲۳۴٬۵۶۷", 1234567),
    ("-50000", 0), ("+50000", 0), ("12.5", 0), ("1e6", 0),
    ("50,00", 0), ("1,234٬567", 0), ("۵۰ هزار", 0), ("９９", 0),
    ("9"*40, 0), ("", 0),
])
def test_amount_parser_never_reinterprets_invalid_amount(raw, expected):
    from apps.finance.views import _parse_toman_amount
    assert _parse_toman_amount(raw) == expected


@pytest.mark.django_db
def test_fake_callback_cannot_verify_another_customers_payment(client, customer_user, settings):
    from apps.accounts.models import User
    from apps.finance.models import WalletLedgerEntry
    settings.APP_ENV = "LOCAL"
    settings.PAYMENT_FAKE_ENABLED = True
    owner = User.objects.create_user(username="stress-owner", role=User.Role.CUSTOMER)
    payment = Payment.objects.create(customer=owner.customer_profile, amount_irr=50000,
        gateway="fake", provider_reference="fake-stress", status=Payment.Status.REDIRECTED,
        idempotency_key="stress-fake-owner")
    url = reverse("finance:topup_callback", args=[payment.pk])
    client.force_login(customer_user)
    assert client.get(url).status_code == 404
    payment.refresh_from_db()
    assert payment.status == Payment.Status.REDIRECTED
    assert ensure_wallet(owner.customer_profile).available_irr == 0
    client.force_login(owner)
    assert client.get(url).status_code in (302, 303)
    assert client.get(url).status_code in (302, 303)
    assert ensure_wallet(owner.customer_profile).available_irr == 50000
    assert WalletLedgerEntry.objects.filter(idempotency_key="payment-stress-fake-owner").count() == 1
    assert Invoice.objects.filter(payment=payment).count() == 1
