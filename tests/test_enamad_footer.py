"""The local seal links to the official live verification page."""
from html.parser import HTMLParser

import pytest
from django.templatetags.static import static
from django.contrib.staticfiles import finders
from django.urls import reverse


class SealParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.images = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.links.append(attrs)
        elif tag == "img":
            self.images.append(attrs)


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["home", "features", "pricing", "contact"])
def test_official_enamad_seal_in_public_footer(client, route):
    response = client.get(reverse("public:" + route))
    assert response.status_code == 200
    html = response.content.decode()
    footer = html.split('<footer class="site-footer', 1)[1].split("</footer>", 1)[0]
    assert 'id="ga-footer-trust-title"' in footer
    assert 'class="footer-col ga-footer-trust"' in footer
    assert "استعلام اعتبار اینماد" in footer
    assert finders.find("img/enamad.png")
    parser = SealParser()
    parser.feed(footer)
    url = "https://trustseal.enamad.ir/?id=9073323&Code=f4loHwnrojlceUFCP2NoDIDzCzvwR7Xo"
    links = [a for a in parser.links if a.get("href") == url]
    assert len(links) == 2
    assert all(a.get("referrerpolicy") == "origin" and a.get("target") == "_blank" for a in links)
    images = [img for img in parser.images if img.get("src") == static("img/enamad.png")]
    assert len(images) == 1
    assert images[0]["loading"] == "lazy"
    assert images[0]["alt"]
    assert "trustseal.enamad.ir/logo.aspx" not in html
