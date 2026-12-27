"""Classic-chart surface edits on a planned treatment follow the plan (#1951).

``PUT /odontogram/treatments/{id}`` with ``surfaces`` reprices the treatment.
When the treatment sits on a plan, the plan item's session and the draft
quote line take the new price and surfaces; a locked plan refuses the edit.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.catalog.models import (
    TreatmentCatalogItem,
    TreatmentCategory,
    TreatmentOdontogramMapping,
    VatType,
)

PLANS = "/api/v1/treatment_plan/treatment-plans"


@pytest.fixture
async def setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    clinic = Clinic(
        id=uuid4(),
        name="Surface Clinic",
        tax_id="B17717717",
        address={"street": "a", "city": "b"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()
    db_session.add(ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="admin"))
    vat = VatType(clinic_id=clinic.id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db_session.add(vat)
    await db_session.flush()
    category = TreatmentCategory(clinic_id=clinic.id, key="rest", names={"es": "R"}, is_system=True)
    db_session.add(category)
    await db_session.flush()
    filling = TreatmentCatalogItem(
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="FILL",
        names={"es": "Empaste"},
        default_price=Decimal("50.00"),
        pricing_strategy="per_surface",
        treatment_scope="tooth",
        requires_surfaces=True,
        vat_type_id=vat.id,
    )
    db_session.add(filling)
    await db_session.flush()
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic.id,
            catalog_item_id=filling.id,
            odontogram_treatment_type="filling_composite",
            clinical_category="restauradora",
            visualization_rules=[],
            visualization_config={},
        )
    )
    await db_session.commit()

    r = await client.post(
        "/api/v1/patients", headers=auth_headers, json={"first_name": "Ana", "last_name": "Ruiz"}
    )
    return {"patient_id": r.json()["data"]["id"], "filling_id": str(filling.id)}


async def _planned_filling(client: AsyncClient, headers: dict, setup: dict) -> str:
    r = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=headers,
        json={
            "catalog_item_id": setup["filling_id"],
            "tooth_numbers": [16],
            "surfaces": ["O"],
            "status": "planned",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["price_snapshot"] == "50.00"
    return r.json()["data"]["id"]


async def _sync(db_session: AsyncSession) -> None:
    """Commit the test session and drop cached ORM state.

    Same harness note as ``test_plan_budget_lifecycle``: own-session
    handlers (patient_timeline) need the rows committed.
    """
    await db_session.commit()
    db_session.expire_all()


async def _plan_with(
    client: AsyncClient, headers: dict, setup: dict, treatment_id: str, db_session: AsyncSession
) -> tuple[str, str]:
    """Plan holding the treatment, confirmed so a draft quote exists."""
    r = await client.post(PLANS, headers=headers, json={"patient_id": setup["patient_id"]})
    assert r.status_code == 201, r.text
    plan_id = r.json()["data"]["id"]
    await _sync(db_session)
    r = await client.post(
        f"{PLANS}/{plan_id}/items", headers=headers, json={"treatment_id": treatment_id}
    )
    assert r.status_code == 201, r.text
    await _sync(db_session)
    r = await client.post(f"{PLANS}/{plan_id}/confirm", headers=headers)
    assert r.status_code == 200, r.text
    await _sync(db_session)
    return plan_id, r.json()["data"]["budget_id"]


async def _get(client: AsyncClient, headers: dict, url: str) -> dict:
    r = await client.get(url, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _lines(budget: dict) -> list[tuple[str, int, list[str]]]:
    return [(i["unit_price"], i["quantity"], i["surfaces"]) for i in budget["items"]]


def _sessions(plan: dict) -> list[tuple[str, str]]:
    return [(s["amount"], s["status"]) for item in plan["items"] for s in item["sessions"]]


@pytest.mark.asyncio
async def test_surface_edit_moves_plan_session_and_draft_quote_line(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    treatment_id = await _planned_filling(client, auth_headers, setup)
    plan_id, budget_id = await _plan_with(client, auth_headers, setup, treatment_id, db_session)
    budget = await _get(client, auth_headers, f"/api/v1/budget/budgets/{budget_id}")
    assert budget["status"] == "draft"
    assert _lines(budget) == [("50.00", 1, ["O"])]

    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"surfaces": ["M", "O", "D"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["price_snapshot"] == "150.00"

    budget = await _get(client, auth_headers, f"/api/v1/budget/budgets/{budget_id}")
    assert _lines(budget) == [("150.00", 1, ["M", "O", "D"])]
    assert Decimal(str(budget["total"])) == Decimal("150.00")
    plan = await _get(client, auth_headers, f"{PLANS}/{plan_id}")
    assert _sessions(plan) == [("150.00", "pending")]


@pytest.mark.asyncio
async def test_surface_edit_on_locked_plan_is_refused(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    treatment_id = await _planned_filling(client, auth_headers, setup)
    plan_id, budget_id = await _plan_with(client, auth_headers, setup, treatment_id, db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        headers=auth_headers,
        json={"send_email": False},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"surfaces": ["M", "O", "D"]},
    )
    assert r.status_code == 409, r.text
    assert r.json()["message"] == "Plan is locked by an active budget"

    # Production's ``get_db`` rolls the request back on the raised 409; the
    # test harness shares one session, so roll it back by hand.
    await db_session.rollback()
    db_session.expire_all()
    # Rolled back: the chart, the plan and the sent quote still agree.
    plan = await _get(client, auth_headers, f"{PLANS}/{plan_id}")
    assert plan["items"][0]["treatment"]["price_snapshot"] == "50.00"
    assert plan["items"][0]["treatment"]["teeth"][0]["surfaces"] == ["O"]
    assert _sessions(plan) == [("50.00", "pending")]
    budget = await _get(client, auth_headers, f"/api/v1/budget/budgets/{budget_id}")
    assert _lines(budget) == [("50.00", 1, ["O"])]

    # Edits that leave the surfaces alone still go through.
    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"notes": "revisar", "surfaces": ["O"]},
    )
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_surface_edit_on_unplanned_treatment_only_reprices(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    treatment_id = await _planned_filling(client, auth_headers, setup)
    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"surfaces": ["M", "O"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["price_snapshot"] == "100.00"


@pytest.mark.asyncio
async def test_surface_fix_on_performed_treatment_leaves_locked_plan_alone(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    treatment_id = await _planned_filling(client, auth_headers, setup)
    plan_id, budget_id = await _plan_with(client, auth_headers, setup, treatment_id, db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        headers=auth_headers,
        json={"send_email": False},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    r = await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    plan_before = _sessions(await _get(client, auth_headers, f"{PLANS}/{plan_id}"))

    # A clinical record correction: no 409, no plan or quote side effects.
    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"surfaces": ["M", "O", "D"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["teeth"][0]["surfaces"] == ["M", "O", "D"]
    await _sync(db_session)

    budget = await _get(client, auth_headers, f"/api/v1/budget/budgets/{budget_id}")
    assert budget["status"] == "sent"
    assert _lines(budget) == [("50.00", 1, ["O"])]
    assert _sessions(await _get(client, auth_headers, f"{PLANS}/{plan_id}")) == plan_before
