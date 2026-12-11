from django.db import models

from apps.core.models import TimeStampedModel, UUIDModel


class APICapability(UUIDModel, TimeStampedModel):
    class State(models.TextChoices):
        SUPPORTED = "supported", "پشتیبانی‌شده"
        UNSUPPORTED = "unsupported", "پشتیبانی نمی‌شود"
        PERMISSION_DENIED = "permission_denied", "مجوز ندارد"
        UNVERIFIED = "unverified", "بررسی‌نشده"
        TEMPORARY = "temporary", "موقت"

    feature_key = models.CharField(max_length=120, unique=True)
    state = models.CharField(max_length=32, choices=State.choices, default=State.UNVERIFIED)
    details = models.JSONField(default=dict, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)


class APIRequestLog(UUIDModel, TimeStampedModel):
    operation = models.CharField(max_length=120, db_index=True)
    success = models.BooleanField(default=False)
    meta = models.JSONField(default=dict, blank=True)


class APIReconciliationRecord(UUIDModel, TimeStampedModel):
    notes = models.TextField(blank=True)
    central_ton_balance = models.DecimalField(max_digits=18, decimal_places=9, default=0)
    customer_reserved_irr = models.BigIntegerField(default=0)
    mismatch = models.BooleanField(default=False)


class RelatedAccountRequest(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار بررسی"
        EXECUTING = "executing", "در حال ایجاد"
        PROVISIONED = "provisioned", "ایجاد و تأیید شده"
        REJECTED = "rejected", "رد شده"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"

    customer = models.OneToOneField("accounts.CustomerProfile", on_delete=models.PROTECT, related_name="related_account_request")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    title = models.CharField(max_length=128)
    details = models.JSONField(default=dict)
    consent_at = models.DateTimeField()
    main_account_id = models.CharField(max_length=256, blank=True)
    remote_account_id = models.CharField(max_length=256, blank=True)
    note = models.CharField(max_length=500, blank=True)

    class AutoState(models.TextChoices):
        QUEUED = "queued", "در صف ایجاد خودکار"
        RUNNING = "running", "در حال پردازش"
        MANUAL = "manual", "نیازمند بررسی مدیر"
        RECOVERY = "recovery", "در حال بررسی اتصال"
        DONE = "done", "اتصال تأیید شد"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"

    auto_state = models.CharField(max_length=16, choices=AutoState.choices, blank=True, default="", db_index=True)
    auto_requested_at = models.DateTimeField(null=True, blank=True)
    auto_claimed_at = models.DateTimeField(null=True, blank=True)
    auto_write_at = models.DateTimeField(null=True, blank=True, db_index=True)
    auto_fingerprint = models.CharField(max_length=64, blank=True)
    auto_reason = models.CharField(max_length=64, blank=True)
    auto_recovery_attempts = models.PositiveSmallIntegerField(default=0)
    auto_recovery_at = models.DateTimeField(null=True, blank=True)

    remote_binding_guard = models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_account_id=""), then=models.F("remote_account_id")), default=models.Value(None), output_field=models.CharField(max_length=256)), output_field=models.CharField(max_length=256), db_persist=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["main_account_id", "remote_binding_guard"], name="uq_related_account_binding_guard")]


