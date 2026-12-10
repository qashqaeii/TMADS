from django.core.paginator import Paginator
from django.template.loader import render_to_string


def test_customer_pager_compiles_independently_and_preserves_filters():
    page = Paginator(list(range(30)), 25).page(1)
    html = render_to_string("operations/includes/customer_pager.html", {
        "page_obj": page, "query": "qa customer", "status": "active",
    })
    assert "page=2" in html
    assert "q=qa%20customer" in html
    assert "status=active" in html
    assert "۱" in html


def test_customer_pager_preserves_dossier_tab():
    page = Paginator(list(range(30)), 20).page(2)
    html = render_to_string("operations/includes/customer_pager.html", {
        "page_obj": page, "tab": "tickets",
    })
    assert "page=1" in html
    assert "tab=tickets" in html
