import logging
import uuid
from django.core.exceptions import PermissionDenied
from django.http import Http404

logger = logging.getLogger("gramads.diagnostics")
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST
from apps.accounts.permissions import customer_required, staff_ops_required
from apps.campaigns.ownership import get_customer_campaign
from apps.campaigns.models import RemoteAdOperation
from apps.telegram_ads.services.manage_ad import request_operation, execute_operation, SELF_SERVICE_ACTIONS, reject_operation, withdraw_operation, reconcile_operation_readonly
from apps.telegram_ads.exceptions import TelegramAdsError
from django.shortcuts import get_object_or_404
from django.views.decorators.vary import vary_on_headers


@login_required
@customer_required
@require_http_methods(["GET","POST"])
@vary_on_headers("X-GramAds-Modal")
def remote_management(request, campaign_id):
    campaign=get_customer_campaign(request.user.customer_profile,campaign_id)
    modal = request.headers.get("X-GramAds-Modal") == "remote-management"
    budget_only = modal and request.GET.get("scope") == "budget"

    def management(*, error="", success=""):
        ads=list(campaign.remote_ads.exclude(remote_ad_id="")[:2])
        operations=RemoteAdOperation.objects.filter(advertisement__campaign=campaign)
        if budget_only:
            operations=operations.filter(action__in=("increase_budget","decrease_budget"))
        from apps.finance.native_budget import is_direct, enabled
        direct=is_direct(campaign)
        currency=campaign.telegram_connection.currency if direct else "TON"
        response=render(request,
            "campaigns/includes/remote_management_content.html" if modal else "campaigns/remote_management.html",
            {"campaign":campaign,"ad":ads[0] if len(ads)==1 else None,
             "operations":operations[:30],"budget_only":budget_only,
             "modal_error":error,"modal_success":success,
             "native_direct":direct,"native_currency":currency,
             "native_step":"1" if currency=="XTR" else "0.01",
             "native_increase_enabled":enabled(campaign,"increase_budget") if direct else True,
             "native_decrease_enabled":enabled(campaign,"decrease_budget")},
            status=422 if error else 200)
        if modal:
            response["Cache-Control"]="private, no-store"
        return response

    def completed(message):
        if modal:
            return management(success=message)
        messages.success(request,message)
        return redirect("campaigns:remote_management",campaign_id=campaign.pk)

    if request.method == "GET" and request.GET.get("history") == "1":
        if campaign.customer_hidden_at is not None:
            raise Http404
        budget_only = request.GET.get("scope") == "budget"
        operations = RemoteAdOperation.objects.filter(advertisement__campaign=campaign)
        if budget_only:
            operations = operations.filter(action__in=("increase_budget", "decrease_budget"))
        response = render(request, "campaigns/includes/remote_history.html", {
            "campaign": campaign, "operations": operations[:30], "budget_only": budget_only,
        })
        response["Cache-Control"] = "private, no-store"
        return response

    if request.method=="POST":
        try:
            action=request.POST.get("action","")
            if action=="withdraw":
                withdraw_operation(campaign.pk,uuid.UUID(request.POST.get("operation_id","")),actor=request.user)
                return completed("درخواست پیش از اجرا پس گرفته شد.")
            if action in {"increase_budget","decrease_budget"}:
                from apps.finance.budget_management import preview_budget
                from apps.finance.exceptions import PricingError
                try:
                    proposal,token=preview_budget(campaign,actor=request.user,action=action,value=request.POST.get("value",""))
                except PricingError:
                    raise ValueError("نرخ معتبر برای ارائه پیش‌فاکتور در دسترس نیست.") from None
                response=render(request,
                    "campaigns/includes/budget_proposal_content.html" if modal else "campaigns/budget_proposal.html",
                    {"campaign":campaign,"proposal":proposal,"token":token,"budget_only":budget_only})
                response["Cache-Control"]="private, no-store"
                return response
            if action=="confirm_budget_proposal":
                from apps.finance.budget_management import submit_budget_proposal
                op = submit_budget_proposal(campaign.pk,actor=request.user,token=request.POST.get("token",""))
                if (op.result_payload or {}).get("dispatch") == "native_budget_v1":
                    return completed("درخواست تغییر اعتبار حساب تلگرام در صف اجرای خودکار ثبت شد؛ کیف پول ریالی تغییر نمی‌کند.")
                if (op.result_payload or {}).get("dispatch") == "financial_v1":
                    return completed("افزایش اعتبار در صف اجرای مالی خودکار ثبت شد؛ نتیجه در تاریخچه نمایش داده می‌شود.")
                return completed("درخواست بررسی بودجه ثبت شد؛ هیچ مبلغی کسر یا منتقل نشده است.")
            automatic = action in SELF_SERVICE_ACTIONS
            op = request_operation(campaign.pk,actor=request.user,action=action,value=request.POST.get("value",""), self_service=automatic)
            if automatic:
                from apps.telegram_ads.services.operation_queue import dispatch_after_commit
                dispatch_after_commit(op.pk)
                return completed("درخواست «" + op.get_action_display() + "» در صف اجرای خودکار ثبت شد. نتیجه را در تاریخچه بررسی کنید.")
            return completed("درخواست ثبت شد؛ هنوز تغییری در تلگرام انجام نشده است.")
        except (ValueError, TelegramAdsError) as exc:
            if modal:
                return management(error=str(exc))
            messages.error(request,str(exc))
        except (PermissionDenied, Http404):
            raise
        except Exception:
            logger.exception("customer remote operation failed", extra={"event":"customer_remote_failed", "operation_id":str(op.pk) if "op" in locals() else None})
            error = "نتیجه درخواست مشخص نیست؛ پیش از اقدام مجدد تاریخچه عملیات را بررسی کنید."
            if modal:
                return management(error=error)
            messages.error(request,error)
        return redirect("campaigns:remote_management",campaign_id=campaign.pk)
    return management()



