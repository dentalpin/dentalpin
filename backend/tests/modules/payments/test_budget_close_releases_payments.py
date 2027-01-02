"""Tests for releasing budget payments to on_account when a budget closes (#2012)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.billing.models import InvoiceSeries
from app.modules.budget.models import Budget
from app.modules.budget.workflow import BudgetWorkflowService
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment, PaymentAllocation, PaymentHistory


async def _setup_clinic(db: AsyncSession, auth_headers: dict, client: AsyncClient) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])

    clinic = Clinic(
        id=uuid4(),
        name="Test Clinic",
        tax_id="A28000000",
        timezone="Europe/Madrid",
        currency="EUR",
        settings={},
    )
    db.add(clinic)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), clinic_id=clinic.id, user_id=user_id, role="admin"))

    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Ana",
        last_name="García",
        national_id="12345678A",
        billing_tax_id="12345678A",
        billing_address={"street": "Calle Mayor 1", "city": "Madrid"},
    )
    db.add(patient)

    series = InvoiceSeries(
        id=uuid4(),
        clinic_id=clinic.id,
        prefix="FAC",
        series_type="invoice",
        is_default=True,
        is_active=True,
    )
    db.add(series)
    await db.commit()

    return {
        "clinic_id": clinic.id,
        "user_id": user_id,
        "patient_id": patient.id,
        "series_id": series.id,
    }


async def _create_budget(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    patient_id: UUID,
    created_by: UUID,
    status: str = "accepted",
    total: Decimal = Decimal("100.00"),
    valid_until: date | None = None,
    budget_number: str | None = None,
) -> Budget:
    budget = Budget(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=patient_id,
        budget_number=budget_number or f"PRES-2026-{uuid4().hex[:6]}",
        version=1,
        status=status,
        subtotal=total,
        total_discount=Decimal("0.00"),
        total_tax=Decimal("0.00"),
        total=total,
        valid_from=date.today(),
        valid_until=valid_until,
        created_by=created_by,
    )
    db.add(budget)
    await db.commit()
    return budget


async def _record_budget_payment(
    client: AsyncClient,
    auth_headers: dict,
    *,
    clinic_id: UUID,
    patient_id: UUID,
    allocations: list[dict],
    amount: str = "100.00",
) -> dict:
    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "patient_id": str(patient_id),
            "amount": amount,
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": allocations,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


@pytest.mark.asyncio
async def test_cancel_budget_reallocates_payment_to_on_account_and_unlocks_invoice_candidates(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    budget = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="accepted",
        total=Decimal("100.00"),
    )
    budget_id = budget.id
    payment_data = await _record_budget_payment(
        client,
        auth_headers,
        clinic_id=clinic_id,
        patient_id=patient_id,
        allocations=[{"target_type": "budget", "target_id": str(budget_id), "amount": "100.00"}],
    )
    payment_id = UUID(payment_data["id"])

    # Cancel budget via API
    cancel_resp = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"reason": "Patient changed treatment"},
    )
    assert cancel_resp.status_code == 200, cancel_resp.text

    db_session.expire_all()

    # Allocation moved to on_account
    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(allocs) == 1
    assert allocs[0].target_type == "on_account"
    assert allocs[0].budget_id is None
    assert allocs[0].amount == Decimal("100.00")

    # History entry recorded with action="reallocated"
    history = (
        (
            await db_session.execute(
                select(PaymentHistory)
                .where(PaymentHistory.payment_id == payment_id)
                .order_by(PaymentHistory.changed_at)
            )
        )
        .scalars()
        .all()
    )
    reallocated_entries = [h for h in history if h.action == "reallocated"]
    assert len(reallocated_entries) == 1
    assert reallocated_entries[0].previous_state["allocations"][0]["target_type"] == "budget"
    assert reallocated_entries[0].new_state["allocations"][0]["target_type"] == "on_account"

    # Budget payment summary is no longer paid
    summary_resp = await client.post(
        f"/api/v1/payments/summary/by-budgets?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"budget_ids": [str(budget_id)]},
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary = summary_resp.json()["data"]["summaries"][str(budget_id)]
    assert Decimal(summary["collected"]) == Decimal("0.00")
    assert summary["payment_status"] == "unpaid"

    # Issue a manual invoice for the same patient: the released payment is an on-account candidate
    inv_resp = await client.post(
        f"/api/v1/billing/invoices?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "patient_id": str(patient_id),
            "series_id": str(setup["series_id"]),
            "items": [
                {
                    "description": "Limpieza",
                    "quantity": 1,
                    "unit_price": "100.00",
                    "tax_rate": "0.00",
                }
            ],
        },
    )
    assert inv_resp.status_code == 201, inv_resp.text
    invoice_id = inv_resp.json()["data"]["id"]

    issue_resp = await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue?clinic_id={clinic_id}",
        headers=auth_headers,
        json={},
    )
    assert issue_resp.status_code == 200, issue_resp.text

    candidates_resp = await client.get(
        f"/api/v1/billing/invoices/{invoice_id}/on-account-candidates?clinic_id={clinic_id}",
        headers=auth_headers,
    )
    assert candidates_resp.status_code == 200, candidates_resp.text
    candidates = candidates_resp.json()["data"]
    assert len(candidates) == 1
    assert candidates[0]["id"] == str(payment_id)
    assert Decimal(candidates[0]["available"]) == Decimal("100.00")


@pytest.mark.asyncio
async def test_reject_budget_public_link_reallocates_payment_to_on_account(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    budget = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="sent",
        total=Decimal("100.00"),
    )
    payment_data = await _record_budget_payment(
        client,
        auth_headers,
        clinic_id=clinic_id,
        patient_id=patient_id,
        allocations=[{"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}],
    )
    payment_id = UUID(payment_data["id"])

    # Public-link rejection passes rejected_by=None
    await BudgetWorkflowService.reject_budget(
        db_session,
        budget,
        rejected_by=None,
        reason="too_expensive",
    )
    await db_session.commit()
    db_session.expire_all()

    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(allocs) == 1
    assert allocs[0].target_type == "on_account"
    assert allocs[0].budget_id is None
    assert allocs[0].amount == Decimal("100.00")

    history = (
        (
            await db_session.execute(
                select(PaymentHistory).where(
                    PaymentHistory.payment_id == payment_id,
                    PaymentHistory.action == "reallocated",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(history) == 1
    assert history[0].changed_by == setup["user_id"]


@pytest.mark.asyncio
async def test_expire_budget_reallocates_payment_to_on_account(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    budget = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="sent",
        total=Decimal("100.00"),
        valid_until=date.today() - timedelta(days=5),
    )
    payment_data = await _record_budget_payment(
        client,
        auth_headers,
        clinic_id=clinic_id,
        patient_id=patient_id,
        allocations=[{"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}],
    )
    payment_id = UUID(payment_data["id"])

    expired = await BudgetWorkflowService.check_expired_budgets(db_session, clinic_id)
    assert len(expired) == 1
    await db_session.commit()
    db_session.expire_all()

    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(allocs) == 1
    assert allocs[0].target_type == "on_account"
    assert allocs[0].budget_id is None
    assert allocs[0].amount == Decimal("100.00")

    history = (
        (
            await db_session.execute(
                select(PaymentHistory).where(
                    PaymentHistory.payment_id == payment_id,
                    PaymentHistory.action == "reallocated",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(history) == 1


@pytest.mark.asyncio
async def test_renegotiate_budget_reallocates_payment_to_on_account(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    budget = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="sent",
        total=Decimal("100.00"),
    )
    payment_data = await _record_budget_payment(
        client,
        auth_headers,
        clinic_id=clinic_id,
        patient_id=patient_id,
        allocations=[{"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}],
    )
    payment_id = UUID(payment_data["id"])

    await BudgetWorkflowService.cancel_for_renegotiation(
        db_session,
        budget,
        cancelled_by=setup["user_id"],
    )
    await db_session.commit()
    db_session.expire_all()

    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(allocs) == 1
    assert allocs[0].target_type == "on_account"
    assert allocs[0].budget_id is None
    assert allocs[0].amount == Decimal("100.00")


@pytest.mark.asyncio
async def test_cancel_budget_preserves_other_budget_allocations_and_merges_on_account(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    budget_a = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="accepted",
        total=Decimal("100.00"),
    )
    budget_b = await _create_budget(
        db_session,
        clinic_id=clinic_id,
        patient_id=patient_id,
        created_by=setup["user_id"],
        status="accepted",
        total=Decimal("100.00"),
    )
    payment_data = await _record_budget_payment(
        client,
        auth_headers,
        clinic_id=clinic_id,
        patient_id=patient_id,
        amount="100.00",
        allocations=[
            {"target_type": "budget", "target_id": str(budget_a.id), "amount": "40.00"},
            {"target_type": "budget", "target_id": str(budget_b.id), "amount": "40.00"},
            {"target_type": "on_account", "amount": "20.00"},
        ],
    )
    payment_id = UUID(payment_data["id"])

    budget_b_id = budget_b.id
    cancel_resp = await client.post(
        f"/api/v1/budget/budgets/{budget_a.id}/cancel?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"reason": "Cancelled"},
    )
    assert cancel_resp.status_code == 200, cancel_resp.text
    db_session.expire_all()

    payment = await db_session.get(Payment, payment_id)
    assert payment is not None
    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == payment_id)
            )
        )
        .scalars()
        .all()
    )
    by_target = {(a.target_type, a.budget_id): a.amount for a in allocs}
    assert by_target == {
        ("budget", budget_b_id): Decimal("40.00"),
        ("on_account", None): Decimal("60.00"),
    }
