"""The overdue list carries server-side totals past its row cap (#1501).

``GET /reports/billing/overdue`` returns at most ``limit`` rows (200 by
default), oldest due date first. The home Overdue tile counted those rows
and summed their ``balance_due``, so a clinic with more than 200 overdue
invoices saw 200 and a balance short by every invoice past the cap. The
response now carries ``total`` and ``total_balance_due`` over every overdue
invoice, whatever the limit.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.billing.models import Invoice, InvoicePayment
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment


@pytest.mark.asyncio
async def test_overdue_totals_cover_rows_past_the_limit(
    client: AsyncClient,
    db_session: AsyncSession,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    test_patient: Patient,
):
    user = User(
        email=f"u-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="A", last_name="B"
    )
    db_session.add(user)
    await db_session.flush()
    today = date.today()
    invoices = [
        Invoice(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            created_by=user.id,
            issued_by=user.id,
            invoice_number=f"FAC-2026-{days:04d}",
            status="issued" if days != 10 else "partial",
            total=Decimal("100.00"),
            issue_date=today - timedelta(days=days + 30),
            due_date=today - timedelta(days=days),
        )
        for days in (30, 20, 10)
    ]
    db_session.add_all(invoices)
    # The most recently overdue invoice (cut off by limit=2) is part paid.
    payment = Payment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        amount=Decimal("40.00"),
        currency="EUR",
        method="cash",
        payment_date=today,
        recorded_by=user.id,
    )
    db_session.add(payment)
    await db_session.flush()
    db_session.add(
        InvoicePayment(
            clinic_id=test_clinic.id,
            invoice_id=invoices[2].id,
            payment_id=payment.id,
            amount=Decimal("40.00"),
            created_by=user.id,
        )
    )
    await db_session.commit()

    r = await client.get(
        "/api/v1/reports/billing/overdue",
        params={"limit": 2},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()

    # The rows stay capped, oldest due date first.
    assert [row["id"] for row in body["data"]] == [str(invoices[0].id), str(invoices[1].id)]
    # The totals count every overdue invoice, the cut-off one included.
    assert body["total"] == 3
    assert Decimal(str(body["total_balance_due"])) == Decimal("260.00")
