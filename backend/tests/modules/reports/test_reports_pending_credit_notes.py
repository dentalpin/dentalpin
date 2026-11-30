"""Billing summary ``total_pending`` agrees with the aging buckets (#1312).

An issued credit note stays ``issued`` with a negative total. Summing every
issued/partial ``balance_due`` let the note of a paid invoice cancel another
invoice that is still unpaid, so ``/reports/billing`` showed nothing pending
while the aging card on the same page showed the debt.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.core.utils.dates import clinic_today_for
from app.modules.billing.models import Invoice, InvoicePayment
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment
from app.modules.reports.services import BillingReportService, FinancialReportService


async def _staff_id(db: AsyncSession):
    user = User(
        email=f"pending-{uuid4().hex[:8]}@test.clinic",
        password_hash="not-a-real-hash",
        first_name="Pending",
        last_name="Staff",
    )
    db.add(user)
    await db.commit()
    return user.id


async def _invoice(
    db: AsyncSession, clinic_id, patient_id, user_id, *, total: str, status: str = "issued", **kw
) -> Invoice:
    row = Invoice(
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=user_id,
        issued_by=user_id,
        status=status,
        total=Decimal(total),
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
        **kw,
    )
    db.add(row)
    await db.commit()
    return row


async def _pay(db: AsyncSession, clinic_id, patient_id, user_id, invoice: Invoice, amount: str):
    payment = Payment(
        clinic_id=clinic_id,
        patient_id=patient_id,
        amount=Decimal(amount),
        currency="EUR",
        method="card",
        payment_date=date.today(),
        recorded_by=user_id,
    )
    db.add(payment)
    await db.flush()
    db.add(
        InvoicePayment(
            clinic_id=clinic_id,
            invoice_id=invoice.id,
            payment_id=payment.id,
            amount=Decimal(amount),
            created_by=user_id,
        )
    )
    await db.commit()


async def _pending_and_aging(db: AsyncSession, clinic_id) -> tuple[Decimal, Decimal]:
    today = await clinic_today_for(db, clinic_id)
    summary = await BillingReportService.get_summary(db, clinic_id, today, today)
    buckets = await FinancialReportService.aging_buckets(db, clinic_id)
    return summary["total_pending"], sum((b["total"] for b in buckets), Decimal("0"))


@pytest.mark.asyncio
async def test_credit_note_on_a_paid_invoice_does_not_hide_an_unpaid_one(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    """The issue's measurement: 200 unpaid + 200 paid then credited -200."""
    clinic_id, patient_id = test_clinic.id, test_patient.id
    user_id = await _staff_id(db_session)
    await _invoice(db_session, clinic_id, patient_id, user_id, total="200")
    paid = await _invoice(db_session, clinic_id, patient_id, user_id, total="200", status="paid")
    await _pay(db_session, clinic_id, patient_id, user_id, paid, "200")
    await _invoice(
        db_session, clinic_id, patient_id, user_id, total="-200", credit_note_for_id=paid.id
    )

    pending, aging = await _pending_and_aging(db_session, clinic_id)
    assert pending == Decimal("200.00")
    assert pending == aging


@pytest.mark.asyncio
async def test_pending_nets_credit_notes_per_invoice_like_aging(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    """Each invoice is netted with its own credit notes, never with others'.

    - 100 unpaid, fully credited: nothing owed.
    - 100 unpaid, credited -40 (plus a draft -30 that doesn't count): 60.
    - 100 with 70 paid, then credited -40: paid past its net, counts 0, not -10.
    """
    clinic_id, patient_id = test_clinic.id, test_patient.id
    user_id = await _staff_id(db_session)
    full = await _invoice(db_session, clinic_id, patient_id, user_id, total="100")
    await _invoice(
        db_session, clinic_id, patient_id, user_id, total="-100", credit_note_for_id=full.id
    )
    part = await _invoice(db_session, clinic_id, patient_id, user_id, total="100")
    await _invoice(
        db_session, clinic_id, patient_id, user_id, total="-40", credit_note_for_id=part.id
    )
    await _invoice(
        db_session,
        clinic_id,
        patient_id,
        user_id,
        total="-30",
        status="draft",
        credit_note_for_id=part.id,
    )
    over = await _invoice(db_session, clinic_id, patient_id, user_id, total="100", status="partial")
    await _pay(db_session, clinic_id, patient_id, user_id, over, "70")
    await _invoice(
        db_session, clinic_id, patient_id, user_id, total="-40", credit_note_for_id=over.id
    )

    pending, aging = await _pending_and_aging(db_session, clinic_id)
    assert pending == Decimal("60.00")
    assert aging == Decimal("120")  # aging is invoice axis: 60 + (100 - 40)
