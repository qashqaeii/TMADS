"""Security overview of effective access; no privilege mutation or secret disclosure."""
from datetime import timedelta
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from apps.accounts.models import User
from apps.accounts.permissions import staff_ops_required
from apps.core.models import AuditLog


@never_cache
@login_required
@staff_ops_required
@require_GET
def security_center(request):
    manager_scope = Q(role__in=[User.Role.ADMIN, User.Role.SUPERADMIN]) | Q(is_superuser=True)
    privileged = User.objects.filter(manager_scope | Q(is_staff=True) | Q(role__in=[
        User.Role.SUPPORT, User.Role.FINANCE, User.Role.CAMPAIGN_MANAGER]))
    summary = privileged.aggregate(
        managers=Count("pk", filter=manager_scope & Q(is_active=True)),
        superusers=Count("pk", filter=Q(is_superuser=True, is_active=True)),
        inactive=Count("pk", filter=Q(is_active=False)),
        django_staff=Count("pk", filter=Q(is_staff=True, is_active=True)),
    )
    query = request.GET.get("q", "").strip()[:100]
    scope = request.GET.get("scope", "")
    if scope not in {"manager", "superuser", "inactive", "staff"}:
        scope = ""
    filters = {"manager": manager_scope & Q(is_active=True), "superuser": Q(is_superuser=True, is_active=True),
               "inactive": Q(is_active=False), "staff": Q(is_staff=True, is_active=True), "": Q()}
    accounts = privileged.filter(filters[scope])
    if query:
        accounts = accounts.filter(username__icontains=query)
    accounts = accounts.only("id", "username", "role", "is_active", "is_superuser", "is_staff", "last_login").order_by("username", "pk")
    roles = [{"label": label, "access": value in {User.Role.ADMIN, User.Role.SUPERADMIN}}
             for value, label in User.Role.choices]
    checks = [
        ("حالت اشکال‌زدایی خاموش", not settings.DEBUG),
        ("کوکی نشست امن", settings.SESSION_COOKIE_SECURE),
        ("کوکی نشست HttpOnly", settings.SESSION_COOKIE_HTTPONLY),
        ("کوکی CSRF امن", settings.CSRF_COOKIE_SECURE),
        ("هدایت HTTPS در Django", settings.SECURE_SSL_REDIRECT),
        ("HSTS حداقل یک سال", settings.SECURE_HSTS_SECONDS >= 31536000),
        ("محدودیت میزبان‌های مجاز", bool(settings.ALLOWED_HOSTS) and not any("*" in host for host in settings.ALLOWED_HOSTS)),
    ]
    events = AuditLog.objects.filter(actor__isnull=False).filter(
        Q(actor__role__in=[User.Role.ADMIN, User.Role.SUPERADMIN]) | Q(actor__is_superuser=True)
    ).select_related("actor").defer("previous_state", "new_state").order_by("-created_at", "-pk")
    return render(request, "operations/security_center.html", {
        "summary": summary, "page_obj": Paginator(accounts, 25).get_page(request.GET.get("page")),
        "query": query, "scope": scope, "roles": roles, "checks": checks,
        "events": events[:10], "review_count": sum(not valid for _, valid in checks), "recent_count": events.filter(created_at__gte=timezone.now()-timedelta(days=7)).count(),
    })
