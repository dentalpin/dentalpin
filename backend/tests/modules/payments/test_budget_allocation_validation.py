"""Tests for validating budget ownership and status on payment allocations (#2013)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.budget.models import Budget
from app.modules.patients.models import Patient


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

    patient_a = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Ana",
        last_name="García",
    )
    patient_b = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Luis",
        last_name="Pérez",
    )
    db.add_all([patient_a, patient_b])
    await db.commit()

    return {
        "clinic_id": clinic.id,
        "user_id": user_id,
        "patient_a_id": patient_a.id,
        "patient_b_id": patient_b.id,
    }


async def _create_budget(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    patient_id: UUID,
    created_by: UUID,
    status: str,
    total: Decimal = Decimal("100.00"),
) -> Budget:
    budget = Budget(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=patient_id,
        budget_number=f"PRES-2026-{uuid4().hex[:6]}",
        version=1,
        status=status,
        subtotal=total,
        total_discount=Decimal("0.00"),
        total_tax=Decimal("0.00"),
        total=total,
        valid_from=date.today(),
        created_by=created_by,
    )
    db.add(budget)
    await db.commit()
    return budget


@pytest.mark.asyncio
@pytest.mark.parametrize("closed_status", ["cancelled", "rejected", "expired"])
async def test_record_payment_rejects_closed_budget(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    closed_status: str,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    budget = await _create_budget(
        db_session,
        clinic_id=setup["clinic_id"],
        patient_id=setup["patient_a_id"],
        created_by=setup["user_id"],
        status=closed_status,
    )

    resp = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "100.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}
            ],
        },
    )
    assert resp.status_code == 422, resp.text
    detail = (resp.json().get("message") or resp.json().get("detail") or "").lower()
    assert closed_status in detail
    assert "on account" in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("closed_status", ["cancelled", "rejected", "expired"])
async def test_reallocate_payment_rejects_closed_budget(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    closed_status: str,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    budget = await _create_budget(
        db_session,
        clinic_id=setup["clinic_id"],
        patient_id=setup["patient_a_id"],
        created_by=setup["user_id"],
        status=closed_status,
    )

    create_resp = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "100.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "100.00"}],
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    payment_id = create_resp.json()["data"]["id"]

    realloc_resp = await client.post(
        f"/api/v1/payments/{payment_id}/reallocate?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}
            ],
        },
    )
    assert realloc_resp.status_code == 422, realloc_resp.text
    detail = (realloc_resp.json().get("message") or realloc_resp.json().get("detail") or "").lower()
    assert closed_status in detail
    assert "on account" in detail

    # Original on_account allocation must remain intact
    get_resp = await client.get(
        f"/api/v1/payments/{payment_id}?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["allocations"][0]["target_type"] == "on_account"


@pytest.mark.asyncio
async def test_record_and_reallocate_reject_other_patients_budget(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    other_budget = await _create_budget(
        db_session,
        clinic_id=setup["clinic_id"],
        patient_id=setup["patient_b_id"],
        created_by=setup["user_id"],
        status="accepted",
    )

    # 1. record_payment for patient A targeting patient B's budget
    create_bad = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "100.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [
                {"target_type": "budget", "target_id": str(other_budget.id), "amount": "100.00"}
            ],
        },
    )
    assert create_bad.status_code == 422, create_bad.text
    detail = (create_bad.json().get("message") or create_bad.json().get("detail") or "").lower()
    assert "another patient" in detail
    assert "on account" in detail

    # 2. reallocate_payment for patient A targeting patient B's budget
    create_ok = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "100.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "100.00"}],
        },
    )
    assert create_ok.status_code == 201, create_ok.text
    payment_id = create_ok.json()["data"]["id"]

    realloc_bad = await client.post(
        f"/api/v1/payments/{payment_id}/reallocate?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(other_budget.id), "amount": "100.00"}
            ],
        },
    )
    assert realloc_bad.status_code == 422, realloc_bad.text
    detail = (realloc_bad.json().get("message") or realloc_bad.json().get("detail") or "").lower()
    assert "another patient" in detail
    assert "on account" in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed_status", ["draft", "sent", "accepted", "completed"])
async def test_record_and_reallocate_allow_open_budget_statuses(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    allowed_status: str,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    budget = await _create_budget(
        db_session,
        clinic_id=setup["clinic_id"],
        patient_id=setup["patient_a_id"],
        created_by=setup["user_id"],
        status=allowed_status,
    )

    # record_payment directly to the budget
    create_resp = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "50.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "50.00"}
            ],
        },
    )
    assert create_resp.status_code == 201, create_resp.text

    # reallocate an on_account payment to the budget
    on_acct_resp = await client.post(
        f"/api/v1/payments?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "patient_id": str(setup["patient_a_id"]),
            "amount": "50.00",
            "method": "card",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "50.00"}],
        },
    )
    assert on_acct_resp.status_code == 201, on_acct_resp.text
    payment_id = on_acct_resp.json()["data"]["id"]

    realloc_resp = await client.post(
        f"/api/v1/payments/{payment_id}/reallocate?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "50.00"}
            ],
        },
    )
    assert realloc_resp.status_code == 200, realloc_resp.text
    assert realloc_resp.json()["data"]["allocations"][0]["target_id"] == str(budget.id)
