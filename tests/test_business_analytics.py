import pytest
from datetime import timedelta
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import User
from apps.finance.models import WalletLedgerEntry

@pytest.mark.django_db
def test_business_analytics_complete_days_and_finance_separation(client, customer_user):
    manager = User.objects.create_user(username="analytics_manager", role=User.Role.ADMIN)
    past = timezone.now() - timedelta(days=2)
    User.objects.filter(pk=customer_user.pk).update(date_joined=past)
    wallet = customer_user.customer_profile.wallet
    for kind, amount in [(WalletLedgerEntry.EntryType.DEPOSIT, 100000), (WalletLedgerEntry.EntryType.SERVICE_FEE, 5000)]:
        row = WalletLedgerEntry.objects.create(wallet=wallet, entry_type=kind, amount_irr=amount,
            balance_after_available=0, balance_after_reserved=0, idempotency_key="analytics-"+kind)
        WalletLedgerEntry.objects.filter(pk=row.pk).update(created_at=past)
    url = reverse("operations:business_analytics")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(manager)
    response = client.get(url, {"days":"7"})
    assert response.status_code == 200
    assert [m["current"] for m in response.context["metrics"]] == [1,0,5000,100000]
    assert response.context["conversion"] == 0
    assert all(len(chart["points"]) == 7 for chart in response.context["charts"])
    assert "no-store" in response["Cache-Control"]
    assert client.post(url).status_code == 405
    assert client.get(url, {"days":"99999"}).context["days"] == 30
