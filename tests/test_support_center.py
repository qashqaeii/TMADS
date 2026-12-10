import pytest
from django.urls import reverse
from apps.accounts.models import User
from apps.support.models import SupportTicket, SupportMessage
from apps.core.models import AuditLog

@pytest.mark.django_db
def test_support_inbox_reply_and_permissions(client, customer_user):
    manager = User.objects.create_user(username="support_manager", role=User.Role.ADMIN)
    ticket = SupportTicket.objects.create(customer=customer_user.customer_profile, subject="QA support")
    SupportMessage.objects.create(ticket=ticket, author=customer_user, body="question")
    url = reverse("operations:support_detail", args=[ticket.pk])
    inbox = reverse("operations:support_inbox")
    client.force_login(customer_user)
    assert client.get(url).status_code == 403
    assert client.get(inbox).status_code == 403
    client.force_login(manager)
    assert client.get(inbox).context["summary"]["waiting"] == 1
    assert client.get(url).status_code == 200
    payload = {"action":"reply","body":"answer","version":ticket.updated_at.isoformat()}
    assert client.post(url,payload).status_code == 302
    assert client.post(url,payload).status_code == 302
    assert ticket.messages.filter(is_staff=True).count() == 1
    assert client.get(inbox).context["summary"]["waiting"] == 0
    assert AuditLog.objects.filter(entity_id=ticket.pk, action="support.reply").count() == 1
    client.post(url,{"action":"resolve"})
    ticket.refresh_from_db()
    assert ticket.status == SupportTicket.Status.RESOLVED
    client.post(url,{"action":"reply","body":"closed reply","version":ticket.updated_at.isoformat()})
    assert ticket.messages.count() == 2
    client.post(url,{"action":"reopen"})
    ticket.refresh_from_db()
    assert ticket.status == SupportTicket.Status.OPEN
    client.force_login(customer_user)
    assert "answer" in client.get(reverse("support:detail",args=[ticket.pk])).content.decode()
