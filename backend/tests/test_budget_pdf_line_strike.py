"""The quote PDF strikes a line total only when the global discount lowers it.

``line_total`` is already after the line's own discount, so a line-only
discount must not print the same amount struck through and again next to it.
Same rule as the budget page and the public quote page
(``net_line_total < line_total``).
"""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace as N

from app.modules.budget.pdf import BudgetPDFService


def _item(line_discount: str, line_total: str):
    return N(
        catalog_item=N(names={"en": "Crown"}),
        tooth_number=16,
        surfaces=None,
        notes=None,
        quantity=1,
        unit_price=Decimal("500.00"),
        line_subtotal=Decimal("500.00"),
        line_discount=Decimal(line_discount),
        line_total=Decimal(line_total),
        vat_rate=Decimal("0"),
    )


def _render(items, global_type=None, global_value=None) -> str:
    budget = N(
        budget_number="PDF-STRIKE-001",
        version=1,
        status="sent",
        created_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
        valid_from=date(2026, 10, 1),
        valid_until=date(2026, 12, 31),
        global_discount_type=global_type,
        global_discount_value=global_value,
        items=items,
        patient=N(first_name="Test", last_name="Patient"),
        assigned_professional=None,
        subtotal=Decimal("500.00"),
        total=Decimal("400.00"),
        total_tax=Decimal("0"),
        total_discount=Decimal("100.00"),
        patient_notes=None,
    )
    clinic = N(
        name="Test clinic",
        timezone="Europe/Madrid",
        currency="EUR",
        address=None,
        phone=None,
        email=None,
    )
    return BudgetPDFService._generate_html(budget, clinic, is_preview=False, locale="en")


def _total_cell(html: str) -> str:
    return re.search(r'<td class="total">(.*?)</td>', html, re.S).group(1)


def test_line_only_discount_is_not_struck_through():
    cell = _total_cell(_render([_item("100.00", "400.00")]))
    assert "<s>" not in cell, cell
    assert "400.00" in cell


def test_global_discount_strikes_line_total():
    cell = _total_cell(
        _render([_item("100.00", "400.00")], global_type="percentage", global_value=Decimal("10"))
    )
    assert re.search(r"<s>[^<]*400\.00[^<]*</s>", cell), cell
    assert "360.00" in cell
