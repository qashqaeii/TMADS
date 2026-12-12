"""Audited self-service ad settings and operator-mediated financial operations."""
import logging
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone
from django.db import connection, transaction, OperationalError
from django.core.exceptions import PermissionDenied

from apps.campaigns.models import Campaign, RemoteAdOperation, TelegramAdvertisement
from apps.core.models import AuditLog
from apps.finance.models import AdvertisingOrder
from apps.notifications.services import notify_customer
from apps.operations.review import require_recorded_approval
from apps.policies.services.preflight import assert_submission_ready
from apps.telegram_ads.exceptions import TelegramAdsError
from apps.telegram_ads.services.account_connections import campaign_client
from apps.telegram_ads.services.sync import has_financial_lock, _apply_remote_ad_payload, _sync_campaign_from_remote

logger = logging.getLogger("gramads.diagnostics")

Action = RemoteAdOperation.Action
Status = RemoteAdOperation.Status
OPEN = [Status.PENDING, Status.EXECUTING, Status.UNCERTAIN]
SELF_SERVICE_ACTIONS = frozenset({Action.EDIT_CPM, Action.PAUSE, Action.RESUME, Action.EDIT_DAILY_LIMIT, Action.EDIT_TITLE})
EXISTING_CAMPAIGN_STATES = {Campaign.Status.ACTIVE, Campaign.Status.PAUSED, Campaign.Status.COMPLETED}
EXISTING_REMOTE_STATES = {"active", "stopped", "on_hold"}


def parse_request(action, value="", *, currency="TON"):
    if action not in Action.values:
        raise ValueError("عملیات معتبر نیست.")
    if action in (Action.INCREASE_BUDGET, Action.DECREASE_BUDGET):
        raise ValueError("درخواست بودجه باید از مسیر پیش‌فاکتور و بررسی اعتبار ثبت شود.")
    precision = {"TON": 2, "EUR": 2, "XTR": 0}.get(str(currency or "TON").upper())
    if precision is None:
        raise ValueError("ارز حساب برای ویرایش مبلغ پشتیبانی نمی‌شود.")
    quantum = Decimal(1).scaleb(-precision)
    if action in (Action.EDIT_CPM, Action.EDIT_DAILY_LIMIT):
        try:
            amount = Decimal(value)
            if (not amount.is_finite() or not 0 <= amount <= Decimal("99999999.99")
                    or amount != amount.quantize(quantum)
                    or action == Action.EDIT_CPM and amount <= 0):
                raise ValueError
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError(f"مبلغ باید معتبر و با دقت مجاز ارز {currency} باشد.") from None
        return {"cpm" if action == Action.EDIT_CPM else "daily_budget_limit": str(amount)}
    if action == Action.EDIT_TITLE:
        title = str(value).strip()
        if not title or len(title.encode("utf-8")) > 128:
            raise ValueError("عنوان داخلی باید بین ۱ تا ۱۲۸ بایت باشد.")
        return {"title": title}
    return {}


def _audit(op, actor, action):
    AuditLog.objects.create(actor=actor, action="remote_ad." + action, entity_type="remote_ad_operation",
        entity_id=op.pk, new_state={"campaign_id": str(op.advertisement.campaign_id), "action":op.action,"status":op.status})


