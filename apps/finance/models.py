from decimal import Decimal

from django.db import models

from apps.accounts.models import CustomerProfile
from apps.core.models import TenantOwnedModel, TimeStampedModel, UUIDModel


class Wallet(TenantOwnedModel):
    customer = models.OneToOneField(
        CustomerProfile,
        on_delete=models.CASCADE,
        related_name="wallet",
    )
    available_irr = models.BigIntegerField(default=0)
    reserved_irr = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(available_irr__gte=0),
                name="wallet_available_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(reserved_irr__gte=0),
                name="wallet_reserved_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"Wallet {self.customer_id}"


class WalletLedgerEntry(UUIDModel, TimeStampedModel):
    class EntryType(models.TextChoices):
        DEPOSIT = "deposit", "واریز"
        RESERVATION = "reservation", "رزرو"
        RESERVATION_RELEASE = "reservation_release", "آزادسازی رزرو"
        CREDIT_ALLOCATION = "credit_allocation", "تخصیص اعتبار تبلیغاتی"
        SPEND = "spend", "هزینه تبلیغ"
        SERVICE_FEE = "service_fee", "کارمزد سرویس"
        REFUND = "refund", "بازپرداخت"
        ADJUSTMENT = "adjustment", "تعدیل دستی"

    wallet = models.ForeignKey(Wallet, on_delete=models.CASCADE, related_name="ledger_entries")
    entry_type = models.CharField(max_length=32, choices=EntryType.choices)
    amount_irr = models.BigIntegerField()
    balance_after_available = models.BigIntegerField()
    balance_after_reserved = models.BigIntegerField()
    idempotency_key = models.CharField(max_length=128, unique=True)
    description = models.CharField(max_length=255, blank=True)
    related_order_id = models.UUIDField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class ExchangeRate(UUIDModel, TimeStampedModel):
    ton_per_irr = models.DecimalField(max_digits=24, decimal_places=12)
    source = models.CharField(max_length=120, default="manual")
    is_active = models.BooleanField(default=True)
    details = models.JSONField(default=dict, blank=True)


class PlatformFeeRule(UUIDModel, TimeStampedModel):
    percent = models.PositiveSmallIntegerField(default=5)
    is_active = models.BooleanField(default=True)


class GramRateMarkupRule(UUIDModel, TimeStampedModel):
    """Admin markup on Nobitex Gram ask, applied silently to customer rates/quotes."""

    percent = models.PositiveSmallIntegerField(
        default=0,
        help_text="Percent added on top of Nobitex ask for customer pricing (0–100).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(percent__gte=0) & models.Q(percent__lte=100),
                name="gram_rate_markup_percent_range",
            ),
        ]

    def __str__(self) -> str:
        return f"Gram markup {self.percent}%"


class AdvertisingOrder(TenantOwnedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "پیش‌نویس"
        AWAITING_PAYMENT = "awaiting_payment", "در انتظار پرداخت"
        PAYMENT_PENDING = "payment_pending", "پرداخت در جریان"
        PAID = "paid", "پرداخت‌شده"
        READY_FOR_SUBMISSION = "ready", "آماده ارسال"
        SUBMITTING = "submitting", "در حال ارسال"
        COMPLETED = "completed", "تکمیل"
        CANCELLED = "cancelled", "لغو"
        FAILED = "failed", "ناموفق"

    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="orders")
    campaign_id = models.UUIDField(db_index=True)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.DRAFT)
    quote_expires_at = models.DateTimeField(null=True, blank=True)
    reconcile_attempts = models.PositiveSmallIntegerField(default=0)
    reconcile_next_at = models.DateTimeField(null=True, blank=True)
    reconcile_reason = models.CharField(max_length=40, blank=True, default="")

    advertising_budget_irr = models.BigIntegerField(default=0)
    service_fee_irr = models.BigIntegerField(default=0)
    total_irr = models.BigIntegerField(default=0)
    ton_allocation = models.DecimalField(max_digits=18, decimal_places=9, default=Decimal("0"))
    exchange_rate_id = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status","reconcile_next_at"], name="order_reconcile_due_idx")]


class PriceQuote(UUIDModel, TimeStampedModel):
    order = models.OneToOneField(AdvertisingOrder, on_delete=models.CASCADE, related_name="quote")
    payload = models.JSONField(default=dict)
    expires_at = models.DateTimeField()
    locked_total_irr = models.BigIntegerField()