class AccountAssetOperation(UUIDModel, TimeStampedModel):
    account = models.ForeignKey(RelatedAccountRequest,on_delete=models.PROTECT,related_name="asset_operations")
    action = models.CharField(max_length=16)
    state = models.CharField(max_length=16,default="executing")
    remote_id = models.CharField(max_length=256,blank=True)

    open_account_guard = models.GeneratedField(expression=models.Case(models.When(state__in=["executing", "uncertain"], then=models.F("account_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["open_account_guard"], name="uq_open_asset_operation_guard")]


class TelegramAdsConnection(UUIDModel, TimeStampedModel):
    """Customer-isolated Telegram Ads account connection (BYOA or platform-managed)."""

    class Type(models.TextChoices):
        CUSTOMER_OWNED = "customer_owned", "حساب اختصاصی مشتری"
        PLATFORM_MANAGED = "platform_managed", "حساب مدیریت‌شده پلتفرم"

    class Status(models.TextChoices):
        CONNECTED = "connected", "متصل"
        ERROR = "error", "نیازمند بررسی"
        DISCONNECTED = "disconnected", "قطع‌شده"

    customer = models.ForeignKey(
        "accounts.CustomerProfile",
        on_delete=models.CASCADE,
        related_name="telegram_ads_connections",
    )
    connection_type = models.CharField(max_length=24, choices=Type.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CONNECTED)
    remote_account_id = models.CharField(max_length=256)
    account_title = models.CharField(max_length=200, blank=True)
    currency = models.CharField(max_length=8, blank=True)
    remaining_budget = models.DecimalField(max_digits=24, decimal_places=9, default=0)
    encrypted_access_token = models.TextField(blank=True)
    token_fingerprint = models.CharField(max_length=64, blank=True)
    related_account = models.OneToOneField(
        "telegram_ads.RelatedAccountRequest",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="telegram_connection",
    )
    is_default = models.BooleanField(default=False, db_index=True)
    capabilities = models.JSONField(default=dict, blank=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)

    remote_account_guard = models.GeneratedField(expression=models.Case(models.When(~models.Q(remote_account_id=""), then=models.F("remote_account_id")), default=models.Value(None), output_field=models.CharField(max_length=256)), output_field=models.CharField(max_length=256), db_persist=True, null=True)

    fingerprint_guard = models.GeneratedField(expression=models.Case(models.When(~models.Q(token_fingerprint=""), then=models.F("token_fingerprint")), default=models.Value(None), output_field=models.CharField(max_length=64)), output_field=models.CharField(max_length=64), db_persist=True, null=True)

    default_customer_guard = models.GeneratedField(expression=models.Case(models.When(is_default=True, then=models.F("customer_id")), default=models.Value(None), output_field=models.UUIDField()), output_field=models.UUIDField(), db_persist=True, null=True)

    class Meta:
        ordering = ["-is_default", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "connection_type"],
                name="unique_customer_telegram_connection_type",
            ),
            models.UniqueConstraint(fields=["remote_account_guard"], name="uq_connection_account_guard"),
            models.UniqueConstraint(fields=["fingerprint_guard"], name="uq_connection_fingerprint_guard"),
            models.UniqueConstraint(fields=["default_customer_guard"], name="uq_default_connection_guard"),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        connection_type="customer_owned",
                        encrypted_access_token__gt="",
                        token_fingerprint__gt="",
                        related_account__isnull=True,
                    )
                    | models.Q(
                        connection_type="platform_managed",
                        encrypted_access_token="",
                        token_fingerprint="",
                        related_account__isnull=False,
                    )
                    | models.Q(
                        connection_type="customer_owned",
                        status="disconnected",
                        encrypted_access_token="",
                        token_fingerprint="",
                        related_account__isnull=True,
                    )
                ),
                name="telegram_connection_credentials_match_type",
            ),
        ]

    @property
    def is_customer_owned(self) -> bool:
        return self.connection_type == self.Type.CUSTOMER_OWNED

    @property
    def has_available_balance(self) -> bool:
        return self.status == self.Status.CONNECTED and self.remaining_budget > 0

    def __str__(self) -> str:
        return f"{self.customer_id}:{self.connection_type}:{self.remote_account_id}"


class TelegramAdsPlatformCredential(UUIDModel, TimeStampedModel):
    """One encrypted platform-manager API credential, separate from tenant tokens."""

    slot = models.CharField(max_length=16, unique=True, default="primary", editable=False)
    encrypted_access_token = models.TextField(blank=True)
    token_fingerprint = models.CharField(max_length=64, blank=True)
    remote_account_id = models.CharField(max_length=256, blank=True)
    account_title = models.CharField(max_length=200, blank=True)
    currency = models.CharField(max_length=8, blank=True)
    remaining_budget = models.DecimalField(max_digits=24, decimal_places=9, default=0)
    is_active = models.BooleanField(default=True)
    last_checked_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.account_title or self.remote_account_id or "Telegram Ads platform account"


class TargetBotCatalogEntry(UUIDModel, TimeStampedModel):
    """Curated internal bot catalog for Similar Bots recommendations (not Telegram HTML)."""

    username = models.CharField(max_length=64, unique=True, db_index=True)
    title = models.CharField(max_length=200, blank=True)
    photo_url = models.URLField(max_length=500, blank=True)
    category = models.CharField(max_length=64, blank=True, db_index=True)
    language_codes = models.JSONField(default=list, blank=True)
    topic_ids = models.JSONField(default=list, blank=True)
    tags = models.JSONField(default=list, blank=True)
    related_usernames = models.JSONField(default=list, blank=True)
    monthly_users = models.PositiveIntegerField(null=True, blank=True)
    priority = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-priority", "username"]
        verbose_name = "Target bot catalog entry"
        verbose_name_plural = "Target bot catalog entries"

    def __str__(self) -> str:
        return self.username


class TargetChannelCatalogEntry(UUIDModel, TimeStampedModel):
    """Public channels learned from official targeting resolution."""

    username = models.CharField(max_length=64, unique=True)
    title = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=64, blank=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["username"]
