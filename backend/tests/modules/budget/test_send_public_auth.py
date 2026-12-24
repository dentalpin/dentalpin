"""Sending a quote resolves how the patient opens the public link (#1782)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.auth.models import User
from app.modules.budget.models import Budget
from app.modules.budget.workflow import BudgetWorkflowService
from app.modules.patients.models import Patient


@pytest_asyncio.fixture
async def send(db_session, test_clinic, monkeypatch):
    """Send a hand-made quote for a patient with the given fields."""
    user_id = await db_session.scalar(select(User.id).limit(1))

    async def _send(*, code: str | None = None, **patient_fields) -> Budget:
        patient = Patient(
            id=uuid4(),
            clinic_id=test_clinic.id,
            first_name="Ana",
            last_name="García",
            email="ana@example.com",
            **patient_fields,
        )
        db_session.add(patient)
        await db_session.flush()
        budget = Budget(
            clinic_id=test_clinic.id,
            patient_id=patient.id,
            budget_number=f"P-{uuid4().hex[:8]}",
            valid_from=date.today(),
            created_by=user_id,
        )
        db_session.add(budget)
        await db_session.commit()
        assert budget.public_auth_method == "phone_last4"  # the column default
        if code:
            await BudgetWorkflowService.set_public_code(db_session, budget, code)
        # The lines are irrelevant here; only "has items" is checked.
        monkeypatch.setattr(Budget, "items", [SimpleNamespace()])
        return await BudgetWorkflowService.send_budget(
            db_session, budget, sent_by=user_id, send_method="manual"
        )

    return _send


@pytest.mark.asyncio
async def test_patient_without_phone_is_asked_for_the_birth_date(send) -> None:
    budget = await send(phone=None, date_of_birth=date(1980, 5, 17))
    assert budget.public_auth_method == "dob"


@pytest.mark.asyncio
async def test_patient_with_phone_keeps_the_phone_check(send) -> None:
    budget = await send(phone="+34600123456", date_of_birth=date(1980, 5, 17))
    assert budget.public_auth_method == "phone_last4"


@pytest.mark.asyncio
async def test_clinic_without_verification_applies_to_hand_made_quotes(
    send, db_session, test_clinic
) -> None:
    test_clinic.settings = {**(test_clinic.settings or {}), "budget_public_auth_disabled": True}
    await db_session.commit()
    budget = await send(phone="+34600123456")
    assert budget.public_auth_method == "none"


@pytest.mark.asyncio
async def test_code_set_by_reception_is_kept(send) -> None:
    budget = await send(phone="+34600123456", code="4821")
    assert budget.public_auth_method == "manual_code"
    assert budget.public_auth_secret_hash is not None