@transaction.atomic
def request_operation(campaign_id, *, actor, action, value="", self_service=False):
    customer = getattr(actor, "customer_profile", None)
    if not customer or customer.is_suspended:
        raise PermissionDenied
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id, customer=customer)
    if has_financial_lock(campaign) or campaign.status in {Campaign.Status.CANCELLED, Campaign.Status.FAILED, Campaign.Status.DRAFT}:
        raise ValueError("ابتدا وضعیت ارسال و مالی کمپین باید مشخص شود.")
    ads = list(campaign.remote_ads.exclude(remote_ad_id="")[:2])
    if len(ads) != 1 or not ads[0].remote_ad_id.isdigit():
        raise ValueError("تبلیغ متصل یکتا یافت نشد.")
    ad = ads[0]
    if ad.operations.filter(status__in=OPEN).exists():
        raise ValueError("یک درخواست باز یا نیازمند تطبیق وجود دارد.")
    direct = bool(campaign.telegram_connection_id and campaign.telegram_connection.connection_type == "customer_owned")
    currency = campaign.telegram_connection.currency if direct else "TON"
    op = RemoteAdOperation.objects.create(
        advertisement=ad,
        action=action,
        request_payload=parse_request(action, value, currency=currency),
    )
    if self_service:
        _authorize_customer_settings(campaign, op, actor)
        _guard(campaign, op, preflight=False)
    if self_service:
        op.result_payload = {"dispatch": "self_service_v1", "actor_id": str(actor.pk)}
        op.note = "در صف اجرای خودکار"
        op.save(update_fields=["result_payload", "note", "updated_at"])
    _audit(op,actor,"self_service_requested" if self_service else "requested")
    return op


def _manager(actor):
    if not actor.is_authenticated or not actor.is_platform_manager:
        raise PermissionDenied


@transaction.atomic
def reject_operation(operation_id, *, actor, reason):
    _manager(actor)
    op = RemoteAdOperation.objects.select_for_update().get(pk=operation_id)
    if op.status != Status.PENDING or not reason.strip():
        raise ValueError("فقط درخواست در انتظار با دلیل قابل رد است.")
    op.status=Status.REJECTED
    op.note=reason.strip()[:500]
    op.save(update_fields=["status","note","updated_at"])
    _audit(op,actor,"rejected")
    notify_customer(op.advertisement.campaign.customer,"درخواست تبلیغ رد شد",op.note,related_campaign_id=op.advertisement.campaign_id)
    return op


def _guard(campaign, op, *, preflight=True):
    direct = bool(campaign.telegram_connection_id and campaign.telegram_connection.connection_type == "customer_owned")
    if direct and op.action in (Action.INCREASE_BUDGET,Action.DECREASE_BUDGET):
        from apps.finance.native_budget import configured
        if op.action==Action.INCREASE_BUDGET or configured() or campaign.telegram_connection.currency!="TON":
            raise ValueError("تغییر اعتبار حساب اختصاصی باید با تأیید مبلغ و ارز خود حساب ثبت شود.")
    if op.action == Action.INCREASE_BUDGET and not direct:
        if not campaign.telegram_connection_id or campaign.telegram_connection.connection_type != "platform_managed":
            raise ValueError("افزایش بودجه مدیریت‌شده فقط برای حساب تأیید‌شده پلتفرم مجاز است.")
    if not settings.TELEGRAM_ADS_WRITE_ENABLED or not settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED:
        raise ValueError("عملیات زنده تبلیغات غیرفعال است.")
    if has_financial_lock(campaign) or campaign.status in {Campaign.Status.CANCELLED,Campaign.Status.FAILED,Campaign.Status.DRAFT}:
        raise ValueError("کمپین نیازمند تطبیق است.")
    existing_settings = op.action in SELF_SERVICE_ACTIONS
    if existing_settings and campaign.status not in EXISTING_CAMPAIGN_STATES:
        raise ValueError("این تغییر فقط برای تبلیغ قبلاً فعال‌شده مجاز است.")
    if op.action != Action.PAUSE:
        if campaign.customer.is_suspended:
            raise ValueError("حساب مشتری غیرفعال است.")
        if direct:
            if preflight and not existing_settings:
                assert_submission_ready(campaign)
        else:
            if not AdvertisingOrder.objects.filter(
                campaign_id=campaign.pk, customer=campaign.customer, status=AdvertisingOrder.Status.COMPLETED,
            ).exists():
                raise ValueError("برای این عملیات، سفارش تسویه‌شده و تأیید قبلی لازم است.")
            if not existing_settings:
                require_recorded_approval(campaign)
            # Existing approved ads do not need a new submission policy review.
            if preflight and not existing_settings:
                assert_submission_ready(campaign)


