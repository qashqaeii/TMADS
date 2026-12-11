from django.db import models

from apps.accounts.models import CustomerProfile
from apps.core.models import TenantOwnedModel, UUIDModel


class AdvertisingProject(TenantOwnedModel):
    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="projects")
    name = models.CharField(max_length=200)

    class Meta:
        ordering = ["-created_at"]


class Campaign(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "پیش‌نویس"
        AWAITING_PAYMENT = "awaiting_payment", "در انتظار پرداخت"
        PAYMENT_PENDING = "payment_pending", "پرداخت در جریان"
        PAID = "paid", "پرداخت‌شده"
        PENDING_REVIEW = "pending_review", "در انتظار بررسی"
        READY_FOR_SUBMISSION = "ready_for_submission", "آماده ارسال"
        SUBMITTING = "submitting", "در حال ارسال"
        AWAITING_TELEGRAM = "awaiting_telegram", "در انتظار تأیید تلگرام"
        ACTIVE = "active", "فعال"
        PAUSED = "paused", "متوقف"
        REJECTED = "rejected", "رد شده"
        COMPLETED = "completed", "پایان‌یافته"
        CANCELLED = "cancelled", "لغو"
        FAILED = "failed", "ناموفق"
        RECONCILIATION = "reconciliation", "نیازمند تطبیق"

    class Objective(models.TextChoices):
        BOT = "bot", "ربات تلگرام"
        CHANNEL = "channel", "کانال تلگرام"
        MINI_APP = "mini_app", "مینی‌اپ"
        WEBSITE = "website", "وب‌سایت"

    class Placement(models.TextChoices):
        SEARCH = "search_result", "نتایج جستجو"
        BOT_BANNER = "bot_banner", "بنر ربات"
        CHANNEL_POST = "channel_post", "پست کانال"
        VIDEO_BANNER = "video_banner", "بنر ویدیو"
        # Legacy wizard values (mapped on save)
        CHANNELS = "channels", "کانال‌ها (قدیمی)"
        VIDEO = "video", "ویدیو (قدیمی)"

    class TargetType(models.TextChoices):
        SEARCH = "search", "نتایج جستجو"
        BOTS = "bots", "داخل ربات‌ها"
        USERS = "users", "برای کاربران خاص"
        CHANNELS = "channels", "داخل کانال‌ها"

    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="campaigns")
    telegram_connection = models.ForeignKey(
        "telegram_ads.TelegramAdsConnection",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="campaigns",
    )
    project = models.ForeignKey(
        AdvertisingProject,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns",
    )
    name = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.DRAFT)
    objective = models.CharField(max_length=32, choices=Objective.choices, blank=True)
    destination = models.CharField(max_length=500, blank=True)
    placement = models.CharField(max_length=32, choices=Placement.choices, blank=True)
    target_type = models.CharField(max_length=16, choices=TargetType.choices, blank=True)
    wizard_version = models.PositiveSmallIntegerField(default=2)
    wizard_step = models.PositiveSmallIntegerField(default=1)
    wizard_data = models.JSONField(default=dict, blank=True)
    ad_settings = models.JSONField(default=dict, blank=True)
    draft_revision = models.PositiveIntegerField(default=0)
    draft_saved_at = models.DateTimeField(null=True, blank=True)
    customer_hidden_at = models.DateTimeField(null=True, blank=True, db_index=True)

    budget_irr = models.BigIntegerField(default=0)
    daily_cap_irr = models.BigIntegerField(default=0)
    account_budget_amount = models.DecimalField(max_digits=24, decimal_places=9, default=0)
    account_daily_budget_limit = models.DecimalField(max_digits=24, decimal_places=9, default=0)
    budget_currency = models.CharField(max_length=8, blank=True)
    cpm_bid = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    schedule_start = models.DateTimeField(null=True, blank=True)
    schedule_end = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["customer", "status"]),
        ]


class AdCreative(TenantOwnedModel):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="creatives")
    title = models.CharField(max_length=200, blank=True)
    ad_text = models.TextField(blank=True)
    cta_label = models.CharField(max_length=64, blank=True)
    media = models.FileField(upload_to="ad_media/", blank=True)
    website_photo = models.FileField(upload_to="website_photos/", blank=True)

    class Meta:
        ordering = ["-created_at"]


