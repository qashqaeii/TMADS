from django.db import models

from apps.accounts.models import CustomerProfile, User
from apps.core.models import UUIDModel, TimeStampedModel


class SupportTicket(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        OPEN = "open", "باز"
        IN_PROGRESS = "in_progress", "در حال پیگیری"
        RESOLVED = "resolved", "حل‌شده"
        CLOSED = "closed", "بسته"

    class Priority(models.TextChoices):
        LOW = "low", "کم"
        NORMAL = "normal", "معمولی"
        HIGH = "high", "بالا"

    class Category(models.TextChoices):
        GENERAL = "general", "عمومی"
        PAYMENT = "payment", "پرداخت و شارژ"
        WALLET = "wallet", "کیف پول و اعتبار"
        CAMPAIGN = "campaign", "وضعیت کمپین"
        REJECTION = "rejection", "رد تبلیغ"
        REFUND = "refund", "لغو و بازپرداخت"
        ACCOUNT = "account", "حساب تلگرام"
        SETTINGS = "settings", "مدیریت تبلیغ"

    customer = models.ForeignKey(CustomerProfile, on_delete=models.CASCADE, related_name="tickets")
    subject = models.CharField(max_length=120)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    priority = models.CharField(max_length=16, choices=Priority.choices, default=Priority.NORMAL)
    related_campaign_id = models.UUIDField(null=True, blank=True)
    related_order_id = models.UUIDField(null=True, blank=True)
    related_payment_id = models.UUIDField(null=True, blank=True)
    category = models.CharField(max_length=16, choices=Category.choices, default=Category.GENERAL)
    triage_reason = models.CharField(max_length=48, blank=True, default="")
    request_key = models.UUIDField(null=True, blank=True)
    request_digest = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["customer","request_key"], name="uq_support_customer_request")]
        indexes = [models.Index(fields=["status","category"],name="support_status_category_idx")]


class SupportMessage(UUIDModel, TimeStampedModel):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    body = models.TextField()
    is_staff = models.BooleanField(default=False)
