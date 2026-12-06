from pathlib import Path
import re
import xml.etree.ElementTree as ET

from django.conf import settings
from django.template.loader import render_to_string

from apps.core.templatetags.gramads_prism import ALIASES, SIDEBAR_ALIASES, prism_body, prism_symbols


def test_prism_sprite_has_144_distinct_symbols_and_three_roles():
    path = Path(settings.BASE_DIR) / "static/img/icons/prism/sprite.svg"
    source = path.read_text(encoding="utf-8")
    root = ET.fromstring(source)
    ids = [node.attrib["id"] for node in root]
    assert len(ids) == len(set(ids)) == 144
    assert len(prism_symbols()) == 144
    assert set(re.findall(r"#[0-9A-Fa-f]{6}", source)) == {"#183854", "#176DB5", "#D5EBFA"}
    assert set(re.findall(r"--ga-prism-[a-z]+", source)) == {"--ga-prism-ink", "--ga-prism-blue", "--ga-prism-ice"}
    assert set(ALIASES.values()) <= set(prism_symbols())
    assert set(SIDEBAR_ALIASES.values()) <= set(prism_symbols())
    assert "<script" not in source and "javascript:" not in source


def test_semantic_icons_use_lucide_hosts_and_preserve_legacy_registry():
    assert prism_body("layout-dashboard")
    assert prism_body("campaigns", "sidebar")
    assert not prism_body("not-an-icon")
    assert not prism_body("close")
    assert not prism_body("warning")
    html = render_to_string("includes/lucide_icon.html", {"name": "wallet", "size": "kpi"})
    assert 'data-lucide-host="wallet"' in html
    assert 'data-lucide="wallet"' in html
    assert 'aria-hidden="true"' in html
    html = render_to_string("includes/lucide_icon.html", {"name": "x", "size": "btn"})
    assert 'data-lucide="x"' in html
    html = render_to_string("includes/gramads_workspace_icon.html", {"name": "eye", "size": "sm"})
    assert "ga-ws-icon--sm" in html
    assert 'data-lucide="eye"' in html
    html = render_to_string("includes/atlas_nav_glyph.html", {"glyph": "account"})
    assert 'data-atlas-nav-glyph="account"' in html
    assert 'data-lucide="briefcase-business"' in html
