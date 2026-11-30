"""GramAds Prism: local, server-rendered SVG geometry with a three-role palette.

The only trusted markup is the checked-in SVG sprite. Unknown names deliberately
return an empty string so callers can retain the existing icon fallback.
"""
from functools import lru_cache
from pathlib import Path
import re

from django import template
from django.conf import settings
from django.utils.safestring import mark_safe

register = template.Library()

ALIASES = {
    "layout-dashboard": "dashboard",
    "layout-grid": "dashboard",
    "grid": "dashboard",
    "grid-2x2": "dashboard",
    "megaphone": "campaign",
    "campaigns": "campaign",
    "eye": "impressions",
    "mouse-pointer-click": "clicks",
    "mouse-pointer": "clicks",
    "percent": "ctr",
    "users": "audience",
    "users-round": "audience",
    "user": "profile",
    "user-round": "profile",
    "bell": "notifications",
    "bell-ring": "notifications",
    "file-text": "invoice",
    "file-chart-column": "report",
    "file-chart-line": "report",
    "credit-card": "payment",
    "rotate-ccw": "refund",
    "shield-check": "policy",
    "shield": "security",
    "building-2": "managed-account",
    "building": "managed-account",
    "briefcase": "ad-account",
    "briefcase-business": "ad-account",
    "link-2": "linked-account",
    "refresh-cw": "sync",
    "headphones": "support",
    "headset": "support",
    "messages-square": "support",
    "message-square": "inbox",
    "message-circle": "inbox",
    "chart-no-axes-combined": "trend",
    "trending-up": "trend",
    "chart-column": "bar-chart",
    "bar-chart-3": "bar-chart",
    "chart-bar": "bar-chart",
    "chart-pie": "pie-chart",
    "chart-line": "line-chart",
    "calendar-days": "schedule",
    "calendar-clock": "schedule",
    "clock": "pending",
    "zap": "automation",
    "settings-2": "settings",
    "sliders-horizontal": "settings",
    "list": "audit",
    "clipboard-list": "audit",
    "clipboard-check": "review",
    "badge-check": "ready",
    "repeat": "sync",
    "circle-dollar-sign": "cost",
    "coins": "budget",
    "banknote": "payment",
    "landmark": "bank",
    "receipt-text": "receipt",
    "arrow-left-right": "transactions",
    "arrow-right-left": "transactions",
    "wallet-cards": "wallet",
    "wallet-minimal": "wallet",
    "log-in": "conversion",
    "user-plus": "user-add",
    "user-cog": "role",
    "lock-keyhole": "lock",
    "key-round": "key",
    "smartphone": "devices",
    "monitor": "devices",
    "bot": "bots",
    "brain": "ai",
    "brain-circuit": "ai",
    "wand-sparkles": "magic-wand",
    "wand": "magic-wand",
    "sparkles": "sparkles",
    "target": "targeting",
    "send": "telegram",
    "send-horizontal": "telegram",
    "radio": "channels",
    "network": "team",
    "panels-top-left": "dashboard",
    "folder": "projects",
    "folders": "projects",
    "layers-3": "layers",
    "image-plus": "image",
    "file-image": "image",
    "file-video": "video",
    "clapperboard": "video",
    "book-open": "library",
    "book-marked": "library",
    "rocket": "launch",
    "scan-eye": "ad-preview",
    "scan-line": "pixel",
    "workflow": "automation",
    "server": "api",
    "database": "api",
    "ticket-check": "ticket",
    "file-down": "invoice-download",
    "file-spreadsheet": "export-report",
    "chart-spline": "trend",
    "chart-network": "analytics",
    "chart-no-axes-column": "bar-chart",
    "chart-no-axes-column-increasing": "bar-chart",
    "chart-column-increasing": "bar-chart",
    "circle-user-round": "profile",
    "hand-coins": "payment",
    "badge-dollar-sign": "cost",
    "circle-help": "info",
    "gem": "gram"
}
SIDEBAR_ALIASES = {
    "dashboard": "dashboard",
    "campaigns": "campaign",
    "account": "ad-account",
    "audience": "audience",
    "wallet": "wallet",
    "invoice": "invoice",
    "refund": "refund",
    "policy": "policy",
    "support": "support",
    "profile": "profile",
    "ops": "dashboard",
    "review": "review",
    "remote": "settings",
    "related": "team",
    "report": "report",
    "transfer": "transactions",
    "key": "key",
    "sms": "inbox",
    "api": "api",
    "release": "ready",
    "audit": "audit"
}
COMPACT = frozenset(["search","filter","sort","add","edit","more","sync","download","close","check","chevron-left","chevron-right","chevron-down","chevron-up","arrow-left","arrow-right","info","error","warning","success","pending","rejected","active","paused","completed","offline","online","loading","archived","visibility-off","expand","collapse","upload","trash","copy","duplicate","external-link","logout","ready","draft"])
_SYMBOL = re.compile(r'<symbol id="ga-([a-z0-9-]+)" viewBox="0 0 48 48">(.*?)</symbol>', re.DOTALL)


@lru_cache(maxsize=1)
def prism_symbols():
    path = Path(settings.BASE_DIR) / "static" / "img" / "icons" / "prism" / "sprite.svg"
    try:
        source = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    return dict(_SYMBOL.findall(source))


@register.simple_tag
def prism_body(name, context="workspace", size=""):
    """Resolve a semantic glyph, preserving compact controls and state colors."""
    if not isinstance(name, str):
        return ""
    key = SIDEBAR_ALIASES.get(name, name) if context == "sidebar" else ALIASES.get(name, name)
    if context != "sidebar" and (key in COMPACT or (size in ("btn", "xs") and key != "notifications")):
        return ""
    body = prism_symbols().get(key)
    return mark_safe(body) if body else ""
