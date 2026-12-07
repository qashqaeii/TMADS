"""Per-tenant AI cache, serialized daily caps and request deduplication."""
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import AiDay, AiRun
from .billing import rates, price, lock_wallet, settle
from .provider import AiError, available, complete

VERSION = "4"
PENDING_TTL = timedelta(minutes=2)


def run(
    customer,
    feature,
    system,
    context,
    validate,
    *,
    max_tokens=650,
    temperature=0.2,
    cache_ttl_seconds=3600,
):
    if not available():
        raise AiError("disabled")
    encoded = json.dumps(
        [VERSION, settings.ARVAN_AI_MODEL, feature, context],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if len(encoded) > 16_000:
        raise AiError("invalid_input")
    fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    today = timezone.localdate()
    now = timezone.now()
    pending_since = now - PENDING_TTL
    try:
        cache_ttl = max(0, min(int(cache_ttl_seconds), 86_400))
    except (TypeError, ValueError):
        cache_ttl = 3600

    with transaction.atomic():
        day, _ = AiDay.objects.get_or_create(day=today)
        AiDay.objects.select_for_update().get(pk=day.pk)
        rows = AiRun.objects.filter(day=today)
        same = rows.filter(customer=customer, feature=feature, fingerprint=fingerprint)

        cached = None
        if cache_ttl:
            cached = same.filter(
                state="ok",
                created_at__gte=now - timedelta(seconds=cache_ttl),
            ).order_by("-created_at").first()
        if cached:
            return {**cached.result, "billing": {"charged_irr": 0, "available_irr": lock_wallet(customer).available_irr}}, True

        if same.filter(state="pending", created_at__gte=pending_since).exists():
            raise AiError("busy")

        tariff = rates()
        wallet = lock_wallet(customer)
        if wallet.available_irr <= 0:
            raise AiError("insufficient_balance")
        if AiRun.objects.filter(customer=customer, state="pending", created_at__gte=pending_since).exists():
            raise AiError("busy")

        job = AiRun.objects.create(
            customer=customer,
            day=today,
            feature=feature,
            fingerprint=fingerprint,
        )

    try:
        raw, input_tokens, output_tokens = complete(
            system,
            context,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        result = validate(raw)
        if not isinstance(result, dict):
            raise AiError("invalid_output")
        amount = price(input_tokens, output_tokens, tariff)
        with transaction.atomic():
            wallet = lock_wallet(customer)
            locked_job = AiRun.objects.select_for_update().get(pk=job.pk)
            if locked_job.state != "pending":
                raise AiError("billing_conflict")
            entry = settle(wallet, locked_job, amount)
            AiRun.objects.filter(pk=job.pk).update(
                state="ok", result=result, input_tokens=input_tokens,
                output_tokens=output_tokens, error="",
            )
            result = {**result, "billing": {
                "charged_irr": amount, "available_irr": wallet.available_irr,
                "transaction_id": str(entry.pk) if entry else None,
            }}
    except AiError as exc:
        AiRun.objects.filter(pk=job.pk).update(state="failed", error=str(exc)[:32])
        raise
    except Exception:
        AiRun.objects.filter(pk=job.pk).update(state="failed", error="internal_error")
        raise

    return result, False
