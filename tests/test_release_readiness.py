import pytest
from django.urls import reverse
from apps.operations.release_checks import readiness_summary


@pytest.mark.django_db
def test_readiness_never_claims_launch_when_gates_are_off(settings):
    settings.TELEGRAM_ADS_WRITE_ENABLED=False
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED=False
    settings.PAYMENT_FAKE_ENABLED=True
    summary=readiness_summary()
    assert summary["can_launch"] is False
    assert summary["blocked"]>=1
    assert any(x.key=="integration_tests" and x.state=="pending" for x in summary["items"])
    assert all("secret" not in x.explanation.lower() for x in summary["items"])


@pytest.mark.django_db
def test_readiness_is_not_public(client, customer_user):
    client.force_login(customer_user)
    response=client.get(reverse("operations:release_readiness"))
    assert response.status_code!=200


@pytest.mark.django_db
@pytest.mark.parametrize("engine, expected", [
    ("django.db.backends.mysql", "ready"),
    ("django.db.backends.postgresql", "ready"),
    ("django.db.backends.sqlite3", "blocked"),
])
def test_database_engine_readiness_keeps_backup_pending(settings, monkeypatch, engine, expected):
    # Replace the settings mapping, not the live connection's engine.
    from apps.operations import release_checks as module
    class SettingsProxy:
        DATABASES = {"default": {"ENGINE": engine}}
        def __getattr__(self, name):
            return getattr(settings, name)
    monkeypatch.setattr(module, "settings", SettingsProxy())
    items = {item.key: item.state for item in module.release_checks()}
    assert items["database"] == expected
    assert items["database_backup"] == "pending"


@pytest.mark.django_db
def test_live_submission_follows_env_gates_not_operator_record(settings):
    from apps.operations.release_checks import release_checks

    settings.TELEGRAM_ADS_WRITE_ENABLED = False
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    items = {item.key: item.state for item in release_checks()}
    assert "operator_authorization" not in items
    assert items["live_submission"] == "blocked"

    settings.TELEGRAM_ADS_WRITE_ENABLED = True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = False
    items = {item.key: item.state for item in release_checks()}
    assert items["live_submission"] == "blocked"

    settings.TELEGRAM_ADS_WRITE_ENABLED = True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    items = {item.key: item.state for item in release_checks()}
    assert items["live_submission"] == "ready"
