"""A ``reset_yearly`` series restarts at 1 each year without colliding (#689).

``bil_0005`` made ``(series_id, sequential_number)`` unique over the
series' lifetime while ``generate_number`` reset the counter every
January, so the first invoice of a new year raised ``IntegrityError``
(a 500). Nothing tested the reset, and no test crossed a year boundary.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.billing.models import Invoice, InvoiceItem, InvoiceSeries
from app.modules.billing.service import InvoiceSeriesService, InvoiceService
from app.modules.billing.workflow import InvoiceWorkflowService
from app.modules.patients.models import Patient
from app.modules.reports.services.billing import BillingReportService


async def _user_id(db: AsyncSession):
    return (await db.execute(select(User))).scalars().first().id


async def _patient(db: AsyncSession, clinic: Clinic) -> Patient:
    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Ana",
        last_name="Pérez",
        national_id="12345678Z",
        national_id_type="dni",
    )
    db.add(patient)
    await db.flush()
    return patient


async def _series(db: AsyncSession, clinic: Clinic, **fields) -> InvoiceSeries:
    series = InvoiceSeries(
        id=uuid4(),
        clinic_id=clinic.id,
        prefix="FAC",
        series_type="invoice",
        is_default=True,
        **fields,
    )
    db.add(series)
    await db.flush()
    return series


async def _issue(db: AsyncSession, clinic: Clinic, patient: Patient, today: date) -> Invoice:
    user_id = await _user_id(db)
    draft = Invoice(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        status="draft",
        subtotal=Decimal("60.00"),
        total=Decimal("60.00"),
        created_by=user_id,
    )
    db.add(draft)
    await db.flush()
    db.add(
        InvoiceItem(
            id=uuid4(),
            clinic_id=clinic.id,
            invoice_id=draft.id,
            description="Limpieza",
            unit_price=Decimal("60.00"),
            quantity=1,
            vat_rate=0.0,
            line_subtotal=Decimal("60.00"),
            line_tax=Decimal("0.00"),
            line_total=Decimal("60.00"),
            display_order=0,
        )
    )
    await db.commit()
    inv = await InvoiceService.get_invoice(
        db, clinic.id, draft.id, include_items=True, include_payments=False
    )
    issued = await InvoiceWorkflowService.issue_invoice(db, inv, user_id, today=today)
    await db.commit()
    return issued


@pytest.mark.asyncio
async def test_first_invoice_of_a_new_year_restarts_at_one(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await _patient(db_session, test_clinic)
    await _series(db_session, test_clinic, last_reset_year=2026)

    dec = await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    jan = await _issue(db_session, test_clinic, patient, date(2027, 1, 1))

    assert (dec.invoice_number, dec.sequential_number, dec.fiscal_year) == (
        "FAC-2026-0001",
        1,
        2026,
    )
    assert (jan.invoice_number, jan.sequential_number, jan.fiscal_year) == (
        "FAC-2027-0001",
        1,
        2027,
    )


@pytest.mark.asyncio
async def test_a_series_without_yearly_reset_keeps_counting(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await _patient(db_session, test_clinic)
    await _series(db_session, test_clinic, reset_yearly=False, last_reset_year=2026)

    await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    jan = await _issue(db_session, test_clinic, patient, date(2027, 1, 1))

    assert (jan.invoice_number, jan.sequential_number, jan.fiscal_year) == (
        "FAC-2027-0002",
        2,
        2027,
    )


@pytest.mark.asyncio
async def test_the_sequential_is_still_unique_within_a_year(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic)
    user_id = await _user_id(db_session)

    def issued(number: str, year: int) -> Invoice:
        return Invoice(
            id=uuid4(),
            clinic_id=test_clinic.id,
            patient_id=patient.id,
            invoice_number=number,
            series_id=series.id,
            sequential_number=7,
            fiscal_year=year,
            status="issued",
            issue_date=date(year, 6, 1),
            subtotal=Decimal("10"),
            total=Decimal("10"),
            created_by=user_id,
        )

    db_session.add_all([issued("FAC-2026-0007", 2026), issued("FAC-2027-0007", 2027)])
    await db_session.flush()

    db_session.add(issued("FAC-2027-9999", 2027))
    with pytest.raises(IntegrityError):
        await db_session.flush()


@pytest.mark.asyncio
async def test_counter_reset_compares_against_this_year_only(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic, last_reset_year=2026)
    for _ in range(3):
        await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    await _issue(db_session, test_clinic, patient, date(2027, 1, 2))
    await db_session.refresh(series)

    # Last year's 3 no longer competes with this year's 1.
    await InvoiceSeriesService.reset_series_counter(
        db_session, series, 2, changed_by=await _user_id(db_session)
    )
    assert series.current_number == 2

    with pytest.raises(ValueError, match="greater than 1"):
        await InvoiceSeriesService.reset_series_counter(
            db_session, series, 1, changed_by=await _user_id(db_session)
        )


@pytest.mark.asyncio
async def test_numbering_gaps_are_grouped_by_fiscal_year(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """All three drafts are created today; only the fiscal year tells the
    two counters apart. Grouping by ``created_at`` let 2027's #2 hide
    2026's missing #2."""
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic)
    user_id = await _user_id(db_session)
    for year, seq in ((2026, 1), (2026, 3), (2027, 2)):
        db_session.add(
            Invoice(
                id=uuid4(),
                clinic_id=test_clinic.id,
                patient_id=patient.id,
                invoice_number=f"FAC-{year}-{seq:04d}",
                series_id=series.id,
                sequential_number=seq,
                fiscal_year=year,
                status="issued",
                issue_date=date(year, 6, 1),
                subtotal=Decimal("10"),
                total=Decimal("10"),
                created_by=user_id,
            )
        )
    await db_session.flush()

    gaps = await BillingReportService.get_numbering_gaps(db_session, test_clinic.id)

    by_year = {g["year"]: g for g in gaps if g["series_prefix"] == "FAC"}
    assert set(by_year) == {2026, 2027}
    assert by_year[2026]["missing_numbers"] == [2]
    assert by_year[2027]["missing_numbers"] == [1]