class CampaignTargeting(TenantOwnedModel):
    campaign = models.OneToOneField(Campaign, on_delete=models.CASCADE, related_name="targeting")
    config = models.JSONField(default=dict, blank=True)


class TelegramAdvertisement(TenantOwnedModel):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="remote_ads")
    remote_ad_id = models.CharField(max_length=64, blank=True, db_index=True)
    remote_account_id = models.CharField(max_length=256, blank=True, db_index=True)
    remote_status = models.CharField(max_length=64, blank=True)
    remote_status_raw = models.JSONField(default=dict, blank=True)
    detail_synced_at = models.DateTimeField(null=True, blank=True, db_index=True)
    stats_synced_at = models.DateTimeField(null=True, blank=True, db_index=True)
    detail_attempted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    stats_attempted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    placement = models.CharField(max_length=64, blank=True)
    promotion_url = models.URLField(max_length=500, blank=True)

    ad_id_guard = models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_ad_id=""), then=models.F("remote_ad_id")), default=models.Value(None), output_field=models.CharField(max_length=64)), output_field=models.CharField(max_length=64), db_persist=True, null=True)

    class Meta:
        constraints = [
            # Legacy ads without account scope keep global uniqueness of remote_ad_id.
            models.UniqueConstraint(fields=["remote_account_id", "ad_id_guard"], name="uq_remote_ad_binding_guard"),
            # Account-scoped uniqueness: the same remote ad id may exist on different accounts.
            
        ]


class CampaignStatisticsSnapshot(TenantOwnedModel):
    advertisement = models.ForeignKey(
        TelegramAdvertisement,
        on_delete=models.CASCADE,
        related_name="statistics",
    )
    snapshot_date = models.DateField(db_index=True)
    impressions = models.BigIntegerField(default=0)
    clicks = models.BigIntegerField(default=0)
    actions = models.BigIntegerField(default=0)
    spent_ton = models.DecimalField(max_digits=18, decimal_places=9, default=0)
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["advertisement", "snapshot_date"],
                name="unique_ad_daily_snapshot",
            ),
        ]
        ordering = ["-snapshot_date"]


class CampaignStatusHistory(UUIDModel):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="status_history")
    from_status = models.CharField(max_length=32, blank=True)
    to_status = models.CharField(max_length=32)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class RemoteAdOperation(TenantOwnedModel):
    class Action(models.TextChoices):
        PAUSE = "pause", "توقف تبلیغ"
        RESUME = "resume", "ادامه تبلیغ"
        REVIEW = "review", "ارسال مجدد برای بررسی"
        EDIT_CPM = "edit_cpm", "تغییر CPM"
        EDIT_DAILY_LIMIT = "edit_daily_limit", "تغییر سقف روزانه"
        EDIT_TITLE = "edit_title", "تغییر عنوان داخلی"
        INCREASE_BUDGET = "increase_budget", "افزایش اعتبار تبلیغ"
        DECREASE_BUDGET = "decrease_budget", "کاهش اعتبار تبلیغ"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار اپراتور"
        EXECUTING = "executing", "در حال اجرا"
        COMPLETED = "completed", "انجام‌شده"
        REJECTED = "rejected", "رد شده"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"

    advertisement = models.ForeignKey(TelegramAdvertisement, on_delete=models.PROTECT, related_name="operations")
    action = models.CharField(max_length=24, choices=Action.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    request_payload = models.JSONField(default=dict)
    result_payload = models.JSONField(default=dict)
    note = models.CharField(max_length=500, blank=True)

    open_ad_guard = models.GeneratedField(expression=models.Case(models.When(status__in=["pending", "executing", "uncertain"], then=models.F("advertisement_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["open_ad_guard"], name="uq_open_ad_operation_guard"),
        ]


class CampaignAutomationRule(TenantOwnedModel):
    """Owner-configured monitoring policy; this phase has no mutation executor."""

    class Kind(models.TextChoices):
        LOW_CTR = "low_ctr", "نرخ کلیک پایین"
        LOW_REMAINING = "low_remaining", "اعتبار باقی‌مانده کم"
        NO_ACTIONS = "no_actions", "کلیک بدون اقدام"

    class Mode(models.TextChoices):
        MONITOR = "monitor", "نظارتی"

    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name="automation_rules")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    mode = models.CharField(max_length=16, choices=Mode.choices, default=Mode.MONITOR)
    enabled = models.BooleanField(default=False)
    config = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=1)
    last_evaluated_at = models.DateTimeField(null=True, blank=True)
    last_outcome = models.CharField(max_length=16, blank=True)
    last_reason = models.CharField(max_length=64, blank=True)
    last_evidence = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["campaign", "kind"], name="unique_campaign_automation_kind"),
        ]
        indexes = [
            models.Index(fields=["enabled", "last_evaluated_at"], name="camp_auto_due_idx"),
        ]