@login_required
@staff_ops_required
@require_http_methods(["GET","POST"])
def remote_operations(request):
    if request.method=="POST":
        try:
            op=get_object_or_404(RemoteAdOperation,pk=uuid.UUID(request.POST.get("operation_id","")))
            if request.POST.get("decision")=="execute":
                execute_operation(op.pk,actor=request.user)
                messages.success(request,"نتیجه عملیات از تلگرام تأیید شد.")
            elif request.POST.get("decision")=="reject":
                reject_operation(op.pk,actor=request.user,reason=request.POST.get("reason",""))
                messages.success(request,"تصمیم ثبت شد.")
            elif request.POST.get("decision")=="reconcile":
                reconcile_operation_readonly(op.pk, actor=request.user)
                messages.success(request,"انجام عملیات از طریق استعلام تلگرام تأیید شد.")
            else:
                raise ValueError("تصمیم معتبر نیست.")
        except (ValueError,TelegramAdsError) as exc:
            logger.warning("remote decision rejected", extra={"event": "remote_decision_rejected", "stage": "decision", "operation_id": str(op.pk) if "op" in locals() else None}, exc_info=True)
            messages.error(request,str(exc))
        except (PermissionDenied, Http404):
            raise
        except Exception:
            logger.exception("remote decision failed", extra={"event": "remote_decision_failed", "stage": "decision", "operation_id": str(op.pk) if "op" in locals() else None})
            messages.error(request,"خطای داخلی در بررسی عملیات رخ داد. پیش از هر اقدام مجدد، وضعیت ثبت‌شده و نتیجه تلگرام را بررسی کنید.")
        return redirect("operations:remote_operations")
    from django.core.paginator import Paginator
    qs=RemoteAdOperation.objects.select_related("advertisement__campaign__customer")
    status=request.GET.get("status","attention")
    if status=="attention":
        from django.db.models import Q
        qs=qs.filter(Q(status="uncertain") | (Q(status="pending") & (Q(result_payload__dispatch__isnull=True) | ~Q(result_payload__dispatch__in=["native_budget_v1","financial_v1","self_service_v1","rejection_recovery_v1"]))))
    elif status in RemoteAdOperation.Status.values:
        qs=qs.filter(status=status)
    page=Paginator(qs,30).get_page(request.GET.get("page"))
    return render(request,"operations/remote_operations.html",{"page_obj":page,"statuses":RemoteAdOperation.Status.choices,"filter_status":status})
