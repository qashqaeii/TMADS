"""Independent advertiser and management workspaces, with unchanged role boundaries."""
import pytest
from django.urls import reverse
from apps.accounts.models import User, CustomerProfile

@pytest.mark.django_db
@pytest.mark.parametrize("manager_superuser", [False, True])
def test_manager_login_and_workspace_switch(client, manager_superuser, monkeypatch):
    make = User.objects.create_superuser if manager_superuser else User.objects.create_user
    manager = make(username="ops_manager", password="safe-test-password-123",
                   email="ops@example.invalid", role=User.Role.ADMIN)
    assert not CustomerProfile.objects.filter(user=manager).exists()
    response = client.post(reverse("accounts:login"), {
        "username": manager.username, "password": "safe-test-password-123",
    })
    assert response.url == reverse("dashboard:home")
    page = client.get(response.url)
    assert page.status_code == 200
    html = page.content.decode()
    assert 'data-workspace-switch="management"' in html
    assert "ga-system-navigation" not in html
    assert CustomerProfile.objects.filter(user=manager).count() == 1
    assert client.get(reverse("accounts:profile")).status_code == 200
    assert client.get(reverse("campaigns:list")).status_code == 200
    admin = client.get(reverse("operations:overview"))
    assert admin.status_code == 200
    html = admin.content.decode()
    assert "ga-system-navigation" in html
    assert 'data-workspace-switch="customer"' in html
    assert "ga-customer-nav-section" not in html
    assert "sidebar-foot__balance" not in html
    assert reverse("campaigns:wizard_new") not in html
    assert client.get(reverse("dashboard:home")).status_code == 200
    assert CustomerProfile.objects.filter(user=manager).count() == 1

@pytest.mark.django_db
def test_customer_cannot_enter_management(client, customer_user):
    client.force_login(customer_user)
    html = client.get(reverse("dashboard:home")).content.decode()
    assert 'data-workspace-switch="management"' not in html
    assert "ga-system-navigation" not in html
    assert client.get(reverse("operations:overview")).status_code == 403

@pytest.mark.django_db
def test_manager_suspended_profile_is_not_bypassed(client):
    manager = User.objects.create_user(username="ops_suspended", role=User.Role.ADMIN)
    CustomerProfile.objects.create(user=manager, is_suspended=True)
    client.force_login(manager)
    assert client.get(reverse("dashboard:home")).status_code == 403
    assert client.get(reverse("operations:overview")).status_code == 200

@pytest.mark.django_db
def test_authenticated_manager_public_navigation(client):
    manager = User.objects.create_user(username="ops_redirect", role=User.Role.ADMIN)
    client.force_login(manager)
    assert client.get(reverse("accounts:login")).url == reverse("dashboard:home")
    for path in ("/", "/features/"):
        html = client.get(path).content.decode()
        assert reverse("dashboard:home") in html
        assert reverse("operations:overview") not in html