def _checked_remote(client, ad):
    remote = client.get_ad(ad.remote_ad_id, return_target=True)
    if not isinstance(remote, dict) or str(remote.get("ad_id")) != ad.remote_ad_id:
        raise ValueError("هویت تبلیغ از تلگرام تأیید نشد.")
    return remote


def _payload(op, remote):
    action = op.action
    status = remote.get("status")
    if action in SELF_SERVICE_ACTIONS and str(status or "").lower() not in EXISTING_REMOTE_STATES:
        raise ValueError("تلگرام وضعیت تبلیغ قبلاً فعال‌شده را تأیید نکرد.")
    if action in (Action.PAUSE, Action.RESUME):
        if action == Action.RESUME:
            try:
                remaining = Decimal(str(remote.get("remaining_budget")))
                if not remaining.is_finite() or remaining <= 0:
                    raise ValueError
            except (InvalidOperation, ValueError, TypeError):
                raise ValueError("برای ادامه تبلیغ، اعتبار باقی‌مانده مثبت و تأییدشده لازم است.") from None
        return {"is_paused": action == Action.PAUSE}
    if action == Action.REVIEW:
        if status != "ready_for_review":
            raise ValueError("تبلیغ در وضعیت آماده بررسی نیست.")
        return {}
    if action in (Action.EDIT_CPM, Action.EDIT_DAILY_LIMIT):
        expected_currency = str(
            getattr(getattr(op.advertisement.campaign, "telegram_connection", None), "currency", None) or "TON"
        ).upper()
        if remote.get("currency") != expected_currency:
            raise ValueError("ارز تبلیغ با حساب متصل مطابقت ندارد.")
        field = "cpm" if action == Action.EDIT_CPM else "daily_budget_limit"
        validated = parse_request(action, op.request_payload.get(field), currency=expected_currency)
        return {field: float(validated[field])}
    if action == Action.EDIT_TITLE:
        return parse_request(action, op.request_payload.get("title", ""))
    return op.request_payload


def operation_matches_remote(op, remote):
    """Match an uncertain write to a real read-only Ad record; never infer success."""
    if not isinstance(remote, dict):
        return False
    action = op.action
    if action in (Action.INCREASE_BUDGET, Action.DECREASE_BUDGET):
        try:
            after = Decimal(str(remote.get("remaining_budget")))
            before = Decimal(str(op.request_payload.get("budget_before")))
            delta = Decimal(str(op.request_payload["amount_ton"]))
            if (remote.get("currency") != "TON" or not after.is_finite() or not before.is_finite()
                    or not delta.is_finite() or before < 0 or after < 0 or delta <= 0):
                return False
            expected = before + delta if action == Action.INCREASE_BUDGET else before - delta
            return after == expected
        except (KeyError, InvalidOperation, TypeError, ValueError):
            return False
    if action == Action.REVIEW:
        return remote.get("status") in {"in_review", "active", "on_hold", "declined"}
    if action in (Action.PAUSE, Action.RESUME):
        state = str(remote.get("status") or "").lower()
        if action == Action.PAUSE:
            return remote.get("is_paused") is True or (state in {"stopped", "on_hold"} and remote.get("is_paused") is not False)
        return state == "active" and remote.get("is_paused") is not True
    if action in (Action.EDIT_CPM, Action.EDIT_DAILY_LIMIT):
        expected_currency = str(getattr(getattr(op.advertisement.campaign, "telegram_connection", None), "currency", None) or "TON").upper()
        if str(remote.get("currency") or "").upper() != expected_currency:
            return False
        field = "cpm" if action == Action.EDIT_CPM else "daily_budget_limit"
        try:
            observed = Decimal(str(remote[field]))
            expected = Decimal(str(op.request_payload[field]))
            return observed.is_finite() and expected.is_finite() and observed == expected
        except (KeyError, InvalidOperation, TypeError, ValueError):
            return False
    if action == Action.EDIT_TITLE:
        return isinstance(remote.get("title"), str) and remote["title"] == op.request_payload.get("title")
    return False


