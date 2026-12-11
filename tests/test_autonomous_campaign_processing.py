from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.campaigns.models import Campaign, AdCreative, CampaignAutoSubmission, TelegramAdvertisement
from apps.finance.models import AdvertisingOrder, AccountFundingTransfer
from apps.finance.services import ensure_wallet, outstanding_order_reservation
from apps.operations import autonomous_submission as auto
from apps.operations.review import require_recorded_approval
from apps.policies.constants import FindingSeverity, OperatorAuthorizationState
from apps.policies.models import OperatorAdvertisingAuthorization, OpsPolicyReview
from apps.policies.services.preflight import CampaignPolicyPreflight
from apps.policies.services.policy_versions import get_active_policy_version
from apps.policies.services.types import PolicyRunResult, PolicyFindingDTO
from apps.telegram_ads.models import RelatedAccountRequest, TelegramAdsConnection
from tests.test_submission_safety import paid_campaign

State = CampaignAutoSubmission.State


@pytest.fixture
def new_paid(customer_user, settings):
    settings.GRAMADS_AUTO_SUBMISSION_ENABLED = True
    settings.GRAMADS_AUTO_SUBMISSION_MAX_IRR = 100_000_000
    settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR = 200_000_000
    settings.TELEGRAM_ADS_WRITE_ENABLED = True
    settings.TELEGRAM_ADS_PAID_SUBMISSION_ENABLED = True
    campaign, order = paid_campaign(customer_user)
    campaign.ops_policy_reviews.all().delete()
    customer = campaign.customer
    related = RelatedAccountRequest.objects.create(customer=customer, title="Child",
        status="provisioned", consent_at=timezone.now(), main_account_id="main", remote_account_id="child")
    conn = TelegramAdsConnection.objects.create(customer=customer, connection_type="platform_managed",
        status="connected", related_account=related, remote_account_id="child", currency="TON")
    campaign.telegram_connection = conn
    campaign.objective = Campaign.Objective.CHANNEL
    campaign.status = Campaign.Status.PENDING_REVIEW
    campaign.ad_settings = {"terms_accepted":True,"destination_rights_confirmed":True,
        "channel_active_confirmed":True,"profile_complete_confirmed":True}
    campaign.save()
    AdCreative.objects.create(campaign=campaign, title="Standard", ad_text="معرفی کانال")
    OperatorAdvertisingAuthorization.objects.filter(is_current=True).update(is_current=False)
    OperatorAdvertisingAuthorization.objects.create(state=OperatorAuthorizationState.APPROVED,
        documented_basis="test evidence", is_current=True)
    acceptance = CampaignPolicyPreflight.record_acceptance(campaign, acceptance_text=auto.AUTO_CONSENT_TEXT)
    return campaign, order, acceptance


def clean_policy(findings=None):
    return PolicyRunResult(policy_version_code=get_active_policy_version().code,
        submission_ready=True, findings=findings or [])


@pytest.mark.django_db
def test_feature_off_and_no_backfill(new_paid, settings):
    campaign, order, acceptance = new_paid
    settings.GRAMADS_AUTO_SUBMISSION_ENABLED = False
    assert auto.enqueue_paid(campaign, acceptance) is None
    settings.GRAMADS_AUTO_SUBMISSION_ENABLED = True
    assert auto.process_next() == "idle"
    assert not CampaignAutoSubmission.objects.exists()


@pytest.mark.django_db
def test_queue_is_idempotent_and_no_provider_calls(new_paid):
    campaign, order, acceptance = new_paid
    with patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        first = auto.enqueue_paid(campaign, acceptance)
        second = auto.enqueue_paid(campaign, acceptance)
        assert first.pk == second.pk
        assert CampaignAutoSubmission.objects.count() == 1
        submit.assert_not_called()
    assert not campaign.ops_policy_reviews.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("severity", [FindingSeverity.WARNING, FindingSeverity.UNKNOWN, FindingSeverity.REVIEW_REQUIRED, FindingSeverity.BLOCKED])
def test_unclear_policy_requires_human(new_paid, severity):
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    finding = PolicyFindingDTO(rule_id="test", severity=severity, message_fa="test")
    with patch("apps.policies.services.preflight.evaluate_campaign", return_value=clean_policy([finding])), \
         patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        assert auto.process_next() == State.MANUAL
        submit.assert_not_called()
    job.refresh_from_db()
    campaign.refresh_from_db()
    assert job.reason == "policy_review" and campaign.status == Campaign.Status.PENDING_REVIEW
    assert outstanding_order_reservation(ensure_wallet(campaign.customer), order.pk) == order.total_irr


@pytest.mark.django_db
@pytest.mark.parametrize("change", ["content", "daily_cap", "authorization", "disabled", "expired", "suspension"])
def test_changed_or_ineligible_job_never_sends(new_paid, settings, change):
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    if change == "content":
        campaign.creatives.update(ad_text="changed")
    elif change == "daily_cap":
        settings.GRAMADS_AUTO_SUBMISSION_DAILY_MAX_IRR = order.total_irr-1
    elif change == "authorization":
        OperatorAdvertisingAuthorization.objects.filter(is_current=True).update(state="pending")
    elif change == "disabled":
        settings.GRAMADS_AUTO_SUBMISSION_ENABLED = False
    elif change == "expired":
        CampaignAutoSubmission.objects.filter(pk=job.pk).update(created_at=timezone.now()-timedelta(hours=1))
    else:
        campaign.customer.is_suspended = True
        campaign.customer.save(update_fields=["is_suspended"])
    with patch("apps.policies.services.preflight.evaluate_campaign", return_value=clean_policy()), \
         patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        assert auto.process_next() == State.MANUAL
        submit.assert_not_called()
    assert not AccountFundingTransfer.objects.exists()


