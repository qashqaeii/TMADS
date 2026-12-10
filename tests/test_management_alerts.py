from datetime import timedelta
import pytest
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import User
from apps.support.models import SupportTicket, SupportMessage
from apps.telegram_ads.models import APIRequestLog
from apps.operations import alert_views

@pytest.mark.django_db
def test_alerts_are_read_only_and_resolve_when_data_changes(client, customer_user, monkeypatch):
    manager = User.objects.create_user(username="alert_manager", role=User.Role.ADMIN)
    monkeypatch.setattr(alert_views, "resolve_manual_snapshot", lambda: None)
    monkeypatch.setattr(alert_views, "get_cached_snapshot", lambda **kwargs: None)
    ticket = SupportTicket.objects.create(customer=customer_user.customer_profile, subject="QA")
    msg = SupportMessage.objects.create(ticket=ticket, author=customer_user, body="question")
    SupportMessage.objects.filter(pk=msg.pk).update(created_at=timezone.now()-timedelta(hours=25))
    APIRequestLog.objects.create(operation="get_account", success=False)
    url = reverse("operations:alerts")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    client.force_login(manager)
    response = client.get(url)
    assert response.status_code == 200
    assert {"support", "rate", "api_failed"} <= {r["key"] for r in response.context["alerts"]}
    assert "no-store" in response["Cache-Control"]
    assert client.post(url).status_code == 405
    assert client.get(reverse("operations:support_inbox"), {"queue":"overdue"}).context["page_obj"].paginator.count == 1
    SupportMessage.objects.create(ticket=ticket, author=manager, body="answer", is_staff=True)
    APIRequestLog.objects.create(operation="get_account", success=True)
    assert "support" not in {r["key"] for r in client.get(url).context["alerts"]}
    assert "api_failed" not in {r["key"] for r in client.get(url).context["alerts"]}
    assert all(r["group"]=="services" for r in client.get(url, {"group":"services"}).context["alerts"])