@pytest.mark.asyncio
async def test_turning_yearly_reset_on_mid_year_carries_the_counter_on(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """#1184: a continuous series' ``last_reset_year`` is its creation year,
    so switching ``reset_yearly`` on in a later year made the next
    ``generate_number`` restart at 1 mid-year (FAC-2027-0001 after
    FAC-2027-0003), and the one after collided with FAC-2027-0002."""
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic, reset_yearly=False, last_reset_year=2026)
    await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    await _issue(db_session, test_clinic, patient, date(2027, 1, 2))
    await _issue(db_session, test_clinic, patient, date(2027, 1, 3))
    await db_session.refresh(series)

    await InvoiceSeriesService.update_series(
        db_session, series, {"reset_yearly": True}, today=date(2027, 3, 1)
    )
    await db_session.commit()

    nxt = await _issue(db_session, test_clinic, patient, date(2027, 3, 1))
    assert (nxt.invoice_number, nxt.fiscal_year) == ("FAC-2027-0004", 2027)
    after = await _issue(db_session, test_clinic, patient, date(2027, 3, 2))
    assert after.invoice_number == "FAC-2027-0005"

    # From next January the series resets like any yearly one.
    jan = await _issue(db_session, test_clinic, patient, date(2028, 1, 1))
    assert (jan.invoice_number, jan.sequential_number, jan.fiscal_year) == (
        "FAC-2028-0001",
        1,
        2028,
    )


@pytest.mark.asyncio
async def test_saving_an_already_yearly_series_keeps_its_pending_reset(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """Only the off→on switch moves ``last_reset_year``: re-saving a yearly
    series before its first invoice of the year must not cancel the reset."""
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic, last_reset_year=2026)
    await _issue(db_session, test_clinic, patient, date(2026, 12, 30))
    await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    await db_session.refresh(series)

    await InvoiceSeriesService.update_series(
        db_session, series, {"reset_yearly": True}, today=date(2027, 1, 1)
    )
    await db_session.commit()

    jan = await _issue(db_session, test_clinic, patient, date(2027, 1, 1))
    assert jan.invoice_number == "FAC-2027-0001"


