"""Credited invoice net balance, overdue exclusion, and payment guards (#1841, #1844).

An issued invoice with a live credit note keeps its fiscal ``status`` in the
database (both documents coexist), while its derived ``balance_due`` is netted
by live credit notes (``max(total - credited_total - net_paid, 0)``), fully
credited originals drop out of every overdue surface, and payments (direct,
on-account, and budget bridge) cannot collect past the net balance.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core.auth.dependencies import ClinicContext
from app.core.auth.models import Clinic, User
from app.core.utils.dates import clinic_today_for
from app.modules.billing.models import Invoice, InvoiceItem, InvoicePayment, InvoiceSeries
from app.modules.billing.router import apply_payment_to_invoice
from app.modules.billing.schemas import InvoicePaymentApply
from app.modules.billing.service import (
    InvoicePaymentService,
    compute_credited_totals,
    compute_paid_summary,
)
from app.modules.billing.workflow import InvoiceWorkflowService
from app.modules.notifications.handlers import NotificationHandlers
from app.modules.notifications.models import CommunicationMessage
from app.modules.patients.models import Patient
from app.modules.reports.services.billing import BillingReportService

from .test_apply_on_account import _pay_on_account
from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay, _user_id

B = "/api/v1/billing/invoices"
TODAY = date.today()


async def _ensure_credit_series(db: AsyncSession, clinic_id: UUID) -> None:
    existing = await db.scalar(
        select(InvoiceSeries.id).where(
            InvoiceSeries.clinic_id == clinic_id,
            InvoiceSeries.series_type == "credit_note",
            InvoiceSeries.is_default.is_(True),
        )
    )
    if existing is None:
        db.add(
            InvoiceSeries(
                id=uuid4(),
                clinic_id=clinic_id,
                prefix="RECT",
                series_type="credit_note",
                is_default=True,
                is_active=True,
            )
        )
        await db.commit()


async def _create_manual_issued_invoice(
    client: AsyncClient,
    headers: dict,
    db: AsyncSession,
    clinic: Clinic,
    patient: Patient,
    *,
    unit_price: str = "50.00",
    quantity: int = 1,
    due_date: date | None = None,
) -> dict:
    await _ensure_credit_series(db, clinic.id)
    user_id = await _user_id(db)
    existing_inv_series = await db.scalar(
        select(InvoiceSeries.id).where(
            InvoiceSeries.clinic_id == clinic.id,
            InvoiceSeries.series_type == "invoice",
            InvoiceSeries.is_default.is_(True),
        )
    )
    if existing_inv_series is None:
        db.add(
            InvoiceSeries(
                id=uuid4(),
                clinic_id=clinic.id,
                prefix="FAC",
                series_type="invoice",
                is_default=True,
                is_active=True,
            )
        )
    total = Decimal(unit_price) * quantity
    inv = Invoice(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        status="draft",
        billing_name="Paciente Sintetico",
        billing_tax_id="00000000T",
        subtotal=total,
        total=total,
        created_by=user_id,
    )
    db.add(inv)
    await db.flush()
    db.add(
        InvoiceItem(
            id=uuid4(),
            clinic_id=clinic.id,
            invoice_id=inv.id,
            description="Tratamiento sintetico",
            unit_price=Decimal(unit_price),
            quantity=quantity,
            vat_rate=0.0,
            line_subtotal=total,
            line_tax=Decimal("0.00"),
            line_total=total,
            display_order=0,
        )
    )
    await db.commit()

    r = await client.post(f"{B}/{inv.id}/issue", json={}, headers=headers)
    assert r.status_code == 200, r.text
    if due_date is not None:
        await db.execute(
            update(Invoice)
            .where(Invoice.id == inv.id)
            .values(issue_date=due_date - timedelta(days=30), due_date=due_date)
        )
        await db.commit()
    detail = await client.get(f"{B}/{inv.id}", headers=headers)
    assert detail.status_code == 200, detail.text
    return detail.json()["data"]


async def _issue_credit_note(
    client: AsyncClient,
    headers: dict,
    invoice: dict,
    *,
    quantity: int | None = None,
    issue: bool = True,
) -> dict:
    payload: dict = {"reason": "Rectificacion sintetica"}
    if quantity is not None:
        payload["items"] = [{"invoice_item_id": invoice["items"][0]["id"], "quantity": quantity}]
    r = await client.post(f"{B}/{invoice['id']}/credit-note", json=payload, headers=headers)
    assert r.status_code == 201, r.text
    note_id = r.json()["data"]["id"]
    if issue:
        r_issue = await client.post(f"{B}/{note_id}/issue", json={}, headers=headers)
        assert r_issue.status_code == 200, r_issue.text
    r_get = await client.get(f"{B}/{note_id}", headers=headers)
    assert r_get.status_code == 200, r_get.text
    return r_get.json()["data"]


@pytest.mark.asyncio
async def test_full_credit_note_unpaid_net_zero_not_overdue_and_blocks_payments(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=5)
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="50.00",
        due_date=past,
    )
    await _pay_on_account(client, auth_headers, test_patient.id, "50.00")

    note = await _issue_credit_note(client, auth_headers, inv)

    # Original keeps fiscal status "issued" in DB, shows net 0 and fully credited flags.
    detail = (await client.get(f"{B}/{inv['id']}", headers=auth_headers)).json()["data"]
    assert detail["status"] == "issued"
    assert Decimal(str(detail["total"])) == Decimal("50.00")
    assert Decimal(str(detail["total_paid"])) == Decimal("0.00")
    assert Decimal(str(detail["credited_total"])) == Decimal("50.00")
    assert Decimal(str(detail["balance_due"])) == Decimal("0.00")
    assert detail["is_fully_credited"] is True

    # Credit note keeps its negative balance unchanged.
    assert note["status"] == "issued"
    assert Decimal(str(note["total"])) == Decimal("-50.00")
    assert Decimal(str(note["balance_due"])) == Decimal("-50.00")
    assert Decimal(str(note["credited_total"])) == Decimal("0.00")
    assert note["is_fully_credited"] is False

    # List response carries the same derived fields.
    rows = (await client.get(B, headers=auth_headers)).json()["data"]
    by_id = {row["id"]: row for row in rows}
    assert Decimal(str(by_id[inv["id"]]["credited_total"])) == Decimal("50.00")
    assert Decimal(str(by_id[inv["id"]]["balance_due"])) == Decimal("0.00")
    assert by_id[inv["id"]]["is_fully_credited"] is True

    # Excluded from every overdue surface.
    overdue_list = (await client.get(B, params={"overdue": "true"}, headers=auth_headers)).json()[
        "data"
    ]
    assert overdue_list == []
    summary = await BillingReportService.get_summary(db_session, test_clinic.id, past, TODAY)
    assert summary["overdue_count"] == 0
    assert await BillingReportService.get_overdue_invoices(db_session, test_clinic.id) == []
    assert await BillingReportService.get_overdue_totals(db_session, test_clinic.id) == {
        "count": 0,
        "balance_due": Decimal("0.00"),
    }

    # Patient summary does not double-subtract the credit note (net owed = 0).
    patient_summary = await BillingReportService.get_patient_summary(
        db_session, test_clinic.id, test_patient.id
    )
    assert patient_summary["total_invoiced"] == Decimal("0.00")
    assert patient_summary["balance_pending"] == Decimal("0.00")

    # Direct payment is rejected with 409 and clear Spanish message.
    pay_resp = await client.post(
        f"{B}/{inv['id']}/payments",
        json={"amount": "1.00", "method": "card", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert pay_resp.status_code == 409, pay_resp.text
    assert "rectificada" in pay_resp.text.lower()

    # On-account candidates empty and apply rejected with 409.
    cand_resp = await client.get(f"{B}/{inv['id']}/on-account-candidates", headers=auth_headers)
    assert cand_resp.status_code == 200, cand_resp.text
    assert cand_resp.json()["data"] == []

    apply_resp = await client.post(
        f"{B}/{inv['id']}/apply-on-account", json={}, headers=auth_headers
    )
    assert apply_resp.status_code == 409, apply_resp.text
    assert "rectificada" in apply_resp.text.lower()


@pytest.mark.asyncio
async def test_partial_credit_note_leaves_net_balance_overdue_and_caps_collections(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=4)
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="25.00",
        quantity=4,
        due_date=past,
    )
    await _issue_credit_note(client, auth_headers, inv, quantity=1)  # -25.00 -> 75.00 left

    detail = (await client.get(f"{B}/{inv['id']}", headers=auth_headers)).json()["data"]
    assert detail["status"] == "issued"
    assert Decimal(str(detail["credited_total"])) == Decimal("25.00")
    assert Decimal(str(detail["balance_due"])) == Decimal("75.00")
    assert detail["is_fully_credited"] is False

    # Still overdue for the net 75.00 remainder.
    overdue = await BillingReportService.get_overdue_invoices(db_session, test_clinic.id)
    assert len(overdue) == 1
    assert str(overdue[0]["id"]) == inv["id"]
    assert overdue[0]["balance_due"] == Decimal("75.00")

    # Cannot collect above the net remainder (75.00).
    too_much = await client.post(
        f"{B}/{inv['id']}/payments",
        json={"amount": "80.00", "method": "cash", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert too_much.status_code == 400, too_much.text

    # On-account payment of 100.00 only applies 75.00 (capped to net balance),
    # and fiscal status moves to "partial" (NOT "paid", because 25.00 was credited).
    await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    apply_resp = await client.post(
        f"{B}/{inv['id']}/apply-on-account", json={}, headers=auth_headers
    )
    assert apply_resp.status_code == 200, apply_resp.text
    applied = apply_resp.json()["data"]
    assert Decimal(str(applied["applied_amount"])) == Decimal("75.00")
    assert Decimal(str(applied["balance_due"])) == Decimal("0.00")
    assert applied["invoice_status"] == "partial"

    # No further payment can be recorded once net balance is 0.
    more = await client.post(
        f"{B}/{inv['id']}/payments",
        json={"amount": "1.00", "method": "cash", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert more.status_code == 400, more.text


@pytest.mark.asyncio
async def test_draft_cancelled_voided_and_deleted_credit_notes_do_not_count(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=3)
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="50.00",
        due_date=past,
    )
    user_id = await _user_id(db_session)

    # 1. Draft credit note (not issued)
    await _issue_credit_note(client, auth_headers, inv, issue=False)
    # 2. Cancelled, voided, and soft-deleted issued credit notes
    for status, deleted_at in (
        ("cancelled", None),
        ("voided", None),
        ("issued", datetime.now(UTC)),
    ):
        db_session.add(
            Invoice(
                id=uuid4(),
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                credit_note_for_id=UUID(inv["id"]),
                status=status,
                subtotal=Decimal("-50.00"),
                total=Decimal("-50.00"),
                created_by=user_id,
                deleted_at=deleted_at,
            )
        )
    await db_session.commit()

    detail = (await client.get(f"{B}/{inv['id']}", headers=auth_headers)).json()["data"]
    assert Decimal(str(detail["credited_total"])) == Decimal("0.00")
    assert Decimal(str(detail["balance_due"])) == Decimal("50.00")
    assert detail["is_fully_credited"] is False

    overdue = await BillingReportService.get_overdue_invoices(db_session, test_clinic.id)
    assert [str(row["id"]) for row in overdue] == [inv["id"]]


@pytest.mark.asyncio
async def test_paid_original_plus_full_credit_note_stays_paid_and_keeps_credit_balance(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    inv = await _create_manual_issued_invoice(
        client, auth_headers, db_session, test_clinic, test_patient, unit_price="50.00"
    )
    pay = await client.post(
        f"{B}/{inv['id']}/payments",
        json={"amount": "50.00", "method": "card", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert pay.status_code == 201, pay.text

    note = await _issue_credit_note(client, auth_headers, inv)

    # Re-running recalc_invoice_status keeps status == "paid" and doesn't touch payments.
    actor_id = await _user_id(db_session)
    orig_model = await db_session.get(Invoice, UUID(inv["id"]))
    assert orig_model is not None
    status_after = await InvoiceWorkflowService.recalc_invoice_status(
        db_session, orig_model, actor_id=actor_id
    )
    assert status_after == "paid"

    detail = (await client.get(f"{B}/{inv['id']}", headers=auth_headers)).json()["data"]
    assert detail["status"] == "paid"
    assert Decimal(str(detail["total_paid"])) == Decimal("50.00")
    assert Decimal(str(detail["credited_total"])) == Decimal("50.00")
    assert Decimal(str(detail["balance_due"])) == Decimal("0.00")
    assert detail["is_fully_credited"] is True
    assert len(detail["invoice_payments"]) == 1

    assert Decimal(str(note["balance_due"])) == Decimal("-50.00")

    # Patient summary shows -50.00 (clinic owes the patient 50€ refund/credit).
    patient_summary = await BillingReportService.get_patient_summary(
        db_session, test_clinic.id, test_patient.id
    )
    assert patient_summary["total_invoiced"] == Decimal("0.00")
    assert patient_summary["total_paid"] == Decimal("50.00")
    assert patient_summary["balance_pending"] == Decimal("-50.00")


@pytest.mark.asyncio
async def test_two_partial_credit_notes_summing_to_total_fully_credit_invoice(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=7)
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="30.00",
        quantity=2,
        due_date=past,
    )
    await _issue_credit_note(client, auth_headers, inv, quantity=1)  # -30.00
    await _issue_credit_note(client, auth_headers, inv, quantity=1)  # -30.00 -> total -60.00

    detail = (await client.get(f"{B}/{inv['id']}", headers=auth_headers)).json()["data"]
    assert detail["status"] == "issued"
    assert Decimal(str(detail["credited_total"])) == Decimal("60.00")
    assert Decimal(str(detail["balance_due"])) == Decimal("0.00")
    assert detail["is_fully_credited"] is True

    overdue_list = (await client.get(B, params={"overdue": "true"}, headers=auth_headers)).json()[
        "data"
    ]
    assert overdue_list == []

    pay_resp = await client.post(
        f"{B}/{inv['id']}/payments",
        json={"amount": "1.00", "method": "cash", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert pay_resp.status_code == 409


@pytest.mark.asyncio
async def test_credited_totals_and_overdue_isolated_by_clinic_id(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=5)
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="80.00",
        due_date=past,
    )
    user_id = await _user_id(db_session)

    # Create a second clinic and attach a foreign credit note pointing to inv.id.
    other_clinic = Clinic(name="Clinica Ajena Sintetica", tax_id="B00000001")
    db_session.add(other_clinic)
    await db_session.flush()
    other_patient = Patient(clinic_id=other_clinic.id, first_name="Otro", last_name="Paciente")
    db_session.add(other_patient)
    await db_session.flush()
    db_session.add(
        Invoice(
            id=uuid4(),
            clinic_id=other_clinic.id,
            patient_id=other_patient.id,
            credit_note_for_id=UUID(inv["id"]),
            status="issued",
            subtotal=Decimal("-80.00"),
            total=Decimal("-80.00"),
            created_by=user_id,
        )
    )
    await db_session.commit()

    credited = await compute_credited_totals(db_session, test_clinic.id, [UUID(inv["id"])])
    assert credited[UUID(inv["id"])] == Decimal("0.00")

    _, balance_due = await compute_paid_summary(db_session, test_clinic.id, UUID(inv["id"]))
    assert balance_due == Decimal("80.00")

    overdue = await BillingReportService.get_overdue_invoices(db_session, test_clinic.id)
    assert [str(row["id"]) for row in overdue] == [inv["id"]]


@pytest.mark.asyncio
async def test_overdue_list_counter_and_totals_match_across_billing_and_reports(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    past = await clinic_today_for(db_session, test_clinic.id) - timedelta(days=10)

    # 1. Normal overdue 80€ (+ draft credit note that must NOT count)
    inv_open = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="80.00",
        due_date=past,
    )
    await _issue_credit_note(client, auth_headers, inv_open, issue=False)

    # 2. Fully credited overdue 50€ -> must disappear everywhere
    inv_full = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="50.00",
        due_date=past,
    )
    await _issue_credit_note(client, auth_headers, inv_full)

    # 3. Partially credited overdue 100€ (-25€) with 25€ paid -> net 50€ overdue
    inv_partial = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="25.00",
        quantity=4,
        due_date=past,
    )
    await _issue_credit_note(client, auth_headers, inv_partial, quantity=1)
    r_pay = await client.post(
        f"{B}/{inv_partial['id']}/payments",
        json={"amount": "25.00", "method": "card", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert r_pay.status_code == 201, r_pay.text

    # 4. Paid original 60€ + full credit note -60€ -> not overdue
    inv_paid = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="60.00",
        due_date=past,
    )
    r_paid = await client.post(
        f"{B}/{inv_paid['id']}/payments",
        json={"amount": "60.00", "method": "cash", "payment_date": TODAY.isoformat()},
        headers=auth_headers,
    )
    assert r_paid.status_code == 201, r_paid.text
    await _issue_credit_note(client, auth_headers, inv_paid)

    expected_ids = {inv_open["id"], inv_partial["id"]}
    expected_balance = Decimal("130.00")

    billing_overdue = (await client.get(B, params={"overdue": "true"}, headers=auth_headers)).json()
    assert billing_overdue["total"] == 2
    assert {row["id"] for row in billing_overdue["data"]} == expected_ids
    assert sum((Decimal(str(r["balance_due"])) for r in billing_overdue["data"]), Decimal("0")) == (
        expected_balance
    )

    summary = await BillingReportService.get_summary(db_session, test_clinic.id, past, TODAY)
    assert summary["overdue_count"] == 2

    reports_rows = await BillingReportService.get_overdue_invoices(db_session, test_clinic.id)
    assert {str(row["id"]) for row in reports_rows} == expected_ids
    assert sum((row["balance_due"] for row in reports_rows), Decimal("0")) == expected_balance

    reports_totals = await BillingReportService.get_overdue_totals(db_session, test_clinic.id)
    assert reports_totals == {"count": 2, "balance_due": expected_balance}

    reports_api = (await client.get("/api/v1/reports/billing/overdue", headers=auth_headers)).json()
    assert reports_api["total"] == 2
    assert Decimal(str(reports_api["total_balance_due"])) == expected_balance
    assert {row["id"] for row in reports_api["data"]} == expected_ids


@pytest.mark.asyncio
async def test_concurrent_payments_on_nearly_credited_invoice_cannot_overcollect(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Two simultaneous 10€ payments on a 100€ invoice credited 90€ only allow one."""
    inv = await _create_manual_issued_invoice(
        client,
        auth_headers,
        db_session,
        test_clinic,
        test_patient,
        unit_price="10.00",
        quantity=10,
    )
    await _issue_credit_note(client, auth_headers, inv, quantity=9)  # -90€ -> 10€ left

    user = (await db_session.execute(select(User))).scalars().first()
    assert user is not None
    clinic = await db_session.get(Clinic, test_clinic.id)
    assert clinic is not None

    engine = create_async_engine(settings.DATABASE_URL, echo=False, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _attempt_collect() -> str:
        from fastapi import HTTPException

        async with session_maker() as s:
            ctx = ClinicContext(user=user, clinic=clinic, role="admin")
            payload = InvoicePaymentApply(
                amount=Decimal("10.00"), method="card", payment_date=TODAY
            )
            try:
                await apply_payment_to_invoice(UUID(inv["id"]), payload, ctx=ctx, _=None, db=s)
                return "ok"
            except HTTPException as exc:
                await s.rollback()
                return f"http:{exc.status_code}"

    try:
        outcomes = await asyncio.gather(_attempt_collect(), _attempt_collect())
    finally:
        await engine.dispose()

    assert sorted(outcomes) == ["http:400", "ok"]

    links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(
                    InvoicePayment.clinic_id == test_clinic.id,
                    InvoicePayment.invoice_id == UUID(inv["id"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(links) == 1
    assert links[0].amount == Decimal("10.00")


@pytest.mark.asyncio
async def test_budget_payment_bridge_skips_credited_invoice_and_pays_replacement(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Budget payments and sweeps must skip a fully credited invoice and land on the replacement."""
    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    inv1 = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=budget)
    await _ensure_credit_series(db_session, test_clinic.id)
    await _issue(client, auth_headers, inv1.id)

    # Full credit note on inv1.
    inv1_detail = (await client.get(f"{B}/{inv1.id}", headers=auth_headers)).json()["data"]
    await _issue_credit_note(client, auth_headers, inv1_detail)

    # Collect 100€ against the budget: bridge must NOT impute onto credited inv1.
    await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}],
    )

    inv1_links = await InvoicePaymentService.list_for_invoice(db_session, test_clinic.id, inv1.id)
    assert inv1_links == []

    # Issue replacement invoice inv2 for the same budget: sweep lands the 100€ on inv2.
    inv2 = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=budget)
    await _issue(client, auth_headers, inv2.id)

    inv2_detail = (await client.get(f"{B}/{inv2.id}", headers=auth_headers)).json()["data"]
    assert inv2_detail["status"] == "paid"
    assert Decimal(str(inv2_detail["total_paid"])) == Decimal("100.00")
    assert Decimal(str(inv2_detail["balance_due"])) == Decimal("0.00")

    # inv1 still has 0 links and stays issued.
    assert await InvoicePaymentService.list_for_invoice(db_session, test_clinic.id, inv1.id) == []


@pytest.mark.asyncio
async def test_invoice_sent_notification_uses_net_balance_due(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    test_patient.email = "sintetico@example.test"
    await db_session.commit()

    inv_full = await _create_manual_issued_invoice(
        client, auth_headers, db_session, test_clinic, test_patient, unit_price="50.00"
    )
    await _issue_credit_note(client, auth_headers, inv_full)

    await NotificationHandlers.on_invoice_sent(
        {
            "clinic_id": str(test_clinic.id),
            "invoice_id": inv_full["id"],
            "patient_id": str(test_patient.id),
            "send_method": "email",
        },
        db=db_session,
    )
    await db_session.commit()

    msg = (
        (
            await db_session.execute(
                select(CommunicationMessage)
                .where(
                    CommunicationMessage.clinic_id == test_clinic.id,
                    CommunicationMessage.template_key == "invoice_sent",
                )
                .order_by(CommunicationMessage.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    assert msg is not None
    # Fully credited invoice hides balance_due in the queued email context.
    assert (msg.context_data or {}).get("balance_due") is None
