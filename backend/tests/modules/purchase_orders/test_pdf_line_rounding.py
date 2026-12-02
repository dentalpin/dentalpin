"""The PDF total is the sum of the line amounts it prints (#1362).

Quantities are ``Numeric(12, 2)`` (ml, g), so ``unit_price * quantity`` can
carry more than two decimals. Each row printed the amount rounded while the
total summed the unrounded values: two lines of 1.5 × 3.33 printed 5.00 and
5.00 under a 9.99 total. Pure HTML builder: no DB, no WeasyPrint.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace as N
from uuid import uuid4

from app.modules.purchase_orders.pdf import PurchaseOrderPDFService


def _line(name: str, qty: str, price: str) -> dict:
    return {
        "item_name": name,
        "quantity_ordered": Decimal(qty),
        "quantity_received": Decimal("0"),
        "unit_price": Decimal(price),
    }


def _html(lines: list[dict]) -> str:
    response = {
        "id": uuid4(),
        "status": "sent",
        "supplier_name": "Acme",
        "lines": lines,
        "notes": None,
        "expected_date": date(2026, 12, 10),
        "created_at": datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
    }
    clinic = N(name="Clinic", phone=None, currency="EUR", timezone="Europe/Madrid")
    return PurchaseOrderPDFService._generate_html(response, clinic, "en")


def _grand_total(html: str) -> str:
    match = re.search(r'class="value grand-total">([^<]+)<', html)
    assert match
    return match.group(1)


def test_total_equals_the_sum_of_the_printed_rows() -> None:
    html = _html([_line("Gel A", "1.5", "3.33"), _line("Gel B", "1.5", "3.33")])
    assert html.count("€5.00") == 2
    assert _grand_total(html) == "€10.00"


def test_line_amount_rounds_half_up() -> None:
    # 0.5 × 9.97 = 4.985: half-up gives 4.99, banker's rounding 4.98.
    html = _html([_line("Resin", "0.5", "9.97"), _line("Resin", "0.5", "9.97")])
    assert html.count("€4.99") == 2
    assert "€4.98" not in html
    assert _grand_total(html) == "€9.98"