class CampaignAutomationDecision(TenantOwnedModel):
    """Historical state transition; never indicates a Telegram write."""

    class Outcome(models.TextChoices):
        MATCHED = "matched", "شرط برقرار"
        CLEAR = "clear", "شرط برقرار نیست"
        SKIPPED = "skipped", "بررسی انجام نشد"

    rule = models.ForeignKey(CampaignAutomationRule, on_delete=models.CASCADE, related_name="decisions")
    rule_revision = models.PositiveIntegerField()
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    reason = models.CharField(max_length=64)
    recommendation = models.CharField(max_length=32, blank=True)
    evidence = models.JSONField(default=dict)
    config_snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [
            models.Index(fields=["rule", "-created_at"], name="camp_auto_history_idx"),
        ]


class CampaignSmartManagement(TenantOwnedModel):
    class Mode(models.TextChoices):
        OFF = "off", "خاموش"
        SUGGEST = "suggest", "پیشنهاد هوشمند"
        AUTO = "auto", "مدیریت خودکار"

    campaign = models.OneToOneField(Campaign, on_delete=models.CASCADE, related_name="smart_management")
    mode = models.CharField(max_length=16, choices=Mode.choices, default=Mode.OFF)
    revision = models.PositiveIntegerField(default=1)
    consent = models.JSONField(default=dict)
    auto_operation_id = models.UUIDField(null=True, blank=True)


class CampaignAutoSubmission(TenantOwnedModel):
    """Durable system-review job for a newly paid campaign; never impersonates staff."""
    class State(models.TextChoices):
        QUEUED = "queued", "در صف بررسی خودکار"
        RUNNING = "running", "در حال بررسی و ارسال"
        MANUAL = "manual", "نیازمند بررسی مدیر"
        SENT = "sent", "ارسال به تلگرام ثبت شد"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"
        CLOSED = "closed", "خارج از صف خودکار"

    campaign = models.OneToOneField(Campaign, on_delete=models.CASCADE, related_name="auto_submission")
    order_id = models.UUIDField()
    acceptance_id = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    reason = models.CharField(max_length=64, blank=True)
    evaluation_id = models.UUIDField(null=True, blank=True)
    policy_version_code = models.CharField(max_length=64, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    approved_total_irr = models.BigIntegerField(default=0)
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "created_at"], name="camp_auto_submit_due_idx")]


class DirectCampaignSubmission(TenantOwnedModel):
    """Explicit customer authorization for one account-scoped create operation."""
    class State(models.TextChoices):
        QUEUED = "queued", "در صف ارسال مستقیم"
        RUNNING = "running", "در حال بررسی و ارسال"
        RETRY = "retry", "نیازمند اقدام مشتری"
        REVIEW = "review", "نیازمند بررسی تکمیلی"
        SENT = "sent", "ارسال شد"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"

    campaign = models.OneToOneField(Campaign, on_delete=models.PROTECT, related_name="direct_submission")
    acceptance_id = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    reason = models.CharField(max_length=64, blank=True)
    requested_at = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True, blank=True)
    write_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "requested_at"], name="direct_submit_due_idx")]