@pytest.mark.asyncio
async def test_turning_yearly_reset_off_keeps_counting(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await _patient(db_session, test_clinic)
    series = await _series(db_session, test_clinic, last_reset_year=2026)
    await _issue(db_session, test_clinic, patient, date(2026, 12, 31))
    await _issue(db_session, test_clinic, patient, date(2027, 1, 2))
    await db_session.refresh(series)

    await InvoiceSeriesService.update_series(
        db_session, series, {"reset_yearly": False}, today=date(2027, 1, 3)
    )
    await db_session.commit()

    jan = await _issue(db_session, test_clinic, patient, date(2027, 1, 3))
    nxt_year = await _issue(db_session, test_clinic, patient, date(2028, 1, 1))
    assert jan.invoice_number == "FAC-2027-0002"
    assert (nxt_year.invoice_number, nxt_year.fiscal_year) == ("FAC-2028-0003", 2028)


async def _issue_with_date(
    db: AsyncSession,
    clinic: Clinic,
    patient: Patient,
    *,
    today: date,
    issue_date: date | None = None,
) -> Invoice:
    user_id = await _user_id(db)
    draft = Invoice(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        status="draft",
        subtotal=Decimal("60.00"),
        total=Decimal("60.00"),
        created_by=user_id,
    )
    db.add(draft)
    await db.flush()
    db.add(
        InvoiceItem(
            id=uuid4(),
            clinic_id=clinic.id,
            invoice_id=draft.id,
            description="Limpieza",
            unit_price=Decimal("60.00"),
            quantity=1,
            vat_rate=0.0,
            line_subtotal=Decimal("60.00"),
            line_tax=Decimal("0.00"),
            line_total=Decimal("60.00"),
            display_order=0,
        )
    )
    await db.commit()
    inv = await InvoiceService.get_invoice(
        db, clinic.id, draft.id, include_items=True, include_payments=False
    )
    issued = await InvoiceWorkflowService.issue_invoice(
        db, inv, user_id, issue_date=issue_date, today=today
    )
    await db.commit()
    return issued


@pytest.mark.asyncio
async def test_backdating_into_a_closed_fiscal_year_is_refused(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """Part 2 of #689: once a reset_yearly series has moved into 2026,
    issuing an invoice backdated into 2025 must be refused rather than
    stamping a 2026 number onto a 2025 issue_date."""
    from app.modules.billing.workflow import InvoiceWorkflowError

    patient = await _patient(db_session, test_clinic)
    await _series(db_session, test_clinic, last_reset_year=2025)

    # First invoice in 2026 rolls the series over to 2026.
    jan = await _issue_with_date(db_session, test_clinic, patient, today=date(2026, 1, 5))
    assert (jan.invoice_number, jan.fiscal_year, jan.issue_date) == (
        "FAC-2026-0001",
        2026,
        date(2026, 1, 5),
    )

    # Backdating into 2025 after 2026 has started must fail cleanly.
    with pytest.raises(InvoiceWorkflowError, match="2025"):
        await _issue_with_date(
            db_session,
            test_clinic,
            patient,
            today=date(2026, 1, 6),
            issue_date=date(2025, 12, 31),
        )


@pytest.mark.asyncio
async def test_future_fiscal_year_is_refused_and_does_not_lock_the_series(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """A mistyped year must not roll the series over: every invoice dated
    today would be refused as backdated from then on."""
    from app.modules.billing.workflow import InvoiceWorkflowError

    patient = await _patient(db_session, test_clinic)
    await _series(db_session, test_clinic, last_reset_year=2026)
    today = date(2026, 6, 1)
    with pytest.raises(InvoiceWorkflowError, match="future"):
        await _issue_with_date(
            db_session, test_clinic, patient, today=today, issue_date=date(2027, 1, 10)
        )
    issued = await _issue_with_date(db_session, test_clinic, patient, today=today)
    assert issued.fiscal_year == 2026


@pytest.mark.asyncio
async def test_backdating_into_unclosed_prior_year_uses_issue_date_year(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """Closing the previous year's books in early January before any
    new-year invoice is issued draws from the still-open prior year so
    invoice_number, fiscal_year and issue_date agree."""
    patient = await _patient(db_session, test_clinic)
    await _series(db_session, test_clinic, last_reset_year=2025)

    dec_1 = await _issue_with_date(db_session, test_clinic, patient, today=date(2025, 12, 30))
    assert dec_1.invoice_number == "FAC-2025-0001"

    # Early January 2026, still closing 2025 before issuing any 2026 invoice.
    dec_2 = await _issue_with_date(
        db_session,
        test_clinic,
        patient,
        today=date(2026, 1, 2),
        issue_date=date(2025, 12, 31),
    )
    assert (dec_2.invoice_number, dec_2.sequential_number, dec_2.fiscal_year, dec_2.issue_date) == (
        "FAC-2025-0002",
        2,
        2025,
        date(2025, 12, 31),
    )

    # First 2026 invoice now resets cleanly to 1.
    jan_1 = await _issue_with_date(db_session, test_clinic, patient, today=date(2026, 1, 3))
    assert (jan_1.invoice_number, jan_1.sequential_number, jan_1.fiscal_year, jan_1.issue_date) == (
        "FAC-2026-0001",
        1,
        2026,
        date(2026, 1, 3),
    )
