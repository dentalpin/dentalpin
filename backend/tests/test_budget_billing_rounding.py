"""Quote and invoice rounding agree on half-cent values using ROUND_HALF_UP (#1029).

``budget.pricing`` previously used Decimal's default ``ROUND_HALF_EVEN``,
while Postgres ``NUMERIC(10,2)`` (and billing) rounds half away from zero.
At 21% VAT, unit prices like 10.50, 12.50, 50.50, and 250.50 produced a
quote 0.01 lower than the invoice built from it, leaving a fully paid quote
with 0.01 due on the invoice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.billing.models import InvoiceItem
from app.modules.billing.service import InvoiceService
from app.modules.budget.models import Budget, BudgetItem
from app.modules.budget.pricing import net_line_total
from app.modules.budget.service import BudgetItemService, BudgetService
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.patients.models import Patient


@dataclass
class _StubLine:
    line_subtotal: Decimal
    line_discount: Decimal
    line_total: Decimal
    vat_rate: float


@pytest.mark.parametrize(
    ("unit_price", "expected_total"),
    [
        (Decimal("10.50"), Decimal("12.71")),
        (Decimal("12.50"), Decimal("15.13")),
        (Decimal("50.50"), Decimal("61.11")),
        (Decimal("250.50"), Decimal("303.11")),
    ],
)
def test_net_line_total_rounds_half_up(unit_price: Decimal, expected_total: Decimal):
    """Half-cent VAT amounts round half up, matching Postgres NUMERIC(10,2) and billing."""
    line = _StubLine(
        line_subtotal=unit_price,
        line_discount=Decimal("0.00"),
        line_total=expected_total,
        vat_rate=21.0,
    )
    assert net_line_total(line, Decimal("0.00")) == expected_total


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("unit_price", "expected_total"),
    [
        (Decimal("10.50"), Decimal("12.71")),
        (Decimal("12.50"), Decimal("15.13")),
        (Decimal("50.50"), Decimal("61.11")),
        (Decimal("250.50"), Decimal("303.11")),
    ],
)
async def test_invoice_item_calculate_totals_rounds_half_up(
    unit_price: Decimal, expected_total: Decimal
):
    """InvoiceService.calculate_item_totals quantizes to cents with ROUND_HALF_UP in Python."""
    item = InvoiceItem(
        unit_price=unit_price,
        quantity=1,
        vat_rate=21.0,
    )
    await InvoiceService.calculate_item_totals(item)
    assert item.line_total == expected_total
    assert item.line_tax == expected_total - unit_price


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("unit_price", "expected_total"),
    [
        (Decimal("10.50"), Decimal("12.71")),
        (Decimal("12.50"), Decimal("15.13")),
        (Decimal("50.50"), Decimal("61.11")),
        (Decimal("250.50"), Decimal("303.11")),
    ],
)
async def test_quote_and_invoice_from_budget_agree_on_half_cents(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    unit_price: Decimal,
    expected_total: Decimal,
):
    """A quote and the invoice created from it land on the exact same cent."""
    user = User(
        email=f"billing-{uuid4().hex[:8]}@test.clinic",
        password_hash="x",
        first_name="Test",
        last_name="Admin",
    )
    db_session.add(user)
    await db_session.flush()

    cat = TreatmentCategory(
        clinic_id=test_clinic.id,
        key=f"cat-{uuid4().hex[:8]}",
        names={"en": "General", "es": "General"},
    )
    db_session.add(cat)
    await db_session.flush()

    catalog_item = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=cat.id,
        internal_code=f"T-{uuid4().hex[:6]}",
        names={"en": "Checkup", "es": "Revisión"},
        default_price=unit_price,
    )
    db_session.add(catalog_item)
    await db_session.flush()

    budget = Budget(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        created_by=user.id,
        budget_number=f"PRES-2026-{uuid4().hex[:6]}",
        version=1,
        status="accepted",
        valid_from=date(2026, 3, 1),
    )
    db_session.add(budget)
    await db_session.flush()

    b_item = BudgetItem(
        clinic_id=test_clinic.id,
        budget_id=budget.id,
        catalog_item_id=catalog_item.id,
        unit_price=unit_price,
        quantity=1,
        vat_rate=21.0,
    )
    BudgetItemService._calculate_line_totals(b_item)
    db_session.add(b_item)
    await db_session.flush()
    await BudgetService._recalculate_totals(db_session, budget)
    await db_session.commit()

    invoice = await InvoiceService.create_from_budget(
        db_session,
        clinic_id=test_clinic.id,
        created_by=user.id,
        budget_id=budget.id,
        items=[{"budget_item_id": b_item.id, "quantity": 1}],
    )
    await db_session.commit()

    assert budget.total == expected_total
    assert invoice.total == expected_total
    assert budget.total == invoice.total