@pytest.mark.django_db
def test_system_approval_and_actual_claim_use_existing_submission_once(new_paid):
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    def create(campaign, **kwargs):
        TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="123", remote_account_id="child")
    with patch("apps.policies.services.preflight.evaluate_campaign", side_effect=lambda *a, **kw: clean_policy()), \
         patch("apps.telegram_ads.services.submission.campaign_client") as client, \
         patch("apps.telegram_ads.services.submission.TelegramAdsClient") as central, \
         patch("apps.telegram_ads.services.submission.campaign_account_snapshot", return_value={"currency":"TON","remaining_budget":100}), \
         patch("apps.telegram_ads.services.submission._fund_platform_managed_account") as fund, \
         patch("apps.telegram_ads.services.submission.execute_create_ad", side_effect=create) as execute:
        client.return_value.resolve_target_channel.return_value = {"channel_id":-100123}
        central.return_value.get_account.return_value = {"account_id":"main","currency":"TON","remaining_budget":"500"}
        assert auto.process_next() == State.SENT
        assert auto.process_next() == "idle"
        fund.assert_called_once()
        execute.assert_called_once()
    campaign.refresh_from_db()
    order.refresh_from_db()
    job.refresh_from_db()
    assert campaign.status == Campaign.Status.AWAITING_TELEGRAM
    assert order.status == AdvertisingOrder.Status.SUBMITTING
    assert job.state == State.SENT and job.approved_at and job.evaluation_id
    assert not OpsPolicyReview.objects.filter(campaign=campaign).exists()
    require_recorded_approval(campaign)
    with pytest.raises(ValueError):
        require_recorded_approval(campaign, human_only=True)
    assert outstanding_order_reservation(ensure_wallet(campaign.customer), order.pk) == order.total_irr


@pytest.mark.django_db
def test_destination_failure_returns_to_manual_queue(new_paid):
    campaign, order, acceptance = new_paid
    auto.enqueue_paid(campaign, acceptance)
    with patch("apps.policies.services.preflight.evaluate_campaign", side_effect=lambda *a, **kw: clean_policy()), \
         patch("apps.telegram_ads.services.submission.campaign_client") as client, \
         patch("apps.telegram_ads.services.submission._fund_platform_managed_account") as fund, \
         patch("apps.telegram_ads.services.submission.execute_create_ad") as execute:
        client.return_value.resolve_target_channel.return_value = {}
        assert auto.process_next() == State.MANUAL
        fund.assert_not_called()
        execute.assert_not_called()
    campaign.refresh_from_db()
    assert campaign.status == Campaign.Status.PENDING_REVIEW


@pytest.mark.django_db
def test_stale_claim_is_fenced_not_replayed(new_paid):
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    assert auto._claim_job(job.pk)
    campaign.status = Campaign.Status.SUBMITTING
    campaign.save(update_fields=["status"])
    order.status = AdvertisingOrder.Status.SUBMITTING
    order.save(update_fields=["status"])
    CampaignAutoSubmission.objects.filter(pk=job.pk).update(claimed_at=timezone.now()-timedelta(hours=1))
    with patch("apps.telegram_ads.services.submission.submit_campaign_to_telegram") as submit:
        auto.process_next()
        submit.assert_not_called()
    job.refresh_from_db()
    campaign.refresh_from_db()
    assert job.state == State.UNCERTAIN
    assert campaign.status == Campaign.Status.RECONCILIATION
    assert outstanding_order_reservation(ensure_wallet(campaign.customer), order.pk) == order.total_irr


@pytest.mark.django_db
def test_manual_submit_cannot_compete_with_running_job(new_paid):
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    assert auto._claim_job(job.pk)
    with pytest.raises(ValueError):
        auto.require_manual_lane(campaign)
    assert not auto._claim_job(job.pk)


@pytest.mark.django_db
def test_manager_exception_queue_filters_active_jobs(client, customer_user, new_paid):
    from apps.accounts.models import User
    from django.urls import reverse
    campaign, order, acceptance = new_paid
    job = auto.enqueue_paid(campaign, acceptance)
    manager = User.objects.create_user(username="auto-manager", role=User.Role.ADMIN)
    client.force_login(manager)
    url = reverse("operations:campaigns")
    assert campaign not in list(client.get(url).context["campaigns"])
    assert campaign in list(client.get(url, {"status":"pending_review"}).context["campaigns"])
    job.state = State.MANUAL
    job.save(update_fields=["state"])
    assert campaign in list(client.get(url).context["campaigns"])


@pytest.mark.django_db
def test_legacy_checkout_without_specific_consent_stays_manual(new_paid):
    campaign, order, acceptance = new_paid
    legacy = CampaignPolicyPreflight.record_acceptance(campaign, acceptance_text="old checkout")
    assert auto.enqueue_paid(campaign, legacy) is None
    assert not CampaignAutoSubmission.objects.exists()
