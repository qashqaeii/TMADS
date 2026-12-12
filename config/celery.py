import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")

app = Celery("tmads")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

# Register execution markers in each worker process; no database access at import.
from apps.operations import maintenance_telemetry  # noqa: E402,F401
