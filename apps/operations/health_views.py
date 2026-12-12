from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.permissions import staff_ops_required
from .system_health import read, checks


@never_cache
@login_required
@staff_ops_required
@require_GET
def system_health(request):
    state = read()
    rows = checks(state)
    from .maintenance import read as read_maintenance
    maintenance = read_maintenance()
    return render(request, "operations/system_health.html", {
        "health": state, "checks": rows, "maintenance": maintenance,
        "attention": sum(row["status"] == "warn" for row in rows),
        "unknown": sum(row["status"] == "unknown" for row in rows),
    })
