""" "Top treatments" sums each line after the quote's global discount (#1638).

``get_by_treatment`` summed ``BudgetItem.line_total``, the line before the
quote's global discount, so the column was higher than the quotes it came
from and did not match the summary card on the same page. The figure the
quote charges per line is ``budget.pricing.net_line_total``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.core.utils.dates import clinic_today_for
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.patients.models import Patient
from app.modules.reports.services.budget import BudgetReportService


def _line(clinic_id, budget_id, catalog_id, order, price, qty, vat_rate) -> BudgetItem:
    subtotal = Decimal(price) * qty
    tax = (subtotal * Decimal(str(vat_rate)) / 100).quantize(Decimal("0.01"))
    return BudgetItem(
        clinic_id=clinic_id,
        budget_id=budget_id,
        catalog_item_id=catalog_id,
        display_order=order,
        unit_price=Decimal(price),
        quantity=qty,
        vat_rate=vat_rate,
        line_subtotal=subtotal,
        line_discount=Decimal("0.00"),
        line_tax=tax,
        line_total=subtotal + tax,
    )


@pytest.mark.asyncio
async def test_top_treatments_sum_lines_after_the_global_discount(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    clinic_id = test_clinic.id
    user = User(
        email=f"u-{uuid4().hex[:8]}@test.com", password_hash="x", first_name="A", last_name="B"
    )
    category = TreatmentCategory(clinic_id=clinic_id, key=f"c-{uuid4().hex[:6]}", names={"es": "R"})
    db_session.add_all([user, category])
    await db_session.flush()
    whitening, cleaning = (
        TreatmentCatalogItem(
            clinic_id=clinic_id,
            category_id=category.id,
            internal_code=f"T-{uuid4().hex[:6]}",
            names={"es": name},
            default_price=Decimal("100.00"),
        )
        for name in ("Blanqueamiento", "Limpieza")
    )
    # 20 % off, and 30.00 off (absolute, spread by gross share and VAT).
    pct = Budget(
        clinic_id=clinic_id,
        patient_id=test_patient.id,
        budget_number=f"PRES-{uuid4().hex[:8]}",
        status="accepted",
        valid_from=date(2026, 1, 1),
        created_by=user.id,
        global_discount_type="percentage",
        global_discount_value=Decimal("20"),
        total=Decimal("233.60"),
    )
    absolute = Budget(
        clinic_id=clinic_id,
        patient_id=test_patient.id,
        budget_number=f"PRES-{uuid4().hex[:8]}",
        status="accepted",
        valid_from=date(2026, 1, 1),
        created_by=user.id,
        global_discount_type="absolute",
        global_discount_value=Decimal("30.00"),
        total=Decimal("141.00"),
    )
    db_session.add_all([whitening, cleaning, pct, absolute])
    await db_session.flush()
    db_session.add_all(
        [
            # 2 x 100 @ 21 % = 242.00 gross -> 193.60 after 20 %.
            _line(clinic_id, pct.id, whitening.id, 0, "100.00", 2, 21.0),
            # 50 @ 0 % -> 40.00 after 20 %.
            _line(clinic_id, pct.id, cleaning.id, 1, "50.00", 1, 0.0),
            # 121.00 + 50.00 gross; 30.00 off -> 99.78 + 41.22 = 141.00.
            _line(clinic_id, absolute.id, whitening.id, 0, "100.00", 1, 21.0),
            _line(clinic_id, absolute.id, cleaning.id, 1, "50.00", 1, 0.0),
        ]
    )
    await db_session.commit()

    today = await clinic_today_for(db_session, clinic_id)
    rows = await BudgetReportService.get_by_treatment(db_session, clinic_id, today, today)
    by_name = {row["treatment_name"]: row for row in rows}
    summary = await BudgetReportService.get_summary(db_session, clinic_id, today, today)

    assert by_name["Blanqueamiento"]["total_amount"] == Decimal("293.38")
    assert by_name["Limpieza"]["total_amount"] == Decimal("81.22")
    assert by_name["Blanqueamiento"]["occurrence_count"] == 2
    assert by_name["Blanqueamiento"]["total_quantity"] == 3
    assert sum(row["total_amount"] for row in rows) == summary["total_amount"]
