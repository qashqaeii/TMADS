"""Phase 06.01: deterministic, read-only campaign monitoring.

Rules are explicitly enabled by their owner. Evaluations use confirmed local
Telegram observations, not provider calls or estimated money. The only side
effects are rule state and transition history in the database.
"""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import logging

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.campaigns.metrics import lifetime_metrics_for_advertisement
from apps.campaigns.models import (
    Campaign, CampaignAutomationDecision, CampaignAutomationRule, RemoteAdOperation,
)
from apps.core.models import AuditLog
from apps.telegram_ads.services.sync import has_financial_lock

logger = logging.getLogger("gramads.diagnostics")
Kind = CampaignAutomationRule.Kind
Outcome = CampaignAutomationDecision.Outcome
MAX_AGE = timedelta(minutes=15)
INTERVAL = timedelta(minutes=5)
BATCH_SIZE = 20
OPEN = (RemoteAdOperation.Status.PENDING, RemoteAdOperation.Status.EXECUTING,
        RemoteAdOperation.Status.UNCERTAIN)


def _number(value, minimum, maximum, quantum):
    if isinstance(value, bool):
        raise ValueError("مقدار قانون معتبر نیست.")
    try:
        number = Decimal(str(value))
        if (not number.is_finite() or not minimum <= number <= maximum
                or number != number.quantize(quantum)):
            raise ValueError
        return number.quantize(quantum)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("مقدار قانون معتبر نیست.") from None


def validate_config(kind, config):
    """Strict allowlist. No arbitrary code, financial actions or undefined windows."""
    if not isinstance(config, dict):
        raise ValueError("تنظیمات قانون معتبر نیست.")
    if kind == Kind.LOW_CTR and set(config) == {"threshold_pct", "min_impressions"}:
        return {
            "threshold_pct": str(_number(config["threshold_pct"], Decimal("0.01"), Decimal("100"), Decimal("0.01"))),
            "min_impressions": int(_number(config["min_impressions"], Decimal("100"), Decimal("1000000000"), Decimal("1"))),
        }
    if kind == Kind.LOW_REMAINING and set(config) == {"threshold_ton"}:
        return {"threshold_ton": str(_number(config["threshold_ton"], Decimal("0.01"), Decimal("1000000"), Decimal("0.01")))}
    if kind == Kind.NO_ACTIONS and set(config) == {"min_clicks"}:
        return {"min_clicks": int(_number(config["min_clicks"], Decimal("10"), Decimal("1000000000"), Decimal("1")))}
    raise ValueError("نوع قانون یا تنظیمات آن پشتیبانی نمی‌شود.")


def _owner(campaign, actor):
    profile = getattr(actor, "customer_profile", None)
    if (not getattr(actor, "is_authenticated", False) or not actor.is_active
            or not profile or profile.pk != campaign.customer_id
            or campaign.customer.is_suspended):
        raise PermissionDenied


@transaction.atomic
def configure_rule(campaign_id, *, actor, kind, config, enabled=False, mode="monitor"):
    campaign = Campaign.objects.select_for_update().get(pk=campaign_id)
    _owner(campaign, actor)
    if campaign.customer_hidden_at or campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED}:
        raise ValueError("این کمپین برای پایش قابل انتخاب نیست.")
    if type(enabled) is not bool or mode != CampaignAutomationRule.Mode.MONITOR:
        raise ValueError("در این نسخه فقط حالت نظارتی مجاز است.")
    config = validate_config(kind, config)
    rule, created = CampaignAutomationRule.objects.select_for_update().get_or_create(
        campaign=campaign, kind=kind, defaults={"config": config, "enabled": enabled, "mode": mode},
    )
    if not created:
        if (rule.config, rule.enabled, rule.mode) == (config, enabled, mode):
            return rule
        rule.config, rule.enabled, rule.mode = config, enabled, mode
        rule.revision += 1
        rule.last_evaluated_at = None
        rule.last_outcome = rule.last_reason = ""
        rule.last_evidence = {}
        rule.save(update_fields=["config", "enabled", "mode", "revision", "last_evaluated_at",
                                 "last_outcome", "last_reason", "last_evidence", "updated_at"])
    AuditLog.objects.create(actor=actor, action="campaign_automation.configured",
        entity_type="campaign_automation_rule", entity_id=rule.pk,
        new_state={"campaign_id": str(campaign.pk), "kind": kind, "revision": rule.revision,
                   "enabled": enabled, "mode": mode, "config": config})
    return rule


@dataclass(frozen=True)
class Evaluation:
    outcome: str
    reason: str
    evidence: dict
    recommendation: str = ""


def _skip(reason, evidence=None):
    return Evaluation(Outcome.SKIPPED, reason, evidence or {})