def reconcile_operation_readonly(operation_id, *, actor):
    """Confirm an uncertain operation using getAd only; no write or money movement.

    A mismatch, missing field or API error leaves the operation in uncertain
    state. Never retry the underlying mutation.
    """
    _manager(actor)
    op = RemoteAdOperation.objects.select_related("advertisement__campaign").get(pk=operation_id)
    if op.status != Status.UNCERTAIN:
        raise ValueError("فقط عملیات نیازمند تطبیق قابل بررسی است.")
    from apps.campaigns.rejection_recovery import MARKER as rejection_marker, reconcile as reconcile_rejection
    if (op.result_payload or {}).get("dispatch")==rejection_marker:
        if reconcile_rejection(op.pk,actor=actor):
            op.refresh_from_db()
            return op
        raise ValueError("نتیجه اصلاح هنوز قابل تطبیق نیست؛ اجرای دوباره ممنوع است.")
    from apps.finance.native_budget import MARKER, reconcile
    if (op.result_payload or {}).get("dispatch")==MARKER:
        if reconcile(op.pk,actor=actor):
            op.refresh_from_db()
            return op
        raise ValueError("رسید و وضعیت حساب هنوز قابل تطبیق نیست؛ اجرای دوباره ممنوع است.")
    # Remaining budget alone cannot establish a financial transfer or wallet settlement.
    if op.action == Action.INCREASE_BUDGET and getattr(op.advertisement.campaign.telegram_connection, "connection_type", None) != "customer_owned":
        if (op.result_payload or {}).get("dispatch") == "financial_v1":
            from apps.finance.automatic_budget import reconcile_confirmed_receipt
            if reconcile_confirmed_receipt(op.pk, actor=actor):
                op.refresh_from_db()
                return op
        raise ValueError("افزایش اعتبار مدیریت‌شده نیازمند تطبیق سند انتقال و دفتر کیف پول است؛ تطبیق صرفاً از روی مانده مجاز نیست.")
    ad = op.advertisement
    if not ad.remote_ad_id.isdigit() or len(ad.remote_ad_id) > 20:
        raise ValueError("شناسه تبلیغ برای بررسی معتبر نیست.")
    remote = _checked_remote(campaign_client(ad.campaign), ad)
    if not operation_matches_remote(op, remote):
        raise ValueError("انجام عملیات در تلگرام تأیید نشد؛ وضعیت نامطمئن حفظ شد.")
    with transaction.atomic():
        campaign = Campaign.objects.select_for_update().get(pk=ad.campaign_id)
        op = RemoteAdOperation.objects.select_for_update().get(pk=operation_id, advertisement=ad)
        if op.status != Status.UNCERTAIN:
            raise ValueError("وضعیت عملیات در حین بررسی تغییر کرد.")
        ad = TelegramAdvertisement.objects.select_for_update().get(pk=ad.pk)
        _apply_remote_ad_payload(ad, remote)
        ad.detail_synced_at = timezone.now()
        ad.save(update_fields=["remote_status", "remote_status_raw", "placement", "promotion_url", "detail_synced_at", "updated_at"])
        _sync_campaign_from_remote(ad)
        op.status = Status.COMPLETED
        op.note = "انجام عملیات از طریق استعلام خواندنی تلگرام تأیید شد."
        op.result_payload = {"ad_id": ad.remote_ad_id, "status": remote.get("status"), "confirmed": True, "reconciled_readonly": True}
        op.save(update_fields=["status", "note", "result_payload", "updated_at"])
        _audit(op, actor, "reconciled")
        notify_customer(campaign.customer, "نتیجه درخواست تبلیغ تأیید شد", op.get_action_display(), related_campaign_id=campaign.pk)
    return op


def _budget_api_call(client, op, ad):
    amount = float(op.request_payload["amount_ton"])
    key = f"tmads-budget-{op.pk}"
    if op.action == Action.INCREASE_BUDGET:
        return client.increase_ad_budget(ad.remote_ad_id, amount, idempotency_key=key)
    if op.action == Action.DECREASE_BUDGET:
        return client.decrease_ad_budget(ad.remote_ad_id, amount, idempotency_key=key)
    raise ValueError("عملیات بودجه معتبر نیست.")


