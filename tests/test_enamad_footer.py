"""The official seal must remain intact in the public footer."""
import pytest
from django.urls import reverse


@pytest.mark.django_db
@pytest.mark.parametrize("route", ["home", "features", "pricing", "contact"])
def test_official_enamad_seal_in_public_footer(client, route):
    response = client.get(reverse("public:" + route))
    assert response.status_code == 200
    html = response.content.decode()
    footer = html.split('<footer class="site-footer', 1)[1].split("</footer>", 1)[0]
    seal = "<a referrerpolicy='origin' target='_blank' href='https://trustseal.enamad.ir/?id=9073323&Code=f4loHwnrojlceUFCP2NoDIDzCzvwR7Xo'><img referrerpolicy='origin' src='https://trustseal.enamad.ir/logo.aspx?id=9073323&Code=f4loHwnrojlceUFCP2NoDIDzCzvwR7Xo' alt='' style='cursor:pointer' code='f4loHwnrojlceUFCP2NoDIDzCzvwR7Xo'></a>"
    assert footer.count(seal) == 1
    assert 'id="ga-footer-trust-title"' in footer
    assert html.count(seal) == 1
    assert 'class="footer-col ga-footer-trust"' in footer
    assert "استعلام اعتبار اینماد" in footer