def evaluate_observation(kind, config, ad, *, now):
    """Pure evaluation of lifetime observations only, with no external writes."""
    try:
        config = validate_config(kind, config)
    except ValueError:
        return _skip("invalid_config")
    timestamp = ad.detail_synced_at
    if not timestamp or timestamp > now or now - timestamp > MAX_AGE:
        return _skip("stale_or_unknown_data")
    m = lifetime_metrics_for_advertisement(ad)
    evidence = {"scope": "lifetime", "observed_at": timestamp.isoformat(),
                "advertisement_id": str(ad.pk), "currency": m.currency}
    if kind == Kind.LOW_CTR:
        if (not m.has_impressions or not m.has_clicks or m.clicks > m.impressions
                or m.impressions < config["min_impressions"]):
            return _skip("insufficient_impressions_or_clicks", evidence)
        ctr = Decimal(m.clicks) * 100 / Decimal(m.impressions)
        evidence.update(impressions=m.impressions, clicks=m.clicks, ctr_pct=str(ctr.quantize(Decimal("0.0001"))))
        matched = ctr < Decimal(config["threshold_pct"])
        return Evaluation(Outcome.MATCHED if matched else Outcome.CLEAR,
            "ctr_below_threshold" if matched else "ctr_at_or_above_threshold",
            evidence, "review_performance" if matched else "")
    if kind == Kind.LOW_REMAINING:
        if m.currency != "TON" or m.remaining_ton is None:
            return _skip("unknown_ton_balance", evidence)
        evidence["remaining_ton"] = str(m.remaining_ton)
        matched = m.remaining_ton <= Decimal(config["threshold_ton"])
        return Evaluation(Outcome.MATCHED if matched else Outcome.CLEAR,
            "remaining_at_or_below_threshold" if matched else "remaining_above_threshold",
            evidence, "review_budget" if matched else "")
    if kind == Kind.NO_ACTIONS:
        if (not m.has_clicks or not m.has_actions or not m.action_type
                or m.clicks < config["min_clicks"]):
            return _skip("insufficient_or_undefined_actions", evidence)
        evidence.update(clicks=m.clicks, actions=m.actions, action_type=m.action_type)
        matched = m.actions == 0
        return Evaluation(Outcome.MATCHED if matched else Outcome.CLEAR,
            "clicks_without_actions" if matched else "actions_observed",
            evidence, "review_performance" if matched else "")
    return _skip("unsupported_rule")


def _evaluate_campaign(campaign, rule, now):
    if (campaign.customer_hidden_at or campaign.customer.is_suspended
            or not campaign.customer.user.is_active
            or campaign.status not in {Campaign.Status.ACTIVE, Campaign.Status.PAUSED}):
        return _skip("campaign_not_eligible")
    if has_financial_lock(campaign):
        return _skip("financial_lock")
    ads = list(campaign.remote_ads.exclude(remote_ad_id="").order_by("pk")[:2])
    if len(ads) != 1:
        return _skip("ambiguous_ad")
    ad = ads[0]
    connection = campaign.telegram_connection
    if (not connection or connection.customer_id != campaign.customer_id
            or connection.status != "connected" or not connection.remote_account_id
            or connection.remote_account_id != ad.remote_account_id
            or not ad.remote_ad_id.isdigit() or len(ad.remote_ad_id) > 20):
        return _skip("unverified_account")
    if ad.operations.filter(status__in=OPEN).exists():
        return _skip("open_remote_operation")
    raw = ad.remote_status_raw if isinstance(ad.remote_status_raw, dict) else {}
    if raw.get("status") not in {"active", "stopped", "on_hold"}:
        return _skip("unverified_remote_state")
    return evaluate_observation(rule.kind, rule.config, ad, now=now)


@transaction.atomic
def evaluate_rule(rule_id, *, now=None):
    """One short transaction; campaign lock serializes edits, sync and evaluations."""
    if not getattr(settings, "GRAMADS_CAMPAIGN_MONITORING_ENABLED", False):
        return None
    now = now or timezone.now()
    stub = CampaignAutomationRule.objects.filter(pk=rule_id).values("campaign_id").first()
    if not stub:
        return None
    campaign = Campaign.objects.select_for_update().get(pk=stub["campaign_id"])
    rule = CampaignAutomationRule.objects.select_for_update().filter(pk=rule_id, campaign=campaign).first()
    if (not rule or not rule.enabled or rule.mode != CampaignAutomationRule.Mode.MONITOR
            or (rule.last_evaluated_at and rule.last_evaluated_at > now - INTERVAL)):
        return None
    result = _evaluate_campaign(campaign, rule, now)
    # Only state transitions create history; continuous matching is not repeated.
    if (rule.last_outcome, rule.last_reason) != (result.outcome, result.reason):
        CampaignAutomationDecision.objects.create(
            rule=rule, rule_revision=rule.revision, outcome=result.outcome,
            reason=result.reason, recommendation=result.recommendation,
            evidence=result.evidence, config_snapshot=rule.config,
        )
        from apps.campaigns.smart_management import on_rule_transition
        on_rule_transition(campaign, rule, result)
    rule.last_evaluated_at = now
    rule.last_outcome = result.outcome
    rule.last_reason = result.reason
    rule.last_evidence = result.evidence
    rule.save(update_fields=["last_evaluated_at", "last_outcome", "last_reason", "last_evidence", "updated_at"])
    if result.outcome != Outcome.SKIPPED:
        from apps.campaigns.smart_management import consider_pause
        consider_pause(campaign, rule, now=now)
    return result


def evaluate_due_rules():
    if not getattr(settings, "GRAMADS_CAMPAIGN_MONITORING_ENABLED", False):
        return {"evaluated": 0, "matched": 0, "errors": 0}
    now = timezone.now()
    ids = list(CampaignAutomationRule.objects.filter(
        enabled=True, mode=CampaignAutomationRule.Mode.MONITOR,
    ).filter(Q(last_evaluated_at__isnull=True) | Q(last_evaluated_at__lte=now-INTERVAL))
        .order_by(F("last_evaluated_at").asc(nulls_first=True), "pk").values_list("pk", flat=True)[:BATCH_SIZE])
    counts = {"evaluated": 0, "matched": 0, "errors": 0}
    for pk in ids:
        try:
            result = evaluate_rule(pk, now=now)
            if result is not None:
                counts["evaluated"] += 1
                counts["matched"] += int(result.outcome == Outcome.MATCHED)
        except Exception:
            counts["errors"] += 1
            logger.exception("campaign monitoring evaluation failed", extra={"rule_id": str(pk)})
    return counts
