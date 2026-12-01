"""The billing report's "Paid" card counts on the collection day.

``get_summary.total_paid`` filtered the imputation link's ``created_at``,
while ``get_by_payment_method`` on the same page filters
``Payment.payment_date``. A payment entered today with yesterday's date (a
card payment typed the next morning), or an advance swept into a new
invoice on the issue day, landed on a different day in each card (#1313).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.billing.models import Invoice, InvoicePayment
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment
from app.modules.reports.services.billing import BillingReportService

COLLECTION_DAY = date(2026, 1, 13)
IMPUTATION_DAY = date(2026, 1, 14)


@pytest.mark.asyncio
async def test_total_paid_counts_a_backdated_payment_on_its_collection_day(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    # ``payment_date`` is a date: the clinic's zone must not move it.
    test_clinic.timezone = "America/Mexico_City"
    user = User(
        email=f"u-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="A", last_name="B"
    )
    db_session.add(user)
    await db_session.flush()
    invoice = Invoice(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        created_by=user.id,
        issued_by=user.id,
        status="paid",
        total=Decimal("120.00"),
        issue_date=IMPUTATION_DAY,
    )
    payment = Payment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        amount=Decimal("120.00"),
        currency="MXN",
        method="card",
        payment_date=COLLECTION_DAY,
        recorded_by=user.id,
    )
    db_session.add_all([invoice, payment])
    await db_session.flush()
    db_session.add(
        InvoicePayment(
            clinic_id=test_clinic.id,
            invoice_id=invoice.id,
            payment_id=payment.id,
            amount=Decimal("120.00"),
            created_by=user.id,
            created_at=datetime(2026, 1, 14, 10, 0, tzinfo=UTC),
        )
    )
    await db_session.commit()

    collected = await BillingReportService.get_summary(
        db_session, test_clinic.id, COLLECTION_DAY, COLLECTION_DAY
    )
    assert Decimal(str(collected["total_paid"])) == Decimal("120.00")

    imputed = await BillingReportService.get_summary(
        db_session, test_clinic.id, IMPUTATION_DAY, IMPUTATION_DAY
    )
    assert Decimal(str(imputed["total_paid"])) == Decimal("0")

    # Both cards on /reports/billing agree on the day.
    methods = await BillingReportService.get_by_payment_method(
        db_session, test_clinic.id, COLLECTION_DAY, COLLECTION_DAY
    )
    assert [(row["payment_method"], Decimal(str(row["total_amount"]))) for row in methods] == [
        ("card", Decimal("120.00"))
    ]
    assert (
        await BillingReportService.get_by_payment_method(
            db_session, test_clinic.id, IMPUTATION_DAY, IMPUTATION_DAY
        )
        == []
    )