def execute_operation(operation_id, *, actor):
    """Manager path; retain authorization for every existing administrative action."""
    _manager(actor)
    return _execute_operation(operation_id, actor=actor)


def execute_customer_settings(operation_id, *, actor):
    """Owner-only approved ad settings; never grant the administrative execution path."""
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    return _execute_operation(operation_id, actor=actor, customer_settings=True)


def execute_customer_cpm(operation_id, *, actor):
    """Compatibility entry point restricted to CPM."""
    if not RemoteAdOperation.objects.filter(pk=operation_id, action=Action.EDIT_CPM).exists():
        raise PermissionDenied
    return execute_customer_settings(operation_id, actor=actor)


def _authorize_customer_settings(campaign, op, actor):
    customer = getattr(actor, "customer_profile", None)
    if (not actor.is_authenticated or not actor.is_active or not customer
            or campaign.customer_id != customer.pk or campaign.customer.is_suspended
            or op.action not in SELF_SERVICE_ACTIONS
            or op.advertisement.campaign_id != campaign.pk):
        raise PermissionDenied


def _execute_operation(operation_id, *, actor, customer_settings=False, customer_budget=False):
    from apps.finance.treasury_protection import central_lock, enabled
    if enabled():
        candidate = RemoteAdOperation.objects.select_related("advertisement__campaign").get(pk=operation_id)
        if (candidate.action == Action.INCREASE_BUDGET
                and not candidate.advertisement.campaign.telegram_connection_id):
            with central_lock():
                return _execute_operation_inner(operation_id, actor=actor, customer_settings=customer_settings,
                                                customer_budget=customer_budget)
    return _execute_operation_inner(operation_id, actor=actor, customer_settings=customer_settings,
                                    customer_budget=customer_budget)


