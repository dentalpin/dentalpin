"""GDPR erasure: a sent quote's history row loses the patient's email.

Sending a quote by email records ``recipient_email`` in the ``sent``
history row, and ``GET /budget/budgets/{id}/history`` returns it. That is a
copy of the patient's email that no signature argument covers, so the
``budget`` contributor clears it. The signer's email on a signed quote is
the one copy it keeps (Art. 17(3)(e)).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.registry import erasure_registry
from app.modules.budget import BudgetModule
from app.modules.budget.models import BudgetSignature
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService

EMAIL = "patient@test.com"  # budget_clinic_setup's patient
SIGNER = "guardian@test.com"


@pytest_asyncio.fixture
async def budget_registered() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active module's contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(BudgetModule())
    yield
    erasure_registry.clear()


async def _sent_quote(client: AsyncClient, headers: dict, setup: dict) -> str:
    r = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": setup["patient_id"], "valid_from": "2024-01-01"},
        headers=headers,
    )
    budget_id = r.json()["data"]["id"]
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={"catalog_item_id": setup["catalog_item_id"], "quantity": 1},
        headers=headers,
    )
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_method": "email"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return budget_id


async def _history_text(client: AsyncClient, headers: dict, budget_id: str) -> str:
    r = await client.get(f"/api/v1/budget/budgets/{budget_id}/history", headers=headers)
    assert r.status_code == 200, r.text
    return r.text


async def _erase(db: AsyncSession, clinic_id: UUID, patient_id: UUID, retention_years: int = 0):
    await RetentionService.create(
        db,
        clinic_id,
        RetentionPolicyCreate(data_category="email", retention_years=retention_years),
    )
    return await ErasureService.execute(
        db, clinic_id, patient_id=patient_id, categories=["email"], rationale="Art.17"
    )


@pytest.mark.asyncio
async def test_erasure_clears_the_send_history_email(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    db_session: AsyncSession,
    budget_registered: None,
):
    budget_id = await _sent_quote(client, auth_headers, budget_clinic_setup)
    assert EMAIL in await _history_text(client, auth_headers, budget_id)

    result = await _erase(
        db_session,
        UUID(budget_clinic_setup["clinic_id"]),
        UUID(budget_clinic_setup["patient_id"]),
    )

    history = await _history_text(client, auth_headers, budget_id)
    assert EMAIL not in history
    # The send itself stays on record: only the address goes.
    assert '"send_method":"email"' in history
    # Nothing signed, so nothing of this scope keeps the email.
    coverage = {c.scope: c for c in result.coverage}
    assert coverage["budget"].status == "erased"


@pytest.mark.asyncio
async def test_signed_quote_keeps_only_the_signer_email(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    db_session: AsyncSession,
    budget_registered: None,
):
    budget_id = await _sent_quote(client, auth_headers, budget_clinic_setup)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        json={
            "signature": {
                "signed_by_name": "Test Guardian",
                "signed_by_email": SIGNER,
                "relationship_to_patient": "guardian",
            }
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text

    result = await _erase(
        db_session,
        UUID(budget_clinic_setup["clinic_id"]),
        UUID(budget_clinic_setup["patient_id"]),
    )

    assert EMAIL not in await _history_text(client, auth_headers, budget_id)
    signature = await db_session.scalar(
        select(BudgetSignature).where(BudgetSignature.budget_id == UUID(budget_id))
    )
    await db_session.refresh(signature)
    assert signature.signed_by_email == SIGNER
    row = {c.scope: c for c in result.coverage}["budget"]
    assert row.status == "retained"
    assert "signer" in row.detail


@pytest.mark.asyncio
async def test_retained_email_leaves_the_send_history_alone(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    db_session: AsyncSession,
    budget_registered: None,
):
    # A policy still inside its retention period keeps the patient's email,
    # so this scope's copy stays too.
    budget_id = await _sent_quote(client, auth_headers, budget_clinic_setup)

    result = await _erase(
        db_session,
        UUID(budget_clinic_setup["clinic_id"]),
        UUID(budget_clinic_setup["patient_id"]),
        retention_years=100,
    )

    assert EMAIL in await _history_text(client, auth_headers, budget_id)
    assert {c.scope: c.status for c in result.coverage}["budget"] == "retained"
