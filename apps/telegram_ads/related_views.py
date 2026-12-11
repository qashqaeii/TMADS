import uuid
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render,redirect,get_object_or_404
from django.views.decorators.http import require_http_methods
from django.core.paginator import Paginator
from django.db.models import Q
from apps.accounts.permissions import customer_required,staff_ops_required
from apps.telegram_ads.models import RelatedAccountRequest
from apps.telegram_ads.services.related_accounts import RelatedAccountForm,request_account,execute_account,reject_account,provisioning_enabled
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.services import auto_provisioning as auto
from apps.telegram_ads.models import TelegramAdsConnection
from django.views.decorators.cache import never_cache

@never_cache
@login_required
@customer_required
@require_http_methods(["GET","POST"])
def customer_related_account(request):
    row=RelatedAccountRequest.objects.filter(customer=request.user.customer_profile).first()
    automatic=auto.enabled()
    verified=auto.verified_contact(request.user.customer_profile)
    form=RelatedAccountForm(request.POST or None)
    if request.method=="POST":
        try:
            if request.POST.get("action")=="resume_verified":
                auto.resume_verified(request.user)
                messages.success(request,"درخواست برای پردازش خودکار ثبت شد.")
                return redirect("accounts:related_account")
            if form.is_valid():
                row=request_account(request.user,request.POST,
                    automatic_consent=automatic and request.POST.get("auto_consent")=="1")
                messages.success(request,"درخواست ایجاد حساب ثبت شد؛ هنوز حسابی در تلگرام ایجاد نشده است.")
                return redirect("accounts:related_account")
        except ValueError as exc:
            messages.error(request,str(exc))
    ready=bool(row and row.status=="provisioned" and TelegramAdsConnection.objects.filter(
        customer=request.user.customer_profile, related_account=row, remote_account_id=row.remote_account_id,
        connection_type="platform_managed",status="connected",currency="TON").exists())
    return render(request,"accounts/related_account.html",{"row":row,"form":form,
        "auto_enabled":automatic,"verified_contact":verified,"managed_ready":ready})

@login_required
@staff_ops_required
@require_http_methods(["GET","POST"])
def ops_related_accounts(request):
    if request.method=="POST":
        try:
            row=get_object_or_404(RelatedAccountRequest,pk=uuid.UUID(request.POST.get("id","")))
            if request.POST.get("action")=="execute":
                execute_account(row.pk,request.user)
                messages.success(request,"هویت حساب ایجادشده از سوی تلگرام تأیید شد.")
            elif request.POST.get("action")=="reject":
                reject_account(row.pk,request.user,request.POST.get("note",""))
                messages.success(request,"تصمیم ثبت شد.")
            else:
                raise ValueError("اقدام نامعتبر است.")
        except (ValueError,TelegramAdsError) as exc:
            messages.error(request,str(exc))
        return redirect("operations:related_accounts")
    status=request.GET.get("status","attention")
    if status not in RelatedAccountRequest.Status.values and status not in {"all","attention"}:
        status="attention"
    query=request.GET.get("q","").strip()[:100]
    rows=RelatedAccountRequest.objects.select_related("customer","customer__user")
    if status=="attention":
        rows=rows.filter(
            (Q(status="pending") & ~Q(auto_state__in=["queued","running"])) |
            (Q(status="uncertain") & ~Q(auto_state="recovery")) |
            (Q(status="provisioned") & (Q(telegram_connection__isnull=True) |
             Q(telegram_connection__status="error")))
        )
    elif status!="all":
        rows=rows.filter(status=status)
    if query:
        rows=rows.filter(Q(title__icontains=query)|Q(customer__display_name__icontains=query)
                         |Q(customer__user__username__icontains=query))
    page=Paginator(rows,20).get_page(request.GET.get("page"))
    for row in page.object_list:
        row.auto_reason_label=auto.REASONS.get(row.auto_reason,"")
    return render(request,"operations/related_accounts.html",{
        "page_obj":page,"enabled":provisioning_enabled(),
        "filter_status":status,"query":query,
        "status_choices":RelatedAccountRequest.Status.choices,
    })
