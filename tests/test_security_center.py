import pytest
from django.urls import reverse
from apps.accounts.models import User
from apps.core.models import AuditLog

@pytest.mark.django_db
def test_security_center_effective_roles_and_private_read_only(client, customer_user):
    manager = User.objects.create_user(username="security_manager", role=User.Role.ADMIN)
    finance = User.objects.create_user(username="security_finance", role=User.Role.FINANCE)
    User.objects.create_user(username="security_inactive", role=User.Role.ADMIN, is_active=False)
    AuditLog.objects.create(actor=manager, action="qa.security", new_state={"secret":"qa-never-render-secret"})
    url = reverse("operations:security_center")
    for user in (customer_user, finance):
        client.force_login(user)
        assert client.get(url).status_code == 403
    client.force_login(manager)
    response = client.get(url)
    assert response.status_code == 200
    assert response.context["summary"]["managers"] == 1
    assert response.context["summary"]["inactive"] == 1
    assert "qa-never-render-secret" not in response.content.decode()
    assert "no-store" in response["Cache-Control"]
    assert client.get(url, {"scope":"manager"}).context["page_obj"].paginator.count == 1
    assert client.post(url, {"role":"superadmin"}).status_code == 405
    manager.refresh_from_db()
    assert manager.role == User.Role.ADMIN


@pytest.mark.django_db
def test_security_checks_and_search_preserved(client, settings):
    manager = User.objects.create_user(username="security_check_manager", role=User.Role.ADMIN)
    settings.ALLOWED_HOSTS = ["testserver", "*"]
    client.force_login(manager)
    response = client.get(reverse("operations:security_center"), {"scope":"manager", "q":"security_check"})
    assert response.status_code == 200
    assert dict(response.context["checks"])["محدودیت میزبان‌های مجاز"] is False
    assert response.context["review_count"] >= 1
    assert "scope=manager&amp;q=security_check" in response.content.decode()


@pytest.mark.django_db
def test_management_access_guard_rejects_inactive_manager():
    from django.core.exceptions import PermissionDenied
    from django.test import RequestFactory
    from django.http import HttpResponse
    from apps.accounts.permissions import staff_ops_required

    user = User.objects.create_user(username="inactive_ops_guard", role=User.Role.ADMIN, is_active=False)
    request = RequestFactory().get("/ops/security/")
    request.user = user
    with pytest.raises(PermissionDenied):
        staff_ops_required(lambda req: HttpResponse("ok"))(request)
