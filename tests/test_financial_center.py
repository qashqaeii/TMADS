from datetime import timedelta
import pytest
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import User
from apps.finance.models import Payment, WalletLedgerEntry, Wallet

@pytest.mark.django_db
def test_financial_center_flags_and_read_only(client, customer_user, monkeypatch):
    from apps.operations import financial_views
    monkeypatch.setattr(financial_views, "_telegram_ads_treasury", lambda: {"ok": False})
    manager = User.objects.create_user(username="financial_manager", role=User.Role.ADMIN)
    wallet, _ = Wallet.objects.get_or_create(customer=customer_user.customer_profile)
    wallet.available_irr = 100000
    wallet.save(update_fields=["available_irr"])
    entry = WalletLedgerEntry.objects.create(wallet=wallet, entry_type="deposit", amount_irr=90000,
        balance_after_available=90000, balance_after_reserved=0, idempotency_key="payment-finance-test")
    WalletLedgerEntry.objects.filter(pk=entry.pk).update(created_at=timezone.now()-timedelta(days=2))
    payment = Payment.objects.create(customer=wallet.customer, amount_irr=100000, status="verified",
        gateway="fake", idempotency_key="finance-test")
    Payment.objects.filter(pk=payment.pk).update(created_at=timezone.now()-timedelta(days=2))
    url = reverse("operations:financial_center")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(manager)
    response = client.get(url, {"tab":"payment_flags"})
    assert response.status_code == 200
    assert response.context["wallet_flags"] == 1
    assert response.context["payment_flags"] == 1
    assert response.context["deposit_amount"] == 90000
    assert response.context["verified_amount"] == 0
    assert response.context["sandbox_amount"] == 100000
    assert response.context["page_obj"].paginator.count == 1
    assert "no-store" in response["Cache-Control"]
    assert client.post(url).status_code == 405
    wallet.refresh_from_db()
    assert wallet.available_irr == 100000
    for tab in ("ledger", "wallet_flags", "payments"):
        assert client.get(url, {"tab":tab}).status_code == 200