class Payment(TenantOwnedModel):
    class Status(models.TextChoices):
        CREATED = "created", "ایجاد شده"
        REDIRECTED = "redirected", "هدایت به درگاه"
        VERIFIED = "verified", "تأیید شده"
        FAILED = "failed", "ناموفق"

    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="payments")
    order = models.ForeignKey(
        AdvertisingOrder,
        on_delete=models.CASCADE,
        related_name="payments",
        null=True,
        blank=True,
    )
    amount_irr = models.BigIntegerField()
    gateway = models.CharField(max_length=32, default="fake")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CREATED)
    provider_reference = models.CharField(max_length=128, blank=True)
    provider_amount_irr = models.BigIntegerField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=128, unique=True)

    verification_token = models.UUIDField(null=True, blank=True)
    verification_claimed_at = models.DateTimeField(null=True, blank=True)
    recovery_attempts = models.PositiveSmallIntegerField(default=0)
    recovery_next_at = models.DateTimeField(null=True, blank=True)
    recovery_reason = models.CharField(max_length=40, blank=True, default="")

    reference_guard = models.GeneratedField(expression=models.Case(models.When(~models.Q(provider_reference=""), then=models.F("provider_reference")), default=models.Value(None), output_field=models.CharField(max_length=128)), output_field=models.CharField(max_length=128), db_persist=True, null=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["gateway", "reference_guard"], name="uq_payment_reference_guard")]
        indexes = [models.Index(fields=["gateway", "status", "recovery_next_at"], name="payment_recovery_due_idx")]


class PaymentVerification(UUIDModel, TimeStampedModel):
    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="verifications")
    success = models.BooleanField()
    raw_payload = models.JSONField(default=dict)


class Invoice(TenantOwnedModel):
    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="invoices")
    payment = models.ForeignKey(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices")
    order = models.ForeignKey(AdvertisingOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices")
    invoice_number = models.CharField(max_length=32, unique=True)
    amount_irr = models.BigIntegerField()
    description = models.CharField(max_length=255, blank=True)
    meta = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]


class RefundRequest(TenantOwnedModel):
    class Status(models.TextChoices):
        OPEN = "open", "باز"
        REVIEW = "review", "بررسی"
        APPROVED = "approved", "تأیید"
        REJECTED = "rejected", "رد"
        PAID = "paid", "پرداخت‌شده"

    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="refund_requests")
    order = models.ForeignKey(AdvertisingOrder, on_delete=models.CASCADE, related_name="refund_requests")
    amount_irr = models.BigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    reason = models.TextField(blank=True)


class AccountFundingTransfer(UUIDModel, TimeStampedModel):
    """Idempotent funding receipt for platform-managed customer child accounts."""

    class Status(models.TextChoices):
        EXECUTING = "executing", "در حال انتقال"
        COMPLETED = "completed", "تأییدشده"
        UNCERTAIN = "uncertain", "نیازمند تطبیق"
        FAILED = "failed", "ناموفق"

    class Direction(models.TextChoices):
        MAIN_TO_RELATED = "main_to_related", "از حساب مرکزی به حساب مرتبط"
        RELATED_TO_MAIN = "related_to_main", "از حساب مرتبط به حساب مرکزی"

    order = models.OneToOneField(
        AdvertisingOrder,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="account_funding_transfer",
    )
    operation = models.OneToOneField(
        "campaigns.RemoteAdOperation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="account_funding_transfer",
    )
    direction = models.CharField(
        max_length=24,
        choices=Direction.choices,
        default=Direction.MAIN_TO_RELATED,
    )
    connection = models.ForeignKey(
        "telegram_ads.TelegramAdsConnection",
        on_delete=models.PROTECT,
        related_name="funding_transfers",
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.EXECUTING)
    amount = models.DecimalField(max_digits=24, decimal_places=9)
    currency = models.CharField(max_length=8)
    idempotency_key = models.CharField(max_length=128, unique=True)
    transaction_id = models.CharField(max_length=256, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    error_code = models.CharField(max_length=120, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    reconcile_attempts = models.PositiveSmallIntegerField(default=0)
    reconcile_next_at = models.DateTimeField(null=True, blank=True)
    reconcile_reason = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status","reconcile_next_at"], name="funding_reconcile_due_idx")]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(order__isnull=False, operation__isnull=True)
                    | models.Q(order__isnull=True, operation__isnull=False)
                ),
                name="account_funding_transfer_has_one_source",
            ),
        ]