def _execute_operation_inner(operation_id, *, actor, customer_settings=False, customer_budget=False):
    """Claim before I/O; once a write is attempted, ambiguity blocks retries."""
    stub = RemoteAdOperation.objects.select_related("advertisement__campaign__telegram_connection").get(
        pk=operation_id,
    )
    if customer_settings:
        _authorize_customer_settings(stub.advertisement.campaign, stub, actor)
    if customer_budget:
        from apps.finance.automatic_budget import authorize_queued_increase
        authorize_queued_increase(stub.advertisement.campaign, stub, actor)
    managed_quote = None
    if stub.action == Action.INCREASE_BUDGET:
        direct = bool(
            stub.advertisement.campaign.telegram_connection_id
            and stub.advertisement.campaign.telegram_connection.connection_type == "customer_owned"
        )
        if not direct:
            from apps.finance.managed_budget_increase import parse_managed_increase_quote
            managed_quote = parse_managed_increase_quote(stub.request_payload or {})
    try:
        with transaction.atomic():
            campaign = Campaign.objects.select_for_update(nowait=connection.features.has_select_for_update_nowait).get(pk=stub.advertisement.campaign_id)
            op = RemoteAdOperation.objects.select_for_update(nowait=connection.features.has_select_for_update_nowait).get(pk=operation_id)
            if customer_settings:
                _authorize_customer_settings(campaign, op, actor)
                from apps.campaigns.smart_management import authorize_smart_pause
                authorize_smart_pause(campaign, op)
            elif customer_budget:
                authorize_queued_increase(campaign, op, actor)
            elif (op.result_payload or {}).get("dispatch") in {"self_service_v1", "financial_v1", "native_budget_v1", "rejection_recovery_v1"}:
                raise ValueError("درخواست در صف اجرای خودکار است.")
            if op.status != Status.PENDING:
                raise ValueError("درخواست قبلاً بررسی شده است.")
            _guard(campaign, op, preflight=False)
            op.status = Status.EXECUTING
            op.note = "در حال ارتباط با تلگرام"
            if customer_budget:
                op.result_payload = {**op.result_payload, "financial": {"stage": "preparing"}}
            if customer_settings and (op.result_payload or {}).get("dispatch") == "self_service_v1":
                op.result_payload = {**op.result_payload, "recovery": {"stage": "preparing", "attempts": 0}}
            op.save(update_fields=["status", "note", "result_payload", "updated_at"])
            _audit(op, actor, "self_service_claimed" if customer_settings else "claimed")
    except OperationalError as exc:
        # MySQL lock timeout/deadlock/NOWAIT conflict; PostgreSQL lock unavailable/deadlock.
        # The claim transaction has rolled back and no provider write was attempted.
        cause = exc.__cause__ or exc
        code = cause.args[0] if cause.args else None
        sqlstate = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
        if (connection.vendor == "mysql" and code in (1205, 1213, 3572)
                or connection.vendor == "postgresql" and sqlstate in ("55P03", "40P01")):
            logger.warning("remote claim lock conflict", exc_info=True, extra={
                "event": "remote_claim_busy", "operation_id": str(operation_id), "stage": "claim"})
            raise TelegramAdsError("کمپین هم‌اکنون در حال پردازش است. هیچ تغییر تبلیغی از این درخواست ارسال نشد؛ وضعیت را بررسی کنید.") from exc
        raise
    # No remote mutation has occurred in this preparation stage.
    try:
        ad = op.advertisement
        campaign = ad.campaign
        # Strict preflight may resolve every target bot over the network. The claim
        # is durable before doing that work; never hold campaign/operation locks here.
        _guard(campaign, op)
        if managed_quote is not None:
            from apps.finance.treasury_protection import require_quote_coverage
            require_quote_coverage(managed_quote.ton, managed_quote.cost + managed_quote.buffer,
                                   operation_id=op.pk)
            if not campaign.telegram_connection_id:
                from apps.finance.treasury_protection import require_capacity
                require_capacity(managed_quote.ton, operation_id=op.pk, campaign_id=campaign.pk)
        recovery_binding = None
        if customer_settings and (op.result_payload or {}).get("dispatch") == "self_service_v1":
            from .operation_recovery import account_binding
            recovery_binding = account_binding(campaign, ad.remote_ad_id)
        client = campaign_client(campaign)
        remote = _checked_remote(client, ad)
        if customer_budget:
            from apps.finance.automatic_budget import validate_live_increase
            recovery_binding = validate_live_increase(campaign, ad, client, remote)
        payload = _payload(op, remote) if op.action not in (Action.INCREASE_BUDGET, Action.DECREASE_BUDGET) else None
        if op.action in (Action.INCREASE_BUDGET, Action.DECREASE_BUDGET):
            request_payload = dict(op.request_payload or {})
            request_payload["budget_before"] = str(remote.get("remaining_budget"))
            with transaction.atomic():
                current = RemoteAdOperation.objects.select_for_update().get(pk=op.pk)
                if current.status != Status.EXECUTING:
                    raise ValueError("وضعیت عملیات تغییر کرده است.")
                current.request_payload = request_payload
                current.save(update_fields=["request_payload", "updated_at"])
            op.request_payload = request_payload
    except Exception as exc:
        logger.exception("remote preparation failed", extra={"event": "remote_prepare_failed",
                         "operation_id": str(operation_id), "stage": "before_write"})
        with transaction.atomic():
            op = RemoteAdOperation.objects.select_for_update().get(pk=operation_id)
            if op.status == Status.EXECUTING:
                op.status = Status.REJECTED if (customer_settings or customer_budget) else Status.PENDING
                op.note = "آماده‌سازی انجام نشد؛ هیچ درخواست تغییری ارسال نشده است."
                op.save(update_fields=["status", "note", "updated_at"])
                _audit(op, actor, "prepare_failed")
        raise TelegramAdsError("آماده‌سازی عملیات ناموفق بود؛ هیچ تغییر تبلیغی ارسال نشد.") from exc
    try:
        # Recheck mutable local guards immediately before attempting any write.
        # No external validation runs inside this short transaction.
        with transaction.atomic():
            current_campaign = Campaign.objects.select_for_update(nowait=connection.features.has_select_for_update_nowait).get(pk=campaign.pk)
            current_op = RemoteAdOperation.objects.select_for_update(nowait=connection.features.has_select_for_update_nowait).get(pk=op.pk)
            if current_op.status != Status.EXECUTING:
                raise ValueError("وضعیت درخواست تغییر کرده است.")
            if customer_settings:
                _authorize_customer_settings(current_campaign, current_op, actor)
                from apps.campaigns.smart_management import authorize_smart_pause
                authorize_smart_pause(current_campaign, current_op, remote=remote)
            _guard(current_campaign, current_op, preflight=False)
            if customer_budget:
                from apps.finance.automatic_budget import binding
                from apps.finance.managed_budget_increase import reserve_managed_budget_increase, parse_managed_increase_quote
                authorize_queued_increase(current_campaign, current_op, actor)
                if binding(current_campaign, current_op.advertisement) != recovery_binding:
                    raise ValueError("هویت حساب تبلیغ تغییر کرده است.")
                managed_quote = parse_managed_increase_quote(current_op.request_payload)
                # Reserve and commit the write barrier atomically; a failed reserve sends no API write.
                reserve_managed_budget_increase(current_campaign.customer, current_op.pk, managed_quote.total)
                current_op.result_payload = {**current_op.result_payload, "financial": {
                    "stage": "funding_possible", "binding": recovery_binding,
                }}
                current_op.save(update_fields=["result_payload", "updated_at"])
            if customer_settings and (current_op.result_payload or {}).get("dispatch") == "self_service_v1":
                from .operation_recovery import account_binding
                # Commit the ambiguity barrier before any mutation can be sent.
                # If recovery already fenced the preparation, the status check above aborts.
                if account_binding(current_campaign, current_op.advertisement.remote_ad_id) != recovery_binding:
                    raise ValueError("اتصال تبلیغ هنگام آماده‌سازی تغییر کرد.")
                current_op.result_payload = {**current_op.result_payload, "recovery": {
                    "stage": "write_possible", "attempts": 0,
                    "binding": recovery_binding,
                }}
                current_op.save(update_fields=["result_payload", "updated_at"])
    except Exception as exc:
        logger.exception("remote prewrite guard failed", extra={"event": "remote_prewrite_failed", "operation_id": str(operation_id), "stage": "before_write"})
        with transaction.atomic():
            current_op = RemoteAdOperation.objects.select_for_update().get(pk=op.pk)
            if current_op.status == Status.EXECUTING:
                current_op.status = Status.REJECTED if (customer_settings or customer_budget) else Status.PENDING
                current_op.note = "بررسی نهایی ناموفق بود؛ هیچ تغییر تبلیغی ارسال نشد."
                current_op.save(update_fields=["status", "note", "updated_at"])
                _audit(current_op, actor, "prepare_failed")
        raise TelegramAdsError("بررسی نهایی ناموفق بود؛ هیچ تغییر تبلیغی ارسال نشد.") from exc
    try:
        if managed_quote is not None:
            from apps.finance.account_funding import fund_platform_managed_transfer
            from apps.finance.managed_budget_increase import (
                reserve_managed_budget_increase,
                settle_managed_budget_increase,
            )

            if not customer_budget:
                reserve_managed_budget_increase(campaign.customer, op.pk, managed_quote.total)
            transfer = fund_platform_managed_transfer(
                campaign,
                amount=managed_quote.ton,
                idempotency_key=f"tmads-budget-fund-{op.pk}",
                operation=op,
            )
            if customer_budget:
                from apps.finance.automatic_budget import mark_ad_write_possible
                mark_ad_write_possible(op.pk, recovery_binding, transfer)
        if op.action in (Action.INCREASE_BUDGET, Action.DECREASE_BUDGET):
            if managed_quote is not None and not campaign.telegram_connection_id:
                from apps.finance.treasury_protection import central_debit_guard
                with central_debit_guard(
                    managed_quote.ton, operation_id=op.pk, campaign_id=campaign.pk,
                    client=client, quote_coverage_irr=managed_quote.cost + managed_quote.buffer,
                ):
                    budget_response = _budget_api_call(client, op, ad)
            else:
                budget_response = _budget_api_call(client, op, ad)
            if customer_budget:
                from apps.finance.automatic_budget import record_ad_receipt
                record_ad_receipt(op.pk, recovery_binding, budget_response)
        elif op.action == Action.REVIEW:
            client.submit_ad_for_review(ad.remote_ad_id)
        else:
            client.edit_advertisement(ad.remote_ad_id, payload)
        confirmed = _checked_remote(client,ad)
        valid = operation_matches_remote(op, confirmed)
        if not valid:
            raise ValueError("نتیجه عملیات هنوز تأیید نشده است.")
        with transaction.atomic():
            locked_campaign = Campaign.objects.select_for_update().get(pk=campaign.pk)
            op = RemoteAdOperation.objects.select_for_update().get(pk=op.pk)
            ad = TelegramAdvertisement.objects.select_for_update().get(pk=ad.pk)
            if op.status != Status.EXECUTING:
                raise ValueError("وضعیت عملیات تغییر کرده است.")
            if customer_budget:
                from apps.finance.automatic_budget import assert_settlement_evidence
                if has_financial_lock(locked_campaign):
                    raise ValueError("وضعیت مالی کمپین تغییر کرده است.")
                assert_settlement_evidence(locked_campaign, op, ad)
            if managed_quote is not None:
                from apps.finance.managed_budget_increase import settle_managed_budget_increase
                settle_managed_budget_increase(campaign.customer, op.pk, managed_quote)
            _apply_remote_ad_payload(ad, confirmed)
            ad.detail_synced_at = timezone.now()
            ad.save(update_fields=["remote_status", "remote_status_raw", "placement", "promotion_url", "detail_synced_at", "updated_at"])
            _sync_campaign_from_remote(ad)
            op.status = Status.COMPLETED
            op.note = ""
            op.result_payload = {**(op.result_payload or {}), "ad_id": ad.remote_ad_id, "status": confirmed.get("status"), "confirmed": True}
            op.save(update_fields=["status", "note", "result_payload", "updated_at"])
            _audit(op, actor, "self_service_completed" if customer_settings else "completed")
            notify_customer(
                locked_campaign.customer,
                "عملیات تبلیغ تأیید شد",
                op.get_action_display(),
                related_campaign_id=locked_campaign.pk,
            )
        return op
    except Exception as exc:
        logger.exception("remote execution failed", extra={"event": "remote_execution_failed",
                         "operation_id": str(operation_id), "stage": "write_or_confirmation"})
        with transaction.atomic():
            op=RemoteAdOperation.objects.select_for_update().get(pk=op.pk)
            # A late worker must never overwrite a recovered terminal state.
            if op.status == Status.EXECUTING:
                op.status=Status.UNCERTAIN
                op.note="پاسخ قطعی دریافت نشد؛ اجرای دوباره تا تطبیق ممنوع است."
                op.save(update_fields=["status","note","updated_at"])
                _audit(op,actor,"uncertain")
        raise TelegramAdsError("نتیجه عملیات نیازمند تطبیق است. دوباره اجرا نکنید.") from exc


@transaction.atomic
def withdraw_operation(campaign_id, operation_id, *, actor):
    """Withdraw only an unexecuted request; never release live or reserved funds."""
    customer=getattr(actor,"customer_profile",None)
    if not customer or customer.is_suspended:
        raise PermissionDenied
    campaign=Campaign.objects.select_for_update().get(pk=campaign_id,customer=customer)
    op=RemoteAdOperation.objects.select_for_update().filter(pk=operation_id,advertisement__campaign=campaign).first()
    if not op or op.status!=Status.PENDING:
        raise ValueError("تنها درخواست در انتظار و متعلق به همین کمپین قابل انصراف است.")
    op.status=Status.REJECTED
    op.note="درخواست پیش از اجرا توسط مشتری پس گرفته شد."
    op.save(update_fields=["status","note","updated_at"])
    _audit(op,actor,"withdrawn")
    return op
