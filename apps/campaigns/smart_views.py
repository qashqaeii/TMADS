from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django.views.decorators.vary import vary_on_headers

from apps.accounts.permissions import customer_required
from apps.campaigns.ownership import get_customer_campaign
from apps.campaigns.smart_management import panel_context, set_mode


@login_required
@customer_required
@require_http_methods(["GET", "POST"])
@vary_on_headers("X-GramAds-Smart")
def smart_management(request, campaign_id):
    campaign = get_customer_campaign(request.user.customer_profile, campaign_id)
    if campaign.customer_hidden_at:
        raise Http404
    fragment = request.headers.get("X-GramAds-Smart") == "1"
    error = success = ""
    if request.method == "POST":
        try:
            profile = set_mode(campaign.pk, actor=request.user, mode=request.POST.get("mode", ""))
            success = "تنظیم مدیریت هوشمند ذخیره شد."
        except ValueError as exc:
            error = str(exc)
        if not fragment:
            (messages.error if error else messages.success)(request, error or success)
            return redirect(reverse("campaigns:detail", args=[campaign.pk]) + "#smart-management")
        campaign.refresh_from_db()
    elif not fragment:
        return redirect(reverse("campaigns:detail", args=[campaign.pk]) + "#smart-management")
    response = render(request, "campaigns/includes/smart_management.html", {
        "campaign": campaign, **panel_context(campaign), "smart_error": error, "smart_success": success,
    }, status=422 if error else 200)
    response["Cache-Control"] = "private, no-store"
    return response
