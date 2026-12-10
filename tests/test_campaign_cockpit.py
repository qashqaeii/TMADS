from decimal import Decimal
import pytest
from django.urls import reverse
from apps.campaigns.models import Campaign, AdCreative, TelegramAdvertisement
from apps.campaigns.detail_workspace import campaign_preview
from apps.campaigns.performance_advice import campaign_advice


@pytest.mark.django_db
def test_cockpit_preview_uses_remote_text_and_not_internal_name(customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        name="Internal label", destination="t.me/ExampleBot?start=abc",
        placement=Campaign.Placement.BOT_BANNER, target_type=Campaign.TargetType.BOTS)
    creative = AdCreative.objects.create(campaign=campaign, ad_text="old text")
    ad = TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="42",
        remote_status_raw={"text": "remote text"})
    preview = campaign_preview(campaign, creative, [ad])
    assert preview["text"] == "remote text"
    assert preview["destination_label"] == "ExampleBot"
    assert preview["mode"] == "bot_banner"


@pytest.mark.django_db
def test_paused_depleted_advice_is_actionable(customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        status=Campaign.Status.PAUSED)
    TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="43")
    advice = campaign_advice(campaign, {"has_stats": True, "currency": "TON",
        "remaining_ton": Decimal("0"), "spent_ton": Decimal("1.36")})
    assert "بودجه تمام شده" in advice[0]["title"]
    assert "تا شروع مجدد" in advice[0]["body"]
    assert advice[0]["target"] == "budget"
    assert sum(item["title"].startswith("بودجه تمام شده") for item in advice) == 1


@pytest.mark.django_db
def test_detail_workspace_preserves_management_and_preview(client, customer_user):
    campaign = Campaign.objects.create(customer=customer_user.customer_profile,
        name="Test cockpit", destination="t.me/ExampleBot", status=Campaign.Status.PAUSED,
        placement=Campaign.Placement.BOT_BANNER, target_type=Campaign.TargetType.BOTS)
    AdCreative.objects.create(campaign=campaign, ad_text="Actual ad copy")
    TelegramAdvertisement.objects.create(campaign=campaign, remote_ad_id="44")
    client.force_login(customer_user)
    response = client.get(reverse("campaigns:detail", args=[campaign.pk]))
    assert response.status_code == 200
    content = response.content.decode()
    assert "ga-cockpit-header" in content
    assert "campaign-panel-advisor" in content
    assert "Actual ad copy" in content
    assert reverse("campaigns:remote_management", args=[campaign.pk]) in content

    assert "campaign-kpi-ribbon--workbench" in content
    assert "ga-detail-reference-top" in content
    assert "ga-detail-reference-bottom" in content
    assert content.index('aria-label="پیش‌نمایش تبلیغ"') < content.index("روند کمپین" if 'id="campaign-chart-mini"' not in content else 'id="campaign-chart-mini"')
    assert content.count('id="campaign-tab-overview"') == 1
