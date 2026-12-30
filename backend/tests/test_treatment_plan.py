"""Smoke tests for the treatment plan module after the Treatment refactor."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.budget.models import Budget
from app.modules.catalog.models import (
    TreatmentCatalogItem,
    TreatmentCategory,
    TreatmentOdontogramMapping,
    VatType,
)
from app.modules.treatment_plan.models import TreatmentPlan


async def _ensure_clinic_and_patient(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict[str, str]
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]

    clinic = Clinic(
        id=uuid4(),
        name="Plan Clinic",
        tax_id="B11111111",
        address={"street": "a", "city": "b"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()

    db_session.add(
        ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="dentist")
    )
    await db_session.commit()

    patient_resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers,
        json={"first_name": "Luis", "last_name": "Soto", "phone": "+34666333444"},
    )
    patient_id = patient_resp.json()["data"]["id"]

    return {"clinic_id": str(clinic.id), "user_id": user_id, "patient_id": patient_id}


async def _seed_catalog_crown(db_session: AsyncSession, clinic_id) -> str:
    vat = VatType(clinic_id=clinic_id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db_session.add(vat)
    await db_session.flush()
    cat = TreatmentCategory(clinic_id=clinic_id, key="rest", names={"es": "R"}, is_system=True)
    db_session.add(cat)
    await db_session.flush()
    crown = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=cat.id,
        internal_code="PLAN-CROWN",
        names={"es": "Corona"},
        default_price=Decimal("500.00"),
        pricing_strategy="flat",
        treatment_scope="tooth",
        vat_type_id=vat.id,
    )
    db_session.add(crown)
    await db_session.flush()
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic_id,
            catalog_item_id=crown.id,
            odontogram_treatment_type="crown",
            clinical_category="restauradora",
            visualization_rules=[],
            visualization_config={},
        )
    )
    await db_session.commit()
    return str(crown.id)


@pytest.fixture
async def setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    ctx = await _ensure_clinic_and_patient(db_session, client, auth_headers)
    ctx["crown_id"] = await _seed_catalog_crown(db_session, ctx["clinic_id"])
    return ctx


async def _create_treatment(
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
    tooth_number: int = 16,
) -> str:
    r = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": setup["crown_id"],
            "tooth_numbers": [tooth_number],
            "status": "planned",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


async def _create_plan_with_items(
    client: AsyncClient, auth_headers: dict, setup: dict, tooth_numbers: list[int]
) -> tuple[str, list[str]]:
    """Helper: create a plan and add N items (one per tooth). Returns (plan_id, item_ids)."""
    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Reorder plan"},
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["data"]["id"]

    item_ids: list[str] = []
    for tn in tooth_numbers:
        treatment_id = await _create_treatment(client, auth_headers, setup, tooth_number=tn)
        add = await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": treatment_id},
        )
        assert add.status_code == 201, add.text
        item_ids.append(add.json()["data"]["id"])
    return plan_id, item_ids


async def _sync(db_session: AsyncSession) -> None:
    """Commit the test session and drop cached ORM state.

    Event handlers (``on_budget_accepted``) run in their own session, so the
    rows created through the shared test session must be committed before
    the event fires and re-read after the handler commits.
    """
    await db_session.commit()
    db_session.expire_all()


async def _activate_plan(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, plan_id: str
) -> str:
    """draft → pending (confirm) → active (accept the provisioned budget). Returns budget_id.

    Completing items books money, so the backend refuses it until the plan
    is ``active`` (issue #167) — every completion test goes through here.
    """
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    budget_id = r.json()["data"]["budget_id"]
    assert budget_id
    await _sync(db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Rosa Vega", "relationship_to_patient": "patient"}},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    plan = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers
    )
    assert plan.json()["data"]["status"] == "active", plan.text
    return budget_id


@pytest.mark.asyncio
async def test_create_empty_plan(client: AsyncClient, auth_headers: dict, setup: dict) -> None:
    r = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Demo plan"},
    )
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["status"] == "draft"


@pytest.mark.asyncio
async def test_add_treatment_item_to_plan(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Demo"},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["treatment_id"] == treatment_id
    assert data["status"] == "pending"


@pytest.mark.asyncio
async def test_add_global_treatment_from_unmapped_item_to_plan(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """Round trip for non-tooth treatments (limpieza, primera visita...):
    unmapped global_mouth catalog item → Treatment ('other' fallback) → plan item."""
    cleaning = TreatmentCatalogItem(
        clinic_id=setup["clinic_id"],
        category_id=(
            await db_session.execute(
                select(TreatmentCategory.id).where(
                    TreatmentCategory.clinic_id == setup["clinic_id"]
                )
            )
        ).scalar_one(),
        internal_code="PLAN-CLEAN",
        names={"es": "Limpieza dental"},
        default_price=Decimal("60.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=(
            await db_session.execute(
                select(VatType.id).where(VatType.clinic_id == setup["clinic_id"])
            )
        ).scalar_one(),
    )
    db_session.add(cleaning)
    await db_session.commit()

    r = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": str(cleaning.id),
            "scope": "global_mouth",
            "status": "planned",
        },
    )
    assert r.status_code == 201, r.text
    treatment = r.json()["data"]
    assert treatment["clinical_type"] == "other"

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Higiene"},
    )
    plan_id = plan_resp.json()["data"]["id"]

    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment["id"]},
    )
    assert add.status_code == 201, add.text

    listing = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    assert listing.status_code == 200
    items = listing.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["treatment_id"] == treatment["id"]


async def _new_plan(client: AsyncClient, auth_headers: dict, setup: dict) -> dict:
    resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"]},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]


@pytest.mark.asyncio
async def test_unplanned_treatments_and_bulk_budget(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    from datetime import UTC, datetime

    from app.modules.odontogram.models import Treatment

    base = "/api/v1/treatment_plan/treatment-plans"
    listing = f"{base}/patient/{setup['patient_id']}/unplanned-treatments"
    await _create_plan_with_items(client, auth_headers, setup, [11])
    plan = await _new_plan(client, auth_headers, setup)
    ids = [await _create_treatment(client, auth_headers, setup, n) for n in (12, 13)]
    other = await client.post(
        "/api/v1/patients", headers=auth_headers, json={"first_name": "Test", "last_name": "Two"}
    )
    other_id = await _create_treatment(
        client, auth_headers, {**setup, "patient_id": other.json()["data"]["id"]}
    )
    other_clinic = Clinic(id=uuid4(), name="Other", tax_id="B22222222", address={})
    db_session.add(other_clinic)
    await db_session.flush()
    invalid = [other_id, str(uuid4())]
    for n, changes in enumerate(
        [
            {"status": "performed"},  # also the stored status for existing work
            {"deleted_at": datetime.now(UTC)},
            {"clinic_id": other_clinic.id},
        ],
        start=14,
    ):
        tid = await _create_treatment(client, auth_headers, setup, n)
        treatment = await db_session.get(Treatment, UUID(tid))
        for key, value in changes.items():
            setattr(treatment, key, value)
        await db_session.flush()
        invalid.append(tid)
    await _sync(db_session)

    rows = (await client.get(listing, headers=auth_headers)).json()["data"]
    assert [row["id"] for row in rows] == ids
    assert rows[0]["catalog_names"]["es"] == "Corona"
    assert rows[0]["tooth_numbers"] == [12]
    assert rows[0]["scope"] == "tooth"
    assert rows[0]["recorded_at"]
    assert Decimal(rows[0]["price_snapshot"]) == Decimal("500")

    detail = f"{base}/{plan['id']}"
    bulk = f"{detail}/items/bulk"
    for bad_id in invalid:
        r = await client.post(bulk, headers=auth_headers, json={"treatment_ids": [ids[0], bad_id]})
        assert r.status_code == 400, r.text
        db_session.expire_all()
        assert (await client.get(detail, headers=auth_headers)).json()["data"]["items"] == []

    r = await client.post(bulk, headers=auth_headers, json={"treatment_ids": ids})
    assert r.status_code == 201, r.text
    assert [item["treatment_id"] for item in r.json()["data"]] == ids
    assert all(len(item["sessions"]) == 1 for item in r.json()["data"])
    await _sync(db_session)
    assert (await client.get(listing, headers=auth_headers)).json()["data"] == []

    r = await client.post(f"{detail}/generate-budget", headers=auth_headers)
    assert r.status_code == 201, r.text
    budget_id = r.json()["data"]["budget_id"]
    await _sync(db_session)
    quote = await _quote_lines(client, auth_headers, budget_id)
    assert {line["treatment_id"] for line in quote["items"]} == set(ids)
    assert Decimal(quote["total"]) == Decimal("1000")

    # A late conflict rolls back the first addition and its draft quote line.
    extra = await _create_treatment(client, auth_headers, setup, 21)
    r = await client.post(bulk, headers=auth_headers, json={"treatment_ids": [extra, ids[0]]})
    assert r.status_code == 409, r.text
    assert r.json()["message"] == f"treatment_already_planned:{plan['plan_number']}"
    await _sync(db_session)
    assert len((await _quote_lines(client, auth_headers, budget_id))["items"]) == 2
    r = await client.post(bulk, headers=auth_headers, json={"treatment_ids": [extra]})
    assert r.status_code == 201, r.text
    await _sync(db_session)
    assert len((await _quote_lines(client, auth_headers, budget_id))["items"]) == 3


@pytest.mark.asyncio
async def test_bulk_add_rejects_repeated_treatment_ids(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan = await _new_plan(client, auth_headers, setup)
    tid = await _create_treatment(client, auth_headers, setup)
    url = f"/api/v1/treatment_plan/treatment-plans/{plan['id']}/items/bulk"

    response = await client.post(url, headers=auth_headers, json={"treatment_ids": [tid, tid]})
    assert response.status_code == 422, response.text
    assert response.json()["detail"][0]["loc"] == ["body", "treatment_ids"]

    # A corrected request can still add the treatment.
    retry = await client.post(url, headers=auth_headers, json={"treatment_ids": [tid]})
    assert retry.status_code == 201, retry.text


@pytest.mark.asyncio
async def test_bulk_add_locked_plan(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [11])
    await _activate_plan(client, auth_headers, db_session, plan_id)
    tid = await _create_treatment(client, auth_headers, setup)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/bulk",
        headers=auth_headers,
        json={"treatment_ids": [tid]},
    )
    assert r.status_code == 409, r.text
    assert "locked" in r.json()["message"]


@pytest.mark.asyncio
async def test_duplicate_treatment_id_rejected(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Re-adding a Treatment to the same plan is a 409, not an IntegrityError 500 (#1073)."""
    plan = await _new_plan(client, auth_headers, setup)
    treatment_id = await _create_treatment(client, auth_headers, setup)
    url = f"/api/v1/treatment_plan/treatment-plans/{plan['id']}/items"

    first = await client.post(url, headers=auth_headers, json={"treatment_id": treatment_id})
    assert first.status_code == 201, first.text

    second = await client.post(url, headers=auth_headers, json={"treatment_id": treatment_id})
    assert second.status_code == 409, second.text
    assert second.json()["message"] == f"treatment_already_planned:{plan['plan_number']}"

    # The session stayed usable and nothing was half-written.
    detail = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan['id']}", headers=auth_headers
    )
    assert [i["treatment_id"] for i in detail.json()["data"]["items"]] == [treatment_id]


@pytest.mark.asyncio
async def test_treatment_held_by_another_plan_rejected_naming_that_plan(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """A Treatment on another plan answers 409 naming that plan (#1073)."""
    holder = await _new_plan(client, auth_headers, setup)
    treatment_id = await _create_treatment(client, auth_headers, setup)
    added = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{holder['id']}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert added.status_code == 201, added.text

    other = await _new_plan(client, auth_headers, setup)
    resp = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{other['id']}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["message"] == f"treatment_already_planned:{holder['plan_number']}"


@pytest.mark.asyncio
async def test_add_item_race_backstop_maps_integrity_error(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A concurrent add that slips past the pre-check still ends as the domain error.

    The pre-check is blinded once so the INSERT hits
    ``uq_planned_item_treatment``; the savepoint must turn that into
    ``TreatmentAlreadyPlannedError`` and leave the session usable.
    """
    from uuid import UUID

    from app.modules.treatment_plan import service as tp_service

    plan = await _new_plan(client, auth_headers, setup)
    treatment_id = await _create_treatment(client, auth_headers, setup)
    added = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan['id']}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert added.status_code == 201, added.text

    real = tp_service._plan_number_holding
    calls = {"n": 0}

    async def blind_once(db, clinic_id, tid):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real(db, clinic_id, tid)

    monkeypatch.setattr(tp_service, "_plan_number_holding", blind_once)

    with pytest.raises(tp_service.TreatmentAlreadyPlannedError) as exc_info:
        await tp_service.TreatmentPlanService.add_item(
            db_session,
            UUID(setup["clinic_id"]),
            UUID(plan["id"]),
            {"treatment_id": UUID(treatment_id)},
        )
    assert exc_info.value.plan_number == plan["plan_number"]
    assert calls["n"] == 2
    # Savepoint rolled back only the failed INSERT: the session still works.
    assert (await db_session.execute(select(1))).scalar_one() == 1


# ---------------------------------------------------------------------------
# Reorder
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reorder_items_happy_path(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16, 15, 14])
    reversed_ids = list(reversed(item_ids))

    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder",
        headers=auth_headers,
        json={"item_ids": reversed_ids},
    )
    assert r.status_code == 200, r.text
    returned = [i["id"] for i in r.json()["data"]["items"]]
    assert returned == reversed_ids

    # Persistence: re-fetch.
    g = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    again = [i["id"] for i in g.json()["data"]["items"]]
    assert again == reversed_ids


@pytest.mark.asyncio
async def test_reorder_rejects_missing_item(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16, 15])
    # Drop one.
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder",
        headers=auth_headers,
        json={"item_ids": [item_ids[0]]},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_reorder_rejects_foreign_item(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    from uuid import uuid4

    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16, 15])
    bogus = str(uuid4())
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder",
        headers=auth_headers,
        json={"item_ids": [item_ids[0], bogus]},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_reorder_rejects_duplicate_ids(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16, 15])
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder",
        headers=auth_headers,
        json={"item_ids": [item_ids[0], item_ids[0]]},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_reorder_unknown_plan_returns_404(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    from uuid import uuid4

    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{uuid4()}/items/reorder",
        headers=auth_headers,
        json={"item_ids": []},
    )
    assert r.status_code == 404


# -----------------------------------------------------------------------------
# Orphan cleanup on terminal plan states (archive / cancel)
# -----------------------------------------------------------------------------


async def _treatment_is_deleted(
    client: AsyncClient, auth_headers: dict, patient_id: str, treatment_id: str
) -> bool:
    """Check whether a Treatment is soft-deleted by looking for it in the odontogram list."""
    r = await client.get(
        f"/api/v1/odontogram/patients/{patient_id}/treatments",
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    active_ids = {t["id"] for t in r.json()["data"]}
    return treatment_id not in active_ids


@pytest.mark.asyncio
async def test_delete_plan_removes_planned_treatments_from_odontogram(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Archiving a plan via DELETE soft-deletes its planned Treatments."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16, 15])

    # Snapshot treatment ids from the plan items
    plan_resp = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    treatment_ids = [i["treatment"]["id"] for i in plan_resp.json()["data"]["items"]]
    assert len(treatment_ids) == 2

    # Archive plan
    r = await client.delete(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    assert r.status_code == 204, r.text

    # Both planned treatments should be gone from the odontogram
    for tid in treatment_ids:
        assert await _treatment_is_deleted(client, auth_headers, setup["patient_id"], tid), (
            f"treatment {tid} should be soft-deleted"
        )


@pytest.mark.asyncio
async def test_delete_confirmed_and_active_plans(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """A confirmed or active plan can be deleted; its open quote is withdrawn."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    r = await client.post(f"{base}/{plan_id}/confirm", headers=auth_headers, json={})
    assert r.status_code == 200, r.text
    budget_id = await _send_plan_budget(client, auth_headers, plan_id)

    r = await client.get(f"{base}/{plan_id}/deletion-preview", headers=auth_headers)
    assert r.json()["data"]["blockers"] == []
    r = await client.delete(f"{base}/{plan_id}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert (await client.get(f"{base}/{plan_id}", headers=auth_headers)).status_code == 404
    r = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert r.json()["data"]["status"] == "cancelled"

    active_id, _ = await _create_plan_with_items(client, auth_headers, setup, [15])
    await _activate_plan(client, auth_headers, db_session, active_id)
    # Activation needs an accepted quote, which blocks deletion until it is cancelled.
    r = await client.delete(f"{base}/{active_id}", headers=auth_headers)
    assert r.status_code == 409, r.text
    active = await db_session.get(TreatmentPlan, UUID(active_id))
    await db_session.refresh(active, ["budget"])
    active.budget.status = "cancelled"
    await db_session.commit()
    r = await client.delete(f"{base}/{active_id}", headers=auth_headers)
    assert r.status_code == 204, r.text


@pytest.mark.asyncio
async def test_delete_refuses_finished_plans_and_accepted_quotes(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """A completed plan or one with an accepted quote answers 409 with its blocker."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    await _activate_plan(client, auth_headers, db_session, plan_id)
    plan = await db_session.get(TreatmentPlan, UUID(plan_id))
    plan.status = "completed"
    await db_session.commit()
    r = await client.get(f"{base}/{plan_id}/deletion-preview", headers=auth_headers)
    assert "status" in r.json()["data"]["blockers"]
    r = await client.delete(f"{base}/{plan_id}", headers=auth_headers)
    assert r.status_code == 409, r.text

    plan.status = "active"
    await db_session.commit()
    budget = Budget(
        clinic_id=plan.clinic_id,
        patient_id=plan.patient_id,
        created_by=plan.created_by,
        budget_number=f"B-{uuid4()}",
        valid_from=date.today(),
        status="accepted",
    )
    db_session.add(budget)
    await db_session.flush()
    plan.budget_id = budget.id
    await db_session.commit()
    r = await client.get(f"{base}/{plan_id}/deletion-preview", headers=auth_headers)
    assert r.json()["data"]["blockers"] == ["budget_accepted"]
    r = await client.delete(f"{base}/{plan_id}", headers=auth_headers)
    assert r.status_code == 409, r.text
    assert (await client.get(f"{base}/{plan_id}", headers=auth_headers)).status_code == 200


@pytest.mark.asyncio
async def test_delete_draft_plan_withdraws_its_open_quote(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """A quote generated from a draft plan cannot be signed once the plan is deleted (#1565)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    r = await client.post(f"{base}/{plan_id}/generate-budget", headers=auth_headers)
    assert r.status_code == 201, r.text
    budget_id = await _send_plan_budget(client, auth_headers, plan_id)
    plan = (await client.get(f"{base}/{plan_id}", headers=auth_headers)).json()["data"]
    assert plan["status"] == "draft"

    r = await client.delete(f"{base}/{plan_id}", headers=auth_headers)
    assert r.status_code == 204, r.text
    await _sync(db_session)

    r = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert r.json()["data"]["status"] == "cancelled"
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Rosa Vega", "relationship_to_patient": "patient"}},
    )
    assert r.status_code >= 400, r.text


@pytest.mark.asyncio
async def test_delete_refuses_a_draft_plan_with_an_accepted_quote(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """Closing keeps an accepted quote; deleting would orphan it, so it is refused (#1565)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)
    r = await client.post(
        f"{base}/{plan_id}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{base}/{plan_id}/reactivate", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "draft"

    r = await client.delete(f"{base}/{plan_id}", headers=auth_headers)
    assert r.status_code == 409, r.text
    assert "accepted" in r.json()["message"]
    assert (await client.get(f"{base}/{plan_id}", headers=auth_headers)).status_code == 200
    r = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert r.json()["data"]["status"] == "accepted"


@pytest.mark.asyncio
async def test_delete_plan_keeps_performed_treatments(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Archiving a plan preserves Treatments that were already performed."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16, 15])

    plan_resp = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    items = plan_resp.json()["data"]["items"]
    treatment_ids = [i["treatment"]["id"] for i in items]
    performed_id, planned_id = treatment_ids[0], treatment_ids[1]

    # Mark first treatment as performed
    r = await client.patch(
        f"/api/v1/odontogram/treatments/{performed_id}/perform",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text

    # Archive plan
    r = await client.delete(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    assert r.status_code == 204, r.text

    # Performed survives, planned removed
    assert not await _treatment_is_deleted(
        client, auth_headers, setup["patient_id"], performed_id
    ), "performed treatment must be preserved"
    assert await _treatment_is_deleted(client, auth_headers, setup["patient_id"], planned_id), (
        "planned treatment must be soft-deleted"
    )


@pytest.mark.asyncio
async def test_reactivate_restores_what_closing_removed(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Closing drops planned treatments from the chart, reactivating brings them back (#1034)."""
    plans = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16, 15])
    r = await client.get(f"{plans}/{plan_id}", headers=auth_headers)
    treatment_ids = [i["treatment"]["id"] for i in r.json()["data"]["items"]]
    pid = setup["patient_id"]
    # Removed by hand before closing: not closing's to restore.
    by_hand = await _create_treatment(client, auth_headers, setup, tooth_number=14)
    r = await client.post(
        f"{plans}/{plan_id}/items", headers=auth_headers, json={"treatment_id": by_hand}
    )
    assert r.status_code == 201, r.text
    r = await client.delete(f"/api/v1/odontogram/treatments/{by_hand}", headers=auth_headers)
    assert r.status_code == 204, r.text

    r = await client.post(
        f"{plans}/{plan_id}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert r.status_code == 200, r.text
    for tid in treatment_ids:
        assert await _treatment_is_deleted(client, auth_headers, pid, tid)

    r = await client.post(f"{plans}/{plan_id}/reactivate", headers=auth_headers)
    assert r.status_code == 200, r.text
    for tid in treatment_ids:
        assert not await _treatment_is_deleted(client, auth_headers, pid, tid)
    assert await _treatment_is_deleted(client, auth_headers, pid, by_hand)


@pytest.mark.asyncio
async def test_reopening_through_the_status_route_restores_too(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """``PATCH /status`` is the third way out of closed (#1034)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    r = await client.get(f"{base}/{plan_id}", headers=auth_headers)
    treatment_id = r.json()["data"]["items"][0]["treatment"]["id"]
    r = await client.post(
        f"{base}/{plan_id}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert r.status_code == 200, r.text
    r = await client.patch(
        f"{base}/{plan_id}/status", headers=auth_headers, json={"status": "draft"}
    )
    assert r.status_code == 200, r.text
    assert not await _treatment_is_deleted(client, auth_headers, setup["patient_id"], treatment_id)


# -----------------------------------------------------------------------------
# Lock / unlock on budget generation
# -----------------------------------------------------------------------------


async def _send_plan_budget(client: AsyncClient, auth_headers: dict, plan_id: str) -> str:
    """Fetch the plan's linked budget and mark it as sent (manual delivery)."""
    r = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    budget_id = r.json()["data"]["budget_id"]
    assert budget_id, "confirm should have created a draft budget"

    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        headers=auth_headers,
        json={"send_email": False},
    )
    assert r.status_code == 200, r.text
    return budget_id


@pytest.mark.asyncio
async def test_add_item_allowed_on_draft_budget_blocked_once_sent(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """A draft budget does not lock the plan; sending it does.

    The draft never left the clinic, so the plan stays editable and the
    budget module mirrors the edit into the draft. Once the budget is
    sent it becomes a patient-facing contract — 409 from then on.
    """
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])

    # Confirm the plan (auto-creates a draft budget).
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm",
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text

    # Draft budget → still editable (Telegram report: users had to
    # accept the quote just to keep choosing treatments).
    new_treatment_id = await _create_treatment(client, auth_headers, setup, tooth_number=15)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": new_treatment_id},
    )
    assert r.status_code in (200, 201), r.text

    # Sent budget → locked.
    await _send_plan_budget(client, auth_headers, plan_id)
    another_treatment_id = await _create_treatment(client, auth_headers, setup, tooth_number=14)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": another_treatment_id},
    )
    assert r.status_code == 409, r.text


@pytest.mark.asyncio
async def test_remove_item_allowed_on_draft_budget_blocked_once_sent(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16, 15])

    await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/status",
        headers=auth_headers,
        json={"status": "active"},
    )
    await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/generate-budget",
        headers=auth_headers,
    )

    # Draft budget → removal allowed.
    r = await client.delete(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_ids[0]}",
        headers=auth_headers,
    )
    assert r.status_code in (200, 204), r.text

    # Sent budget → locked.
    await _send_plan_budget(client, auth_headers, plan_id)
    r = await client.delete(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_ids[1]}",
        headers=auth_headers,
    )
    assert r.status_code == 409, r.text


@pytest.mark.asyncio
async def test_cancel_plan_removes_planned_treatments(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Closing an active plan cleans up its orphaned planned Treatments.

    Workflow rework: draft → pending → active → closed (cancelled_by_clinic).
    """
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    plan_resp = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    treatment_brief = plan_resp.json()["data"]["items"][0]["treatment"]
    treatment_id = treatment_brief["id"]
    # The nested brief carries the treatment notes (migrated treatments keep
    # their legacy label there — issue #184).
    assert "notes" in treatment_brief

    # draft → pending (auto-creates draft budget)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm",
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text

    # pending → active (admin override via patch /status, would normally come from
    # the budget acceptance event; tests do that path explicitly).
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/status",
        headers=auth_headers,
        json={"status": "active"},
    )
    assert r.status_code == 200, r.text

    # active → closed (cancelled by clinic)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic", "closure_note": "moved abroad"},
    )
    assert r.status_code == 200, r.text
    # Closure metadata is part of the response so the reactivate dialog can
    # show the previous reason (issue #184).
    closed = r.json()["data"]
    assert closed["status"] == "closed"
    assert closed["closure_reason"] == "cancelled_by_clinic"
    assert closed["closure_note"] == "moved abroad"
    assert closed["closed_at"] is not None

    assert await _treatment_is_deleted(client, auth_headers, setup["patient_id"], treatment_id)


# ---------------------------------------------------------------------------
# Per-item assigned professional (doctor por tratamiento)
# ---------------------------------------------------------------------------


async def _add_professional(
    db_session: AsyncSession,
    clinic_id: str,
    email: str,
    role: str = "dentist",
) -> str:
    """Create a User + ClinicMembership for tests that need extra doctors."""
    from app.core.auth.models import User
    from app.core.auth.service import hash_password

    user = User(
        id=uuid4(),
        email=email,
        password_hash=hash_password("TestPass123"),
        first_name="Dr",
        last_name=email.split("@")[0],
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic_id, role=role))
    await db_session.commit()
    return str(user.id)


@pytest.mark.asyncio
async def test_add_item_inherits_plan_doctor(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_id = await _add_professional(db_session, setup["clinic_id"], "doc-a@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={
            "patient_id": setup["patient_id"],
            "title": "Inherit",
            "assigned_professional_id": doctor_id,
        },
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["assigned_professional_id"] == doctor_id


@pytest.mark.asyncio
async def test_add_item_with_explicit_doctor_overrides_plan(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_a = await _add_professional(db_session, setup["clinic_id"], "doc-a2@test.com")
    doctor_b = await _add_professional(db_session, setup["clinic_id"], "doc-b@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={
            "patient_id": setup["patient_id"],
            "assigned_professional_id": doctor_a,
        },
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id, "assigned_professional_id": doctor_b},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["assigned_professional_id"] == doctor_b


@pytest.mark.asyncio
async def test_add_item_plan_without_doctor_yields_null(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"]},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["assigned_professional_id"] is None


@pytest.mark.asyncio
async def test_add_item_rejects_user_not_in_clinic(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    # User exists but has no membership in our clinic.
    from app.core.auth.models import User
    from app.core.auth.service import hash_password

    other = User(
        id=uuid4(),
        email="not-here@test.com",
        password_hash=hash_password("TestPass123"),
        first_name="Foreign",
        last_name="Doc",
        is_active=True,
    )
    db_session.add(other)
    await db_session.commit()

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"]},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id, "assigned_professional_id": str(other.id)},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_update_item_doctor_can_be_unset_to_null(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_id = await _add_professional(db_session, setup["clinic_id"], "doc-c@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "assigned_professional_id": doctor_id},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)

    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    item_id = add.json()["data"]["id"]

    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}",
        headers=auth_headers,
        json={"assigned_professional_id": None},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["assigned_professional_id"] is None


@pytest.mark.asyncio
async def test_update_plan_cascade_reassigns_matching_pending(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_a = await _add_professional(db_session, setup["clinic_id"], "doc-cas-a@test.com")
    doctor_b = await _add_professional(db_session, setup["clinic_id"], "doc-cas-b@test.com")
    doctor_c = await _add_professional(db_session, setup["clinic_id"], "doc-cas-c@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "assigned_professional_id": doctor_a},
    )
    plan_id = plan_resp.json()["data"]["id"]

    # Two items inherit doctor_a, one explicit override to doctor_b.
    t1 = await _create_treatment(client, auth_headers, setup, tooth_number=16)
    t2 = await _create_treatment(client, auth_headers, setup, tooth_number=15)
    t3 = await _create_treatment(client, auth_headers, setup, tooth_number=14)

    i1 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t1},
        )
    ).json()["data"]["id"]
    i2 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t2, "assigned_professional_id": doctor_b},
        )
    ).json()["data"]["id"]
    i3 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t3},
        )
    ).json()["data"]["id"]

    # Move plan doctor a → c with cascade.
    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
        json={"assigned_professional_id": doctor_c, "reassign_pending_items": True},
    )
    assert r.status_code == 200, r.text

    detail = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    by_id = {i["id"]: i for i in detail.json()["data"]["items"]}
    assert by_id[i1]["assigned_professional_id"] == doctor_c
    assert by_id[i2]["assigned_professional_id"] == doctor_b  # override survives
    assert by_id[i3]["assigned_professional_id"] == doctor_c


@pytest.mark.asyncio
async def test_update_plan_without_cascade_flag_leaves_items(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_a = await _add_professional(db_session, setup["clinic_id"], "doc-nc-a@test.com")
    doctor_c = await _add_professional(db_session, setup["clinic_id"], "doc-nc-c@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "assigned_professional_id": doctor_a},
    )
    plan_id = plan_resp.json()["data"]["id"]
    t1 = await _create_treatment(client, auth_headers, setup)
    i1 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t1},
        )
    ).json()["data"]["id"]

    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
        json={"assigned_professional_id": doctor_c},  # no flag
    )
    assert r.status_code == 200

    detail = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    items = {i["id"]: i for i in detail.json()["data"]["items"]}
    assert items[i1]["assigned_professional_id"] == doctor_a


@pytest.mark.asyncio
async def test_update_plan_cascade_skips_completed_items(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    doctor_a = await _add_professional(db_session, setup["clinic_id"], "doc-sk-a@test.com")
    doctor_c = await _add_professional(db_session, setup["clinic_id"], "doc-sk-c@test.com")

    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "assigned_professional_id": doctor_a},
    )
    plan_id = plan_resp.json()["data"]["id"]
    t1 = await _create_treatment(client, auth_headers, setup, tooth_number=16)
    t2 = await _create_treatment(client, auth_headers, setup, tooth_number=15)

    i1 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t1},
        )
    ).json()["data"]["id"]
    i2 = (
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t2},
        )
    ).json()["data"]["id"]

    await _activate_plan(client, auth_headers, db_session, plan_id)

    # Complete item 1.
    c = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{i1}/complete",
        headers=auth_headers,
        json={"completed_without_appointment": True},
    )
    assert c.status_code == 200, c.text

    # Cascade: i1 should keep doctor_a (completed); i2 should switch to doctor_c.
    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
        json={"assigned_professional_id": doctor_c, "reassign_pending_items": True},
    )
    assert r.status_code == 200, r.text

    detail = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    items = {i["id"]: i for i in detail.json()["data"]["items"]}
    assert items[i1]["assigned_professional_id"] == doctor_a
    assert items[i2]["assigned_professional_id"] == doctor_c


@pytest.mark.asyncio
async def test_treatment_added_event_carries_assigned_professional(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    from app.core.events import event_bus

    captured: list[dict] = []

    def _spy(payload: dict) -> None:
        captured.append(payload)

    event_bus.subscribe("treatment_plan.treatment_added", _spy)
    try:
        doctor_id = await _add_professional(db_session, setup["clinic_id"], "doc-event@test.com")
        plan_resp = await client.post(
            "/api/v1/treatment_plan/treatment-plans",
            headers=auth_headers,
            json={
                "patient_id": setup["patient_id"],
                "assigned_professional_id": doctor_id,
            },
        )
        plan_id = plan_resp.json()["data"]["id"]
        treatment_id = await _create_treatment(client, auth_headers, setup)

        r = await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": treatment_id},
        )
        assert r.status_code == 201, r.text
    finally:
        event_bus.unsubscribe("treatment_plan.treatment_added", _spy)

    assert captured, "treatment_added event was not published"
    assert captured[-1]["assigned_professional_id"] == doctor_id


@pytest.mark.asyncio
async def test_change_item_doctor_works_when_plan_is_locked(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    """Doctor reassignment bypasses the plan-lock guard.

    Reassigning who performs a treatment doesn't change the patient-facing
    contract, so it must stay possible even after the plan is confirmed and
    its budget is active.
    """
    doctor_b = await _add_professional(db_session, setup["clinic_id"], "doc-lock-b@test.com")

    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16])
    item_id = item_ids[0]

    # Confirm + activate + send the budget → plan ends up locked.
    # (A draft budget no longer locks — the contract starts at `sent`.)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm",
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/status",
        headers=auth_headers,
        json={"status": "active"},
    )
    assert r.status_code == 200, r.text
    await _send_plan_budget(client, auth_headers, plan_id)

    # Sanity: a structural change on the same item is still rejected.
    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}",
        headers=auth_headers,
        json={"notes": "blocked by lock"},
    )
    assert r.status_code == 409, r.text

    # But the doctor change goes through.
    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}",
        headers=auth_headers,
        json={"assigned_professional_id": doctor_b},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["assigned_professional_id"] == doctor_b


@pytest.mark.asyncio
async def test_change_doctor_rejected_on_completed_item(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    setup: dict,
) -> None:
    """Once an item is completed, the planned doctor is frozen.

    ``completed_by`` is the source of truth for "who did it" after the fact;
    rewriting ``assigned_professional_id`` post-completion would distort
    clinical history.
    """
    doctor_b = await _add_professional(db_session, setup["clinic_id"], "doc-comp-b@test.com")

    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16])
    item_id = item_ids[0]
    await _activate_plan(client, auth_headers, db_session, plan_id)

    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete",
        headers=auth_headers,
        json={"completed_without_appointment": True},
    )
    assert r.status_code == 200, r.text

    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}",
        headers=auth_headers,
        json={"assigned_professional_id": doctor_b},
    )
    assert r.status_code == 400, r.text


# ---------------------------------------------------------------------------
# Multi-session billing
# ---------------------------------------------------------------------------


async def _seed_catalog_crown_with_sessions(db_session: AsyncSession, clinic_id) -> str:
    """Seed a catalog item with a 2-session template (200€ + 600€ = 800€)."""
    from app.modules.catalog.models import CatalogItemSession

    vat = VatType(clinic_id=clinic_id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db_session.add(vat)
    await db_session.flush()
    cat = TreatmentCategory(clinic_id=clinic_id, key="restMS", names={"es": "R"}, is_system=True)
    db_session.add(cat)
    await db_session.flush()
    crown = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=cat.id,
        internal_code="CROWN-MS",
        names={"es": "Corona multi-sesión"},
        default_price=Decimal("800.00"),
        pricing_strategy="flat",
        treatment_scope="tooth",
        vat_type_id=vat.id,
    )
    db_session.add(crown)
    await db_session.flush()
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic_id,
            catalog_item_id=crown.id,
            odontogram_treatment_type="crown",
            clinical_category="restauradora",
            visualization_rules=[],
            visualization_config={},
        )
    )
    db_session.add_all(
        [
            CatalogItemSession(
                catalog_item_id=crown.id,
                sequence=1,
                labels={"es": "Toma de medidas"},
                default_price=Decimal("200.00"),
            ),
            CatalogItemSession(
                catalog_item_id=crown.id,
                sequence=2,
                labels={"es": "Colocación"},
                default_price=Decimal("600.00"),
            ),
        ]
    )
    await db_session.commit()
    return str(crown.id)


@pytest.fixture
async def setup_multi_session(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    ctx = await _ensure_clinic_and_patient(db_session, client, auth_headers)
    ctx["crown_ms_id"] = await _seed_catalog_crown_with_sessions(db_session, ctx["clinic_id"])
    return ctx


async def _add_multi_session_item(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    ctx: dict,
    *,
    activate: bool = True,
) -> tuple[str, str, list[dict]]:
    """Create a plan + a treatment from the MS catalog item, add it, activate the plan.

    Returns (plan_id, item_id, sessions) — sessions as snapshotted at add time.
    """
    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": ctx["patient_id"], "title": "MS"},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_resp = await client.post(
        f"/api/v1/odontogram/patients/{ctx['patient_id']}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": ctx["crown_ms_id"],
            "tooth_numbers": [16],
            "status": "planned",
        },
    )
    treatment_id = treatment_resp.json()["data"]["id"]
    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert add.status_code == 201, add.text
    item = add.json()["data"]
    if activate:
        await _activate_plan(client, auth_headers, db_session, plan_id)
    return plan_id, item["id"], item["sessions"]


@pytest.mark.asyncio
async def test_add_item_snapshots_catalog_sessions(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Catalog template with 2 sessions creates 2 plan item sessions."""
    _, _, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    assert len(sessions) == 2
    assert [s["sequence"] for s in sessions] == [1, 2]
    assert sessions[0]["label"] == "Toma de medidas"
    assert float(sessions[0]["amount"]) == 200.00
    assert sessions[1]["label"] == "Colocación"
    assert float(sessions[1]["amount"]) == 600.00
    assert all(s["status"] == "pending" for s in sessions)


@pytest.mark.asyncio
async def test_add_item_without_catalog_template_creates_single_session(
    client: AsyncClient, auth_headers: dict, setup: dict
):
    """Item from a catalog item without sessions falls back to one session."""
    plan_resp = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"]},
    )
    plan_id = plan_resp.json()["data"]["id"]
    treatment_id = await _create_treatment(client, auth_headers, setup)
    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    sessions = add.json()["data"]["sessions"]
    assert len(sessions) == 1
    assert float(sessions[0]["amount"]) == 500.00


@pytest.mark.asyncio
async def test_complete_first_session_does_not_finalize_item(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Completing 1/2 sessions leaves item pending and emits the session event only."""
    from app.core.events import event_bus

    events: list[dict] = []

    async def _capture(payload: dict) -> None:
        events.append(payload)

    event_bus.subscribe("treatment_plan.item_session_completed", _capture)
    event_bus.subscribe("treatment_plan.treatment_completed", _capture)
    try:
        plan_id, item_id, sessions = await _add_multi_session_item(
            client, auth_headers, db_session, setup_multi_session
        )
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[0]['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["status"] == "pending"
        completed = [s for s in data["sessions"] if s["status"] == "completed"]
        assert len(completed) == 1
        # Session-completed event fired; treatment_completed must NOT have fired yet.
        session_events = [e for e in events if "session_id" in e]
        treatment_events = [e for e in events if "treatment_category_key" in e]
        assert len(session_events) == 1
        assert session_events[0]["amount"] == "200.00"
        assert treatment_events == []
    finally:
        event_bus.unsubscribe("treatment_plan.item_session_completed", _capture)
        event_bus.unsubscribe("treatment_plan.treatment_completed", _capture)


@pytest.mark.asyncio
async def test_complete_last_session_finalizes_item(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Completing the final pending session flips the item to completed and fires treatment_completed."""
    from app.core.events import event_bus

    events: list[dict] = []

    async def _capture(payload: dict) -> None:
        events.append(payload)

    event_bus.subscribe("treatment_plan.treatment_completed", _capture)
    try:
        plan_id, item_id, sessions = await _add_multi_session_item(
            client, auth_headers, db_session, setup_multi_session
        )
        for s in sessions:
            r = await client.patch(
                f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{s['id']}/complete",
                headers=auth_headers,
                json={},
            )
            assert r.status_code == 200, r.text
        item = r.json()["data"]
        assert item["status"] == "completed"
        assert len(events) == 1  # treatment_completed fires exactly once
    finally:
        event_bus.unsubscribe("treatment_plan.treatment_completed", _capture)


@pytest.mark.asyncio
async def test_cancel_session_blocks_earned(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Cancelled sessions do not fire the session_completed event."""
    from app.core.events import event_bus

    session_events: list[dict] = []

    async def _capture(payload: dict) -> None:
        session_events.append(payload)

    event_bus.subscribe("treatment_plan.item_session_completed", _capture)
    try:
        plan_id, item_id, sessions = await _add_multi_session_item(
            client, auth_headers, db_session, setup_multi_session
        )
        # Cancel the 2nd session, complete the 1st
        cancel = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[1]['id']}/cancel",
            headers=auth_headers,
            json={},
        )
        assert cancel.status_code == 200, cancel.text
        complete = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[0]['id']}/complete",
            headers=auth_headers,
            json={},
        )
        item = complete.json()["data"]
        # Item finalizes since all sessions are terminal and one is completed
        assert item["status"] == "completed"
        # Only the completed session fired an earned event; cancelled didn't
        assert len(session_events) == 1
    finally:
        event_bus.unsubscribe("treatment_plan.item_session_completed", _capture)


@pytest.mark.asyncio
async def test_cancelling_last_session_on_draft_plan_returns_409(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """A draft plan must not allow cancelling its last pending session."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )

    url = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    first_response = await client.patch(
        f"{url}/{sessions[0]['id']}/cancel",
        headers=auth_headers,
        json={},
    )
    assert first_response.status_code == 200, first_response.text

    last_response = await client.patch(
        f"{url}/{sessions[1]['id']}/cancel",
        headers=auth_headers,
        json={},
    )
    assert last_response.status_code == 409, last_response.text
    assert "non-active plan" in last_response.json()["message"].lower()
    assert "remove the item" in last_response.json()["message"].lower()


@pytest.mark.asyncio
async def test_cancelling_last_session_on_pending_plan_returns_409(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """A confirmed but non-active plan must reject cancelling its last pending session."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )

    confirm = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm",
        headers=auth_headers,
    )
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["data"]["status"] == "pending"

    url = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    first_response = await client.patch(
        f"{url}/{sessions[0]['id']}/cancel",
        headers=auth_headers,
        json={},
    )
    assert first_response.status_code == 200, first_response.text

    last_response = await client.patch(
        f"{url}/{sessions[1]['id']}/cancel",
        headers=auth_headers,
        json={},
    )
    assert last_response.status_code == 409, last_response.text
    assert "non-active plan" in last_response.json()["message"].lower()
    assert "remove the item" in last_response.json()["message"].lower()


@pytest.mark.asyncio
async def test_cancelling_all_sessions_cancels_item(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Cancelling every session cancels the item without earning treatment."""
    from uuid import UUID

    from app.modules.odontogram.models import Treatment

    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)

    for session in sessions:
        response = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{session['id']}/cancel",
            headers=auth_headers,
            json={},
        )
        assert response.status_code == 200, response.text

    item = response.json()["data"]
    assert item["status"] == "cancelled"
    assert all(session["status"] == "cancelled" for session in item["sessions"])

    plan_response = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
        headers=auth_headers,
    )
    assert plan_response.status_code == 200, plan_response.text
    assert plan_response.json()["data"]["status"] == "completed"

    earned = await _earned_by_session(db_session, treatment_id)
    assert earned == {}

    treatment = await db_session.get(Treatment, UUID(treatment_id))
    assert treatment is not None
    assert treatment.deleted_at is not None
    assert await _treatment_is_deleted(
        client, auth_headers, setup_multi_session["patient_id"], treatment_id
    )

    perform = await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform",
        headers=auth_headers,
        json={},
    )
    assert perform.status_code == 404, perform.text


@pytest.mark.asyncio
async def test_cancelled_item_is_excluded_from_plan_list_total(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """Cancelled items remain counted but contribute zero to the plan-list total."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    await _activate_plan(client, auth_headers, db_session, plan_id)

    for session in sessions:
        response = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
            f"/sessions/{session['id']}/cancel",
            headers=auth_headers,
            json={},
        )
        assert response.status_code == 200, response.text

    listing = await client.get(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        params={"patient_id": setup_multi_session["patient_id"]},
    )
    assert listing.status_code == 200, listing.text

    plan = next(entry for entry in listing.json()["data"] if entry["id"] == plan_id)
    assert plan["item_count"] == 1
    assert plan["cancelled_count"] == 1
    assert Decimal(str(plan["total"])) == Decimal("0")


@pytest.mark.asyncio
async def test_cancelling_item_keeps_accepted_quote_unchanged(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """Cancelling an active plan item must not modify its accepted quote."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)

    before_response = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert before_response.status_code == 200, before_response.text
    before = before_response.json()["data"]
    assert before["status"] == "accepted"

    for session in sessions:
        cancelled = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
            f"/sessions/{session['id']}/cancel",
            headers=auth_headers,
            json={},
        )
        assert cancelled.status_code == 200, cancelled.text

    after_response = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert after_response.status_code == 200, after_response.text
    after = after_response.json()["data"]

    assert after["status"] == before["status"] == "accepted"
    assert Decimal(str(after["total"])) == Decimal(str(before["total"]))
    assert [(item["id"], item["line_total"]) for item in after["items"]] == [
        (item["id"], item["line_total"]) for item in before["items"]
    ]


@pytest.mark.asyncio
async def test_legacy_complete_endpoint_advances_next_session(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Legacy PATCH /items/{id}/complete completes the next pending session."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    item = r.json()["data"]
    assert item["status"] == "pending"
    assert sum(1 for s in item["sessions"] if s["status"] == "completed") == 1


@pytest.mark.asyncio
async def test_edit_completed_session_rejected(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Edits on completed sessions are refused (400)."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[0]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    r = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[0]['id']}",
        headers=auth_headers,
        json={"label": "Cambio", "amount": 250.00},
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_finalize_suppresses_performed_price(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Regression: finalizing a sessioned item must NOT re-publish the full price.

    Each session already booked its amount via ``item_session_completed``;
    a ``unit_price`` on the finalizing ``odontogram.treatment.performed``
    event would double-charge the patient (2× the treatment price).
    """
    from app.core.events import event_bus

    performed_events: list[dict] = []
    session_events: list[dict] = []

    async def _capture_performed(payload: dict) -> None:
        performed_events.append(payload)

    async def _capture_session(payload: dict) -> None:
        session_events.append(payload)

    event_bus.subscribe("odontogram.treatment.performed", _capture_performed)
    event_bus.subscribe("treatment_plan.item_session_completed", _capture_session)
    try:
        plan_id, item_id, sessions = await _add_multi_session_item(
            client, auth_headers, db_session, setup_multi_session
        )
        for s in sessions:
            r = await client.patch(
                f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{s['id']}/complete",
                headers=auth_headers,
                json={},
            )
            assert r.status_code == 200, r.text
        # The sessions carried the money: 200 + 600 = full price.
        assert [e["amount"] for e in session_events] == ["200.00", "600.00"]
        # Finalization fired performed exactly once, with the price suppressed.
        assert len(performed_events) == 1
        assert performed_events[0]["unit_price"] is None
    finally:
        # unsubscribe (not _handlers.pop) — pop would also remove the
        # module handlers registered at startup and poison later tests.
        event_bus.unsubscribe("odontogram.treatment.performed", _capture_performed)
        event_bus.unsubscribe("treatment_plan.item_session_completed", _capture_session)


@pytest.mark.asyncio
async def test_odontogram_perform_first_cancels_pending_sessions(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """Odontogram-first completion books the full price once and closes the session path.

    Performing the treatment directly on the odontogram publishes the
    full ``unit_price`` (NULL-session earned row). The plan item's
    pending sessions must flip to cancelled — completing one later
    would book the same money a second time.
    """
    from app.core.events import event_bus

    performed_events: list[dict] = []

    async def _capture(payload: dict) -> None:
        performed_events.append(payload)

    event_bus.subscribe("odontogram.treatment.performed", _capture)
    try:
        plan_id, item_id, sessions = await _add_multi_session_item(
            client, auth_headers, db_session, setup_multi_session
        )
        item_resp = await client.get(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
            headers=auth_headers,
        )
        treatment_id = next(
            i["treatment_id"] for i in item_resp.json()["data"]["items"] if i["id"] == item_id
        )
        # The plan handler runs on the publisher's session now (ADR 0019), so
        # it sees uncommitted rows; the commit only keeps the identity map of
        # the shared test session honest for the assertions below.
        await db_session.commit()
        r = await client.patch(
            f"/api/v1/odontogram/treatments/{treatment_id}/perform",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
        # Direct odontogram completion keeps the price on the event.
        assert len(performed_events) == 1
        assert performed_events[0]["unit_price"] == "800.00"
        # The plan item completed and its pending sessions were cancelled.
        plan = await client.get(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}",
            headers=auth_headers,
        )
        item = next(i for i in plan.json()["data"]["items"] if i["id"] == item_id)
        assert item["status"] == "completed"
        assert all(s["status"] == "cancelled" for s in item["sessions"])
        # A late session-complete attempt is refused.
        late = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sessions[0]['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert late.status_code == 400
    finally:
        event_bus.unsubscribe("odontogram.treatment.performed", _capture)


async def _earned_by_session(db_session: AsyncSession, treatment_id: str) -> dict:
    from app.modules.payments.models import PatientEarnedEntry

    rows = (
        await db_session.execute(
            select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == treatment_id)
        )
    ).scalars()
    return {r.source_session_id: r.amount for r in rows}


async def _item_treatment_id(client: AsyncClient, auth_headers: dict, plan_id, item_id) -> str:
    plan = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers
    )
    return next(i["treatment_id"] for i in plan.json()["data"]["items"] if i["id"] == item_id)


@pytest.mark.asyncio
async def test_odontogram_perform_after_a_session_books_only_the_rest(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#891: session 1 booked 200; performing on the odontogram books 600, not 800.

    The event carries the full price and the plan only cancels the pending
    session, so the earned ledger used to reach 1000 for an 800 crown.
    """
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
        f"/sessions/{sessions[0]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)
    await db_session.commit()

    r = await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    await db_session.commit()

    earned = await _earned_by_session(db_session, treatment_id)
    assert earned[None] == Decimal("600.00")
    assert sum(earned.values()) == Decimal("800.00")


@pytest.mark.asyncio
async def test_session_earned_row_credits_the_completing_professional(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#1152: a completed session's earned row carries the user who completed it.

    The session event names the user ``completed_by``; payments only read
    ``performed_by`` / ``professional_id``, so every plan session landed on
    the "no professional" row of Payments → By professional.
    """
    from datetime import date, timedelta
    from uuid import UUID

    from app.modules.payments.models import PatientEarnedEntry
    from app.modules.payments.service import PaymentReportsService

    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
        f"/sessions/{sessions[0]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)
    await db_session.commit()

    user_id = UUID(setup_multi_session["user_id"])
    row = (
        await db_session.execute(
            select(PatientEarnedEntry).where(
                PatientEarnedEntry.treatment_id == treatment_id,
                PatientEarnedEntry.source_session_id == sessions[0]["id"],
            )
        )
    ).scalar_one()
    assert row.professional_id == user_id

    today = date.today()
    breakdown = await PaymentReportsService.by_professional(
        db_session,
        UUID(setup_multi_session["clinic_id"]),
        today - timedelta(days=1),
        today + timedelta(days=1),
    )
    by_prof = {b.professional_id: b.total_earned for b in breakdown}
    assert by_prof.get(user_id) == Decimal("200.00")
    assert None not in by_prof


@pytest.mark.asyncio
async def test_odontogram_perform_refused_after_the_sessions_finalized_the_item(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#891: the sessions booked 800 and finalized the treatment with no price;
    a later odontogram perform used to book the full 800 again."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    for s in sessions:
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
            f"/sessions/{s['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)
    await db_session.commit()

    r = await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform", headers=auth_headers, json={}
    )
    assert r.status_code == 409, r.text
    await db_session.commit()

    earned = await _earned_by_session(db_session, treatment_id)
    assert None not in earned
    assert sum(earned.values()) == Decimal("800.00")


@pytest.mark.asyncio
async def test_last_session_finalizes_a_treatment_already_marked_performed(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#897: the odontogram edit modal can set the item's treatment to
    performed ("existing"). Finalizing the item then hit #891's repeat guard,
    so the last session answered 400 and the item stayed pending forever."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)
    r = await client.put(
        f"/api/v1/odontogram/treatments/{treatment_id}",
        headers=auth_headers,
        json={"status": "performed"},
    )
    assert r.status_code == 200, r.text

    for s in sessions:
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
            f"/sessions/{s['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "completed"

    earned = await _earned_by_session(db_session, treatment_id)
    assert None not in earned
    assert sum(earned.values()) == Decimal("800.00")


async def _accept_with_line_discount(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    plan_id: str,
    percent: int | None,
) -> None:
    """Confirm the plan, discount its single quote line by ``percent`` %, accept."""
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    budget_id = r.json()["data"]["budget_id"]
    await _sync(db_session)
    if percent is not None:
        budget = (
            await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
        ).json()["data"]
        r = await client.put(
            f"/api/v1/budget/budgets/{budget_id}/items/{budget['items'][0]['id']}",
            headers=auth_headers,
            json={"discount_type": "percentage", "discount_value": percent},
        )
        assert r.status_code == 200, r.text
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Rosa Vega", "relationship_to_patient": "patient"}},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)


async def _odontogram_perform(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, treatment_id: str
) -> dict:
    r = await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    return await _earned_by_session(db_session, treatment_id)


@pytest.mark.asyncio
async def test_odontogram_perform_books_the_accepted_discounted_price(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
):
    """#1334: 500 crown, 20 % off on the accepted quote. Performing it on the
    odontogram booked the 500 catalog snapshot; completing it in the plan books 400."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    await _accept_with_line_discount(client, auth_headers, db_session, plan_id, 20)
    treatment_id = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]["items"][0]["treatment_id"]

    earned = await _odontogram_perform(client, auth_headers, db_session, treatment_id)
    assert earned == {None: Decimal("400.00")}


@pytest.mark.asyncio
async def test_odontogram_perform_after_a_session_books_the_accepted_rest(
    client: AsyncClient, auth_headers: dict, setup_multi_session: dict, db_session: AsyncSession
):
    """#1334: 800 crown (200 + 600) at 20 % off → sessions 160 + 480. Session 1
    booked 160; the odontogram perform books the 480 left, not 800 - 160."""
    plan_id, item_id, _ = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    await _accept_with_line_discount(client, auth_headers, db_session, plan_id, 20)
    item = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]["items"][0]
    sessions = sorted(item["sessions"], key=lambda s: s["sequence"])
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
        f"/sessions/{sessions[0]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    earned = await _odontogram_perform(client, auth_headers, db_session, item["treatment_id"])
    assert earned[None] == Decimal("480.00")
    assert sum(earned.values()) == Decimal("640.00")


@pytest.mark.asyncio
async def test_odontogram_perform_without_discount_books_the_catalog_price(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
):
    """#1334 control: an accepted quote without a discount still books 500."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    await _accept_with_line_discount(client, auth_headers, db_session, plan_id, None)
    treatment_id = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]["items"][0]["treatment_id"]

    earned = await _odontogram_perform(client, auth_headers, db_session, treatment_id)
    assert earned == {None: Decimal("500.00")}


@pytest.mark.asyncio
async def test_odontogram_perform_outside_any_plan_books_the_snapshot(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
):
    """#1334 control: a treatment in no plan / no accepted quote books its snapshot."""
    treatment_id = await _create_treatment(client, auth_headers, setup)
    await _sync(db_session)

    earned = await _odontogram_perform(client, auth_headers, db_session, treatment_id)
    assert earned == {None: Decimal("500.00")}


# ---------------------------------------------------------------------------
# Issue #167 — completion gated on plan status; sessions repriced on acceptance
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_complete_refused_until_plan_is_active(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Both completion endpoints return 400 on draft and pending plans."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    session_url = (
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
        f"/sessions/{sessions[0]['id']}/complete"
    )
    item_url = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete"

    # draft
    r = await client.patch(session_url, headers=auth_headers, json={})
    assert r.status_code == 400, r.text
    r = await client.patch(
        item_url, headers=auth_headers, json={"completed_without_appointment": True}
    )
    assert r.status_code == 400, r.text

    # pending (confirmed, quote not accepted yet)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    r = await client.patch(session_url, headers=auth_headers, json={})
    assert r.status_code == 400, r.text

    # nothing was booked
    plan = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]
    assert all(s["status"] == "pending" for s in plan["items"][0]["sessions"])


@pytest.mark.asyncio
async def test_accepting_discounted_quote_reprices_pending_sessions(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Line 20% + global 10% on an 800 € crown → sessions rescale to 576 € (200:600 ratio kept),
    and the completed-session event carries the discounted amount."""
    from app.core.events import event_bus

    plan_id, item_id, _ = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm", headers=auth_headers, json={}
    )
    budget_id = r.json()["data"]["budget_id"]
    budget = (await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)).json()[
        "data"
    ]
    line = budget["items"][0]
    r = await client.put(
        f"/api/v1/budget/budgets/{budget_id}/items/{line['id']}",
        headers=auth_headers,
        json={"discount_type": "percentage", "discount_value": 20},
    )
    assert r.status_code == 200, r.text
    r = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
        json={"global_discount_type": "percentage", "global_discount_value": 10},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Rosa Vega", "relationship_to_patient": "patient"}},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    plan = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]
    assert plan["status"] == "active"
    sessions = sorted(plan["items"][0]["sessions"], key=lambda s: s["sequence"])
    amounts = [Decimal(s["amount"]) for s in sessions]
    # 800 → 640 after line 20% → 576 after global 10%; 200:600 ratio → 144 + 432
    assert amounts == [Decimal("144.00"), Decimal("432.00")]

    events: list[dict] = []
    event_bus.subscribe("treatment_plan.item_session_completed", events.append)
    try:
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
            f"/sessions/{sessions[0]['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
    finally:
        event_bus.unsubscribe("treatment_plan.item_session_completed", events.append)
    assert [e["amount"] for e in events] == ["144.00"]


def test_reprice_sessions_keeps_completed_amounts() -> None:
    """Revive path: a session already booked keeps its amount; the pending
    remainder absorbs the new target (clamped at zero)."""
    from types import SimpleNamespace

    from app.modules.treatment_plan.service import TreatmentPlanService

    tid = uuid4()
    done = SimpleNamespace(status="completed", amount=Decimal("200.00"))
    pend_a = SimpleNamespace(status="pending", amount=Decimal("300.00"))
    pend_b = SimpleNamespace(status="pending", amount=Decimal("300.00"))
    gone = SimpleNamespace(status="cancelled", amount=Decimal("50.00"))
    item = SimpleNamespace(treatment_id=tid, sessions=[done, pend_a, pend_b, gone])
    plan = SimpleNamespace(items=[item])

    TreatmentPlanService._reprice_sessions(plan, {tid: Decimal("500.00")})
    assert done.amount == Decimal("200.00")
    assert gone.amount == Decimal("50.00")
    assert pend_a.amount + pend_b.amount == Decimal("300.00")
    assert pend_a.amount == Decimal("150.00")

    # Odd cents land on the last pending session.
    TreatmentPlanService._reprice_sessions(plan, {tid: Decimal("200.01")})
    assert pend_a.amount == Decimal("0.00") and pend_b.amount == Decimal("0.01")

    # Unknown treatment → untouched.
    TreatmentPlanService._reprice_sessions(plan, {uuid4(): Decimal("1.00")})
    assert pend_b.amount == Decimal("0.01")


@pytest.mark.asyncio
async def test_regenerated_quote_skips_done_items_and_reprices_active_plan(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
):
    """#1337: active plan, accepted quote cancelled, "Generate budget" again.
    The new quote leaves out the completed item, and accepting it reprices
    the pending sessions (the plan is already active, which used to return
    before ``_reprice_sessions``). Completed sessions keep their amount."""
    from app.modules.treatment_plan.service import TreatmentPlanService

    tp = "/api/v1/treatment_plan/treatment-plans"
    signature = {"signature": {"signed_by_name": "Rosa Vega", "relationship_to_patient": "patient"}}
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16, 17])
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)
    plan = (await client.get(f"{tp}/{plan_id}", headers=auth_headers)).json()["data"]
    done, todo = sorted(plan["items"], key=lambda i: i["sequence_order"])

    r = await client.patch(
        f"{tp}/{plan_id}/items/{done['id']}/complete", headers=auth_headers, json={}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel", headers=auth_headers, json={"reason": "x"}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    r = await client.post(f"{tp}/{plan_id}/generate-budget", headers=auth_headers)
    assert r.status_code == 201, r.text
    new_id = r.json()["data"]["budget_id"]
    await _sync(db_session)
    lines = (await client.get(f"/api/v1/budget/budgets/{new_id}", headers=auth_headers)).json()[
        "data"
    ]["items"]
    assert [line["treatment_id"] for line in lines] == [todo["treatment_id"]]

    r = await client.put(
        f"/api/v1/budget/budgets/{new_id}/items/{lines[0]['id']}",
        headers=auth_headers,
        json={"discount_type": "percentage", "discount_value": "50"},
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    r = await client.post(
        f"/api/v1/budget/budgets/{new_id}/accept", headers=auth_headers, json=signature
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    def amounts(p: dict) -> dict[str, list[str]]:
        return {i["id"]: [s["amount"] for s in i["sessions"]] for i in p["items"]}

    plan = (await client.get(f"{tp}/{plan_id}", headers=auth_headers)).json()["data"]
    assert plan["status"] == "active"
    before = amounts(plan)
    assert before[todo["id"]] == ["250.00"]
    assert before[done["id"]] == [s["amount"] for s in done["sessions"]]

    # The same acceptance arriving twice changes nothing.
    await TreatmentPlanService.accept_from_budget(
        db_session,
        UUID(str(setup["clinic_id"])),
        UUID(plan_id),
        {UUID(todo["treatment_id"]): Decimal("250.00")},
    )
    await _sync(db_session)
    plan = (await client.get(f"{tp}/{plan_id}", headers=auth_headers)).json()["data"]
    assert amounts(plan) == before


async def _active_plan_with_cancelled_item(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup: dict
) -> tuple[str, str, dict, dict]:
    """Active plan of two crowns; every session of the first is cancelled,
    so that item is ``cancelled``. Returns (plan_id, budget_id, cancelled, todo)."""
    tp = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16, 17])
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)
    plan = (await client.get(f"{tp}/{plan_id}", headers=auth_headers)).json()["data"]
    cancelled, todo = sorted(plan["items"], key=lambda i: i["sequence_order"])
    for s in cancelled["sessions"]:
        r = await client.patch(
            f"{tp}/{plan_id}/items/{cancelled['id']}/sessions/{s['id']}/cancel",
            headers=auth_headers,
            json={},
        )
        assert r.status_code == 200, r.text
    await _sync(db_session)
    plan = (await client.get(f"{tp}/{plan_id}", headers=auth_headers)).json()["data"]
    assert {i["id"]: i["status"] for i in plan["items"]} == {
        cancelled["id"]: "cancelled",
        todo["id"]: "pending",
    }
    return plan_id, budget_id, cancelled, todo


async def _quote_lines(client: AsyncClient, auth_headers: dict, budget_id: str) -> dict:
    r = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


@pytest.mark.asyncio
async def test_regenerated_quote_skips_cancelled_items(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
):
    """#1507: a cancelled item is not quoted again by "Generate budget"."""
    tp = "/api/v1/treatment_plan/treatment-plans"
    plan_id, budget_id, _, todo = await _active_plan_with_cancelled_item(
        client, auth_headers, db_session, setup
    )
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel", headers=auth_headers, json={"reason": "x"}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)

    r = await client.post(f"{tp}/{plan_id}/generate-budget", headers=auth_headers)
    assert r.status_code == 201, r.text
    await _sync(db_session)
    quote = await _quote_lines(client, auth_headers, r.json()["data"]["budget_id"])
    assert [line["treatment_id"] for line in quote["items"]] == [todo["treatment_id"]]
    assert Decimal(quote["total"]) == Decimal("500.00")


@pytest.mark.asyncio
async def test_reconfirmed_plan_quote_and_sync_skip_cancelled_items(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
):
    """#1507: an active plan closed and reactivated keeps its cancelled item.
    Confirming it again builds the new draft quote without that item, and
    "Sync budget" does not add it back."""
    tp = "/api/v1/treatment_plan/treatment-plans"
    plan_id, budget_id, _, todo = await _active_plan_with_cancelled_item(
        client, auth_headers, db_session, setup
    )
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel", headers=auth_headers, json={"reason": "x"}
    )
    assert r.status_code == 200, r.text
    await _sync(db_session)
    r = await client.post(
        f"{tp}/{plan_id}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"{tp}/{plan_id}/reactivate", headers=auth_headers)
    assert r.status_code == 200, r.text
    await _sync(db_session)

    r = await client.post(f"{tp}/{plan_id}/confirm", headers=auth_headers, json={})
    assert r.status_code == 200, r.text
    new_id = r.json()["data"]["budget_id"]
    assert new_id and new_id != budget_id
    await _sync(db_session)
    quote = await _quote_lines(client, auth_headers, new_id)
    assert [line["treatment_id"] for line in quote["items"]] == [todo["treatment_id"]]

    r = await client.post(f"{tp}/{plan_id}/sync-budget", headers=auth_headers)
    assert r.status_code == 200, r.text
    await _sync(db_session)
    quote = await _quote_lines(client, auth_headers, new_id)
    assert [line["treatment_id"] for line in quote["items"]] == [todo["treatment_id"]]
    assert Decimal(quote["total"]) == Decimal("500.00")


# ---------------------------------------------------------------------------
# Issue #176 / #177 — the plan owns the lines of its linked quote
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_plan_linked_quote_rejects_manual_lines(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Lines on a plan-linked quote are added/removed from the plan only (#176).

    Reception adding a treatment straight on the quote would bill work the
    clinical plan never sees, so the quote answers 409 and points at the
    plan. The plan → quote mirror keeps working.
    """
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/confirm", headers=auth_headers
    )
    assert r.status_code == 200, r.text
    budget_id = r.json()["data"]["budget_id"]

    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        headers=auth_headers,
        json={"catalog_item_id": setup["crown_id"], "quantity": 1, "tooth_number": 15},
    )
    assert r.status_code == 409, r.text

    detail = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    items = detail.json()["data"]["items"]
    assert len(items) == 1
    r = await client.delete(
        f"/api/v1/budget/budgets/{budget_id}/items/{items[0]['id']}", headers=auth_headers
    )
    assert r.status_code == 409, r.text

    # Plan side still mirrors into the draft quote.
    treatment_id = await _create_treatment(client, auth_headers, setup, tooth_number=14)
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": treatment_id},
    )
    assert r.status_code == 201, r.text
    detail = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert len(detail.json()["data"]["items"]) == 2


@pytest.mark.asyncio
async def test_standalone_quote_still_accepts_manual_lines(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    r = await client.post(
        "/api/v1/budget/budgets",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "valid_from": "2026-01-01"},
    )
    assert r.status_code == 201, r.text
    budget_id = r.json()["data"]["id"]
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        headers=auth_headers,
        json={"catalog_item_id": setup["crown_id"], "quantity": 1},
    )
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_link_budget_validations(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """``link-budget`` refuses terminal quotes, double links and a plan that
    already has a live quote — 400s instead of a unique-violation 500 (#177)."""
    plan_a, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_a}/confirm", headers=auth_headers
    )
    assert r.status_code == 200, r.text
    budget_a = r.json()["data"]["budget_id"]

    r = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Second plan"},
    )
    plan_c = r.json()["data"]["id"]

    # Budget already linked to plan A.
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_c}/link-budget",
        headers=auth_headers,
        json={"budget_id": budget_a},
    )
    assert r.status_code == 400, r.text

    # Plan A already has a live budget.
    r = await client.post(
        "/api/v1/budget/budgets",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "valid_from": "2026-01-01"},
    )
    standalone = r.json()["data"]["id"]
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_a}/link-budget",
        headers=auth_headers,
        json={"budget_id": standalone},
    )
    assert r.status_code == 400, r.text

    # Happy path: a draft plan takes a live standalone quote.
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_c}/link-budget",
        headers=auth_headers,
        json={"budget_id": standalone},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["budget_id"] == standalone

    # Terminal budget → refused.
    r = await client.post(
        f"/api/v1/budget/budgets/{standalone}/cancel",
        headers=auth_headers,
        json={"reason": "test"},
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Third plan"},
    )
    plan_d = r.json()["data"]["id"]
    r = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_d}/link-budget",
        headers=auth_headers,
        json={"budget_id": standalone},
    )
    assert r.status_code == 400, r.text


@pytest.mark.asyncio
async def test_invoice_from_plan_quote_exposes_the_plan(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup: dict
) -> None:
    """The invoice detail resolves the plan behind its quote (issue #181) —
    no FK, read-time lookup through the budget module."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)
    items = (await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)).json()[
        "data"
    ]["items"]
    r = await client.post(
        f"/api/v1/billing/invoices/from-budget/{budget_id}",
        headers=auth_headers,
        json={"items": [{"budget_item_id": items[0]["id"]}]},
    )
    assert r.status_code == 201, r.text
    r = await client.get(f"/api/v1/billing/invoices/{r.json()['data']['id']}", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["treatment_plan"]["id"] == plan_id


@pytest.mark.asyncio
async def test_appointment_update_with_empty_planned_items_unlinks_them(
    client: AsyncClient, auth_headers: dict, setup: dict
):
    """The appointment modal relies on this: removing the last linked plan
    item sends ``planned_item_ids: []``, which must drop the link (omitting
    the key leaves the links untouched)."""
    _, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16])
    created = await client.post(
        "/api/v1/agenda/appointments",
        headers=auth_headers,
        json={
            "patient_id": setup["patient_id"],
            "professional_id": setup["user_id"],
            "start_time": "2026-05-04T10:00:00Z",
            "end_time": "2026-05-04T10:30:00Z",
            "planned_item_ids": item_ids,
        },
    )
    assert created.status_code == 201, created.text
    appointment = created.json()["data"]
    assert [t["planned_item_id"] for t in appointment["treatments"]] == item_ids
    url = f"/api/v1/agenda/appointments/{appointment['id']}"

    kept = await client.put(url, headers=auth_headers, json={"treatment_type": "Revisión"})
    assert kept.status_code == 200, kept.text
    assert len(kept.json()["data"]["treatments"]) == 1

    cleared = await client.put(url, headers=auth_headers, json={"planned_item_ids": []})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["treatments"] == []


async def test_remove_booked_item_answers_409_until_the_appointment_is_cancelled(
    client: AsyncClient, auth_headers: dict, setup: dict
):
    """``appointment_treatments`` references the item through an FK without
    ondelete, so removing a booked item used to answer 500 (#750)."""
    plan_id, item_ids = await _create_plan_with_items(client, auth_headers, setup, [16])
    created = await client.post(
        "/api/v1/agenda/appointments",
        headers=auth_headers,
        json={
            "patient_id": setup["patient_id"],
            "professional_id": setup["user_id"],
            "start_time": "2026-05-04T10:00:00Z",
            "end_time": "2026-05-04T10:30:00Z",
            "planned_item_ids": item_ids,
        },
    )
    assert created.status_code == 201, created.text
    appointment_url = f"/api/v1/agenda/appointments/{created.json()['data']['id']}"
    item_url = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_ids[0]}"

    blocked = await client.delete(item_url, headers=auth_headers)
    assert blocked.status_code == 409, blocked.text
    assert "booked" in blocked.json()["message"]

    cancelled = await client.delete(appointment_url, headers=auth_headers)
    assert cancelled.status_code == 204, cancelled.text
    removed = await client.delete(item_url, headers=auth_headers)
    assert removed.status_code == 204, removed.text

    appointment = await client.get(appointment_url, headers=auth_headers)
    assert appointment.json()["data"]["treatments"] == []


@pytest.mark.asyncio
async def test_cannot_delete_last_pending_session_after_another_is_completed(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """The last pending session cannot be deleted when another is completed."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    base = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    completed = await client.patch(
        f"{base}/{sessions[0]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    assert completed.status_code == 200, completed.text

    # The accepted budget locks session edits. Cancel it in this test so
    # the request reaches the last-pending-session validation below.
    from uuid import UUID

    from app.modules.budget.models import Budget

    plan_response = await client.get(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers
    )
    budget_id = plan_response.json()["data"]["budget_id"]
    budget = await db_session.get(Budget, UUID(budget_id))
    assert budget is not None
    budget.status = "cancelled"
    await db_session.commit()
    db_session.expire_all()
    deleted = await client.delete(
        f"{base}/{sessions[1]['id']}",
        headers=auth_headers,
    )
    assert deleted.status_code == 400, deleted.text
    assert "only remaining pending session" in deleted.json()["message"].lower()


@pytest.mark.asyncio
async def test_delete_session_rejects_cancelled_and_last_pending_sessions(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """A cancelled sibling does not permit deleting the last pending session."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    base = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    cancelled = await client.patch(
        f"{base}/{sessions[0]['id']}/cancel", headers=auth_headers, json={}
    )
    assert cancelled.status_code == 200, cancelled.text

    delete_cancelled = await client.delete(f"{base}/{sessions[0]['id']}", headers=auth_headers)
    assert delete_cancelled.status_code == 400, delete_cancelled.text
    assert "non-pending session" in delete_cancelled.json()["message"].lower()

    delete_last_pending = await client.delete(f"{base}/{sessions[1]['id']}", headers=auth_headers)
    assert delete_last_pending.status_code == 400, delete_last_pending.text
    assert "only remaining pending session" in delete_last_pending.json()["message"].lower()


@pytest.mark.asyncio
async def test_delete_session_allows_one_of_two_pending_sessions_on_draft_plan(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, setup_multi_session: dict
):
    """A draft plan allows deleting one pending session, but not the final one."""
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    base = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    deleted = await client.delete(f"{base}/{sessions[0]['id']}", headers=auth_headers)
    assert deleted.status_code == 200, deleted.text
    remaining = deleted.json()["data"]["sessions"]
    assert len([s for s in remaining if s["status"] == "pending"]) == 1

    delete_last = await client.delete(f"{base}/{sessions[1]['id']}", headers=auth_headers)
    assert delete_last.status_code == 400, delete_last.text
    assert "only remaining pending session" in delete_last.json()["message"].lower()


@pytest.mark.asyncio
async def test_session_edits_refused_once_the_quote_is_accepted(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    """Editing, adding or deleting a pending session is refused on a locked plan.

    At acceptance the sessions are repriced so they add up to the accepted
    line (800 €), and payments books each one on completion. Changing them
    afterwards booked a different total than the patient accepted (#867).
    """
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    base = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    r = await client.put(f"{base}/{sessions[1]['id']}", headers=auth_headers, json={"amount": 1600})
    assert r.status_code == 409, r.text
    r = await client.post(base, headers=auth_headers, json={"label": "Extra", "amount": 300})
    assert r.status_code == 409, r.text
    r = await client.delete(f"{base}/{sessions[1]['id']}", headers=auth_headers)
    assert r.status_code == 409, r.text

    item = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]["items"][0]
    assert len(item["sessions"]) == 2
    assert sum(Decimal(str(s["amount"])) for s in item["sessions"]) == Decimal("800.00")


@pytest.mark.asyncio
async def test_session_edits_still_allowed_before_the_quote_is_sent(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup_multi_session: dict
):
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    base = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions"

    r = await client.put(f"{base}/{sessions[1]['id']}", headers=auth_headers, json={"amount": 650})
    assert r.status_code == 200, r.text
    # Adding a manual session was a 500 on any plan: the new row had no id
    # yet when the response was serialized (#868).
    r = await client.post(base, headers=auth_headers, json={"label": "Extra", "amount": 50})
    assert r.status_code == 201, r.text
    added = r.json()["data"]["sessions"]
    assert [s["sequence"] for s in added] == [1, 2, 3]
    assert all(s["id"] for s in added)
    r = await client.delete(f"{base}/{sessions[1]['id']}", headers=auth_headers)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_plan_search_matches_number_title_and_full_name(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Listado and pipeline search term by term (#1038)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    patient = await client.put(
        f"/api/v1/patients/{setup['patient_id']}",
        headers=auth_headers,
        json={"first_name": "Juan", "last_name": "Pérez"},
    )
    assert patient.status_code == 200, patient.text
    plan = await client.post(
        base, headers=auth_headers, json={"patient_id": setup["patient_id"], "title": "Implante"}
    )
    assert plan.status_code == 201, plan.text
    number = plan.json()["data"]["plan_number"]

    for term in ("Juan Pérez", "pérez juan", number, "implante"):
        found = await client.get(base, headers=auth_headers, params={"search": term})
        assert found.json()["total"] == 1, term
    for term in ("Nadie", "Juan Nadie"):
        found = await client.get(base, headers=auth_headers, params={"search": term})
        assert found.json()["total"] == 0, term
        assert found.json()["data"] == []

    closed = await client.post(
        f"{base}/{plan.json()['data']['id']}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert closed.status_code == 200, closed.text
    for term in ("Juan Pérez", number, "implante"):
        tab = await client.get(
            f"{base}/pipeline", headers=auth_headers, params={"tab": "cerrados", "q": term}
        )
        assert tab.json()["total"] == 1, term


async def _complete_visit_with_item_flagged(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    ctx: dict,
    item_id: str,
) -> None:
    """Book the item on a visit, tick ``completed_in_appointment``, complete the visit."""
    from app.modules.agenda.models import Cabinet

    db_session.add(
        Cabinet(
            id=uuid4(),
            clinic_id=ctx["clinic_id"],
            name="Gabinete 1",
            color="#3B82F6",
            display_order=0,
            is_active=True,
        )
    )
    await db_session.commit()
    created = await client.post(
        "/api/v1/agenda/appointments",
        headers=auth_headers,
        json={
            "patient_id": ctx["patient_id"],
            "professional_id": ctx["user_id"],
            "cabinet": "Gabinete 1",
            "start_time": "2026-05-04T09:00:00Z",
            "end_time": "2026-05-04T09:30:00Z",
            "planned_item_ids": [item_id],
        },
    )
    assert created.status_code == 201, created.text
    apt = created.json()["data"]
    link_id = apt["treatments"][0]["id"]
    r = await client.patch(
        f"/api/v1/agenda/appointment-treatments/{link_id}",
        headers=auth_headers,
        json={"completed_in_appointment": True},
    )
    assert r.status_code == 200, r.text
    for to in ("checked_in", "in_treatment", "completed"):
        r = await client.post(
            f"/api/v1/agenda/appointments/{apt['id']}/transitions",
            headers=auth_headers,
            json={"to_status": to},
        )
        assert r.status_code == 200, r.text
    await _sync(db_session)


@pytest.mark.asyncio
async def test_visit_completion_goes_through_the_session_path(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#1185: a ticked visit completes the next session and books its revenue.

    The handler used to flip the item (and the plan) to completed directly:
    both sessions stayed pending, the odontogram treatment stayed planned and
    payments booked nothing — with no way back, since the plan was closed.
    """
    plan_id, item_id, sessions = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session
    )
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)

    await _complete_visit_with_item_flagged(
        client, auth_headers, db_session, setup_multi_session, item_id
    )

    plan = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]
    item = next(i for i in plan["items"] if i["id"] == item_id)
    # One visit, one session: session 1 completed, the item and plan stay open.
    assert [s["status"] for s in item["sessions"]] == ["completed", "pending"]
    assert item["status"] == "pending"
    assert plan["status"] == "active"
    earned = await _earned_by_session(db_session, treatment_id)
    assert earned == {UUID(sessions[0]["id"]): Decimal("200.00")}

    # The second session is still completable the normal way and finalizes.
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}"
        f"/sessions/{sessions[1]['id']}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "completed"
    await _sync(db_session)
    earned = await _earned_by_session(db_session, treatment_id)
    assert sum(earned.values()) == Decimal("800.00")
    from app.modules.odontogram.models import Treatment

    treatment = await db_session.get(Treatment, UUID(treatment_id))
    assert treatment.status == "performed"


@pytest.mark.asyncio
async def test_visit_completion_on_a_draft_plan_keeps_the_ungated_status_flip(
    client: AsyncClient,
    auth_headers: dict,
    setup_multi_session: dict,
    db_session: AsyncSession,
):
    """#1185 pins the unchanged non-active path: status flip only.

    On a plan that is not ``active`` the appointment path still records the
    clinical fact without the session path — the item completes, its
    sessions stay pending and nothing is earned. Whether this path should be
    gated like the manual one (#167) is left to the maintainers.
    """
    plan_id, item_id, _ = await _add_multi_session_item(
        client, auth_headers, db_session, setup_multi_session, activate=False
    )
    treatment_id = await _item_treatment_id(client, auth_headers, plan_id, item_id)

    await _complete_visit_with_item_flagged(
        client, auth_headers, db_session, setup_multi_session, item_id
    )

    plan = (
        await client.get(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=auth_headers)
    ).json()["data"]
    item = next(i for i in plan["items"] if i["id"] == item_id)
    assert plan["status"] == "draft"
    assert item["status"] == "completed"
    assert all(s["status"] == "pending" for s in item["sessions"])
    assert await _earned_by_session(db_session, treatment_id) == {}


@pytest.mark.asyncio
async def test_pipeline_row_carries_patient_phone(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """The pipeline's Call / WhatsApp buttons render only with a phone (#1161)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    patient = await client.put(
        f"/api/v1/patients/{setup['patient_id']}",
        headers=auth_headers,
        json={"phone": "+34666333444"},
    )
    assert patient.status_code == 200, patient.text
    plan = await client.post(base, headers=auth_headers, json={"patient_id": setup["patient_id"]})
    assert plan.status_code == 201, plan.text
    closed = await client.post(
        f"{base}/{plan.json()['data']['id']}/close",
        headers=auth_headers,
        json={"closure_reason": "cancelled_by_clinic"},
    )
    assert closed.status_code == 200, closed.text

    tab = await client.get(f"{base}/pipeline", headers=auth_headers, params={"tab": "cerrados"})
    assert tab.status_code == 200, tab.text
    row = next(r for r in tab.json()["data"] if r["plan_id"] == plan.json()["data"]["id"])
    assert row["patient"]["phone"] == "+34666333444"


@pytest.mark.asyncio
async def test_pipeline_leaves_out_archived_patients(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """The pipeline is reception's call list: an archived patient drops out
    of the rows and the total, and comes back on restore (#1646)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    await _activate_plan(client, auth_headers, db_session, plan_id)

    async def sin_cita() -> tuple[list[str], int]:
        tab = await client.get(f"{base}/pipeline", headers=auth_headers, params={"tab": "sin_cita"})
        assert tab.status_code == 200, tab.text
        return [r["plan_id"] for r in tab.json()["data"]], tab.json()["total"]

    assert await sin_cita() == ([plan_id], 1)

    archived = await client.delete(f"/api/v1/patients/{setup['patient_id']}", headers=auth_headers)
    assert archived.status_code == 204, archived.text
    await _sync(db_session)
    assert await sin_cita() == ([], 0)

    restored = await client.post(
        f"/api/v1/patients/{setup['patient_id']}/restore", headers=auth_headers
    )
    assert restored.status_code == 200, restored.text
    await _sync(db_session)
    assert await sin_cita() == ([plan_id], 1)


@pytest.mark.asyncio
async def test_pipeline_keeps_and_flags_do_not_contact_patients(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """An opted-out patient's plan is still work to do: the row stays, flagged,
    and the screen drops its contact actions."""
    plan_id, _ = await _create_plan_with_items(client, auth_headers, setup, [16])
    await _activate_plan(client, auth_headers, db_session, plan_id)

    for flag in (False, True):
        saved = await client.put(
            f"/api/v1/patients/{setup['patient_id']}",
            headers=auth_headers,
            json={"do_not_contact": flag},
        )
        assert saved.status_code == 200, saved.text
        await _sync(db_session)
        tab = await client.get(
            "/api/v1/treatment_plan/treatment-plans/pipeline",
            headers=auth_headers,
            params={"tab": "sin_cita"},
        )
        assert tab.status_code == 200, tab.text
        assert [(r["plan_id"], r["patient"]["do_not_contact"]) for r in tab.json()["data"]] == [
            (plan_id, flag)
        ]


# ---------------------------------------------------------------------------
# Recurring plan item with a number of instalments (#1698)
# ---------------------------------------------------------------------------


async def _seed_recurring_catalog_item(
    db_session: AsyncSession,
    clinic_id: str,
    *,
    code: str = "ORTHO-MONTHLY",
    price: Decimal = Decimal("120.00"),
    is_recurring: bool = True,
    is_system: bool = False,
) -> str:
    clinic_uuid = UUID(clinic_id)
    cat = (
        await db_session.execute(
            select(TreatmentCategory).where(TreatmentCategory.clinic_id == clinic_uuid).limit(1)
        )
    ).scalar_one()
    vat = (
        await db_session.execute(select(VatType).where(VatType.clinic_id == clinic_uuid).limit(1))
    ).scalar_one()
    item = TreatmentCatalogItem(
        clinic_id=clinic_uuid,
        category_id=cat.id,
        internal_code=code,
        names={"es": "Cuota mensual ortodoncia", "en": "Monthly ortho fee"},
        default_price=price,
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=vat.id,
        is_recurring=is_recurring,
        is_system=is_system,
    )
    db_session.add(item)
    await db_session.commit()
    return str(item.id)


async def _create_global_treatment(
    client: AsyncClient,
    auth_headers: dict,
    patient_id: str,
    catalog_item_id: str,
) -> str:
    r = await client.post(
        f"/api/v1/odontogram/patients/{patient_id}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": catalog_item_id,
            "scope": "global_mouth",
            "status": "planned",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


@pytest.mark.asyncio
async def test_add_item_with_18_instalments_and_default_behaviour(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Creating a plan item with N=18 and P=120 produces 1 line of 2160 with 18 pending sessions."""
    base = "/api/v1/treatment_plan/treatment-plans"
    fee_id = await _seed_recurring_catalog_item(db_session, setup["clinic_id"])

    plan_resp = await client.post(
        base,
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Ortho plan"},
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["data"]["id"]

    # Add with N=18
    t_id = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    add_resp = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_id, "installments": 18},
    )
    assert add_resp.status_code == 201, add_resp.text
    item = add_resp.json()["data"]
    assert Decimal(str(item["treatment"]["price_snapshot"])) == Decimal("2160.00")
    assert len(item["sessions"]) == 18
    assert [s["label"] for s in item["sessions"]] == [f"{k}/18" for k in range(1, 19)]
    assert all(Decimal(str(s["amount"])) == Decimal("120.00") for s in item["sessions"])
    assert all(s["status"] == "pending" for s in item["sessions"])

    # Custom i18n labels
    t_i18n = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    labels = [f"Cuota {k}/3" for k in range(1, 4)]
    add_i18n = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_i18n, "installments": 3, "installment_labels": labels},
    )
    assert add_i18n.status_code == 201, add_i18n.text
    assert [s["label"] for s in add_i18n.json()["data"]["sessions"]] == labels
    assert Decimal(str(add_i18n.json()["data"]["treatment"]["price_snapshot"])) == Decimal("360.00")

    # Without installments -> unchanged single-session behaviour
    t_plain = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    add_plain = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_plain},
    )
    assert add_plain.status_code == 201, add_plain.text
    plain_item = add_plain.json()["data"]
    assert len(plain_item["sessions"]) == 1
    assert plain_item["sessions"][0]["label"] is None
    assert Decimal(str(plain_item["treatment"]["price_snapshot"])) == Decimal("120.00")

    # Invalid counts rejected with 422
    t_bad = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    for bad_n in (0, 1, 121):
        bad = await client.post(
            f"{base}/{plan_id}/items",
            headers=auth_headers,
            json={"treatment_id": t_bad, "installments": bad_n},
        )
        assert bad.status_code == 422, (
            f"Expected 422 for installments={bad_n}, got {bad.status_code}"
        )


@pytest.mark.asyncio
async def test_change_instalments_up_down_and_refuse_below_completed(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Changing N from 18 -> 20 -> 15 preserves 3 completed sessions and refuses N < 3."""
    base = "/api/v1/treatment_plan/treatment-plans"
    fee_id = await _seed_recurring_catalog_item(db_session, setup["clinic_id"])

    plan_resp = await client.post(
        base,
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Adjust plan"},
    )
    plan_id = plan_resp.json()["data"]["id"]
    t_id = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    add = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_id, "installments": 18},
    )
    assert add.status_code == 201, add.text
    item_id = add.json()["data"]["id"]
    sessions = add.json()["data"]["sessions"]

    # Activate via budget, complete 3 sessions, then cancel the budget so the
    # plan is unlocked again (simulating renegotiation mid-treatment).
    budget_id = await _activate_plan(client, auth_headers, db_session, plan_id)
    for s in sessions[:3]:
        done = await client.patch(
            f"{base}/{plan_id}/items/{item_id}/sessions/{s['id']}/complete",
            headers=auth_headers,
            json={},
        )
        assert done.status_code == 200, done.text

    # Locked while budget is accepted -> 409
    locked = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 20},
    )
    assert locked.status_code == 409, locked.text

    # Cancel the accepted budget to unlock edits
    cancelled = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel",
        headers=auth_headers,
        json={"reason": "Adjust instalments"},
    )
    assert cancelled.status_code == 200, cancelled.text
    await _sync(db_session)

    # Refuse N below completed (3 completed, request 2) -> 400
    too_low = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 2},
    )
    assert too_low.status_code == 400, too_low.text
    assert "3" in (too_low.json().get("message") or too_low.json().get("detail") or "")

    # Increase 18 -> 20
    up = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 20},
    )
    assert up.status_code == 200, up.text
    up_item = up.json()["data"]
    up_sessions = sorted(up_item["sessions"], key=lambda x: x["sequence"])
    assert len(up_sessions) == 20
    assert Decimal(str(up_item["treatment"]["price_snapshot"])) == Decimal("2400.00")
    assert [s["status"] for s in up_sessions[:3]] == ["completed"] * 3
    assert [s["label"] for s in up_sessions[:3]] == ["1/18", "2/18", "3/18"]
    assert [s["status"] for s in up_sessions[3:]] == ["pending"] * 17
    assert [s["label"] for s in up_sessions[3:]] == [f"{k}/20" for k in range(4, 21)]
    assert sum(Decimal(str(s["amount"])) for s in up_sessions) == Decimal("2400.00")

    # Decrease 20 -> 15 (removes only trailing pending sessions)
    down = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 15},
    )
    assert down.status_code == 200, down.text
    down_item = down.json()["data"]
    down_sessions = sorted(down_item["sessions"], key=lambda x: x["sequence"])
    assert len(down_sessions) == 15
    assert Decimal(str(down_item["treatment"]["price_snapshot"])) == Decimal("1800.00")
    assert [s["id"] for s in down_sessions[:3]] == [s["id"] for s in sessions[:3]]
    assert [s["status"] for s in down_sessions[:3]] == ["completed"] * 3
    assert [s["label"] for s in down_sessions[:3]] == ["1/18", "2/18", "3/18"]
    assert [s["status"] for s in down_sessions[3:]] == ["pending"] * 12
    assert [s["label"] for s in down_sessions[3:]] == [f"{k}/15" for k in range(4, 16)]
    assert sum(Decimal(str(s["amount"])) for s in down_sessions) == Decimal("1800.00")


@pytest.mark.asyncio
async def test_instalments_quote_uses_quantity_and_syncs_draft_budget(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Confirm/generate-budget emits quantity=N, unit_price=P for recurring lines while leaving staged catalog items at qty=1."""
    from app.modules.catalog.models import CatalogItemSession

    base = "/api/v1/treatment_plan/treatment-plans"
    fee_id = await _seed_recurring_catalog_item(db_session, setup["clinic_id"])

    # Also seed a catalog item with a 2-session template (equal prices) to prove it stays quantity=1
    clinic_uuid = UUID(setup["clinic_id"])
    cat = (
        await db_session.execute(
            select(TreatmentCategory).where(TreatmentCategory.clinic_id == clinic_uuid).limit(1)
        )
    ).scalar_one()
    vat = (
        await db_session.execute(select(VatType).where(VatType.clinic_id == clinic_uuid).limit(1))
    ).scalar_one()
    staged = TreatmentCatalogItem(
        clinic_id=clinic_uuid,
        category_id=cat.id,
        internal_code="STAGED-2X",
        names={"es": "Tratamiento en fases"},
        default_price=Decimal("600.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=vat.id,
        is_recurring=False,
    )
    db_session.add(staged)
    await db_session.flush()
    db_session.add_all(
        [
            CatalogItemSession(
                catalog_item_id=staged.id,
                sequence=1,
                labels={"es": "Fase 1"},
                default_price=Decimal("300.00"),
            ),
            CatalogItemSession(
                catalog_item_id=staged.id,
                sequence=2,
                labels={"es": "Fase 2"},
                default_price=Decimal("300.00"),
            ),
        ]
    )
    await db_session.commit()

    plan_resp = await client.post(
        base,
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Quote instalments plan"},
    )
    plan_id = plan_resp.json()["data"]["id"]

    t_fee = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    add_fee = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_fee, "installments": 18},
    )
    assert add_fee.status_code == 201, add_fee.text
    fee_item_id = add_fee.json()["data"]["id"]

    t_staged = await _create_global_treatment(
        client, auth_headers, setup["patient_id"], str(staged.id)
    )
    add_staged = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_staged},
    )
    assert add_staged.status_code == 201, add_staged.text

    # Confirm plan -> creates draft budget
    conf = await client.post(f"{base}/{plan_id}/confirm", headers=auth_headers, json={})
    assert conf.status_code == 200, conf.text
    budget_id = conf.json()["data"]["budget_id"]
    await _sync(db_session)

    budget_resp = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert budget_resp.status_code == 200, budget_resp.text
    budget_data = budget_resp.json()["data"]
    by_treatment = {i["treatment_id"]: i for i in budget_data["items"]}
    assert by_treatment[t_fee]["quantity"] == 18
    assert Decimal(str(by_treatment[t_fee]["unit_price"])) == Decimal("120.00")
    assert Decimal(str(by_treatment[t_fee]["line_total"])) == Decimal("2160.00")
    assert by_treatment[t_staged]["quantity"] == 1
    assert Decimal(str(by_treatment[t_staged]["unit_price"])) == Decimal("600.00")
    assert Decimal(str(budget_data["total"])) == Decimal("2760.00")

    # Change instalments on draft budget (plan unlocked while budget is draft) -> syncs budget line!
    upd = await client.put(
        f"{base}/{plan_id}/items/{fee_item_id}/installments",
        headers=auth_headers,
        json={"installments": 12},
    )
    assert upd.status_code == 200, upd.text
    await _sync(db_session)

    budget_after = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert budget_after.status_code == 200, budget_after.text
    by_treatment_after = {i["treatment_id"]: i for i in budget_after.json()["data"]["items"]}
    assert by_treatment_after[t_fee]["quantity"] == 12
    assert Decimal(str(by_treatment_after[t_fee]["unit_price"])) == Decimal("120.00")
    assert Decimal(str(by_treatment_after[t_fee]["line_total"])) == Decimal("1440.00")
    assert Decimal(str(budget_after.json()["data"]["total"])) == Decimal("2040.00")


@pytest.mark.asyncio
async def test_instalments_refused_for_items_that_do_not_allow_them(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Only catalog items flagged is_recurring accept instalments (add and change)."""
    base = "/api/v1/treatment_plan/treatment-plans"
    plain_id = await _seed_recurring_catalog_item(
        db_session, setup["clinic_id"], code="PLAIN-FEE", is_recurring=False
    )

    plan_resp = await client.post(
        base,
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Plain plan"},
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["data"]["id"]

    t_id = await _create_global_treatment(client, auth_headers, setup["patient_id"], plain_id)
    refused = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_id, "installments": 6},
    )
    assert refused.status_code == 400, refused.text
    assert "instalments" in refused.text

    # Without instalments the same item is added as a regular single line.
    added = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_id},
    )
    assert added.status_code == 201, added.text
    item_id = added.json()["data"]["id"]

    change = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 4},
    )
    assert change.status_code == 400, change.text


@pytest.mark.asyncio
async def test_instalments_clinic_isolation_and_permission(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Changing instalments enforces clinic isolation (404) and treatment_plan.plans.write (403)."""
    from app.core.auth.models import User
    from app.core.auth.service import create_access_token, hash_password

    base = "/api/v1/treatment_plan/treatment-plans"
    fee_id = await _seed_recurring_catalog_item(db_session, setup["clinic_id"])

    plan_resp = await client.post(
        base,
        headers=auth_headers,
        json={"patient_id": setup["patient_id"], "title": "Isolated plan"},
    )
    plan_id = plan_resp.json()["data"]["id"]
    t_id = await _create_global_treatment(client, auth_headers, setup["patient_id"], fee_id)
    add = await client.post(
        f"{base}/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t_id, "installments": 6},
    )
    assert add.status_code == 201, add.text
    item_id = add.json()["data"]["id"]

    # Hygienist in same clinic lacks treatment_plan.plans.write -> 403
    hygienist = User(
        id=uuid4(),
        email=f"hyg-{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("SyntheticPass123!"),
        first_name="Hyg",
        last_name="Synthetic",
        is_active=True,
    )
    db_session.add(hygienist)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=hygienist.id,
            clinic_id=UUID(setup["clinic_id"]),
            role="hygienist",
        )
    )
    await db_session.commit()
    hyg_token = create_access_token(
        user_id=hygienist.id,
        clinic_id=UUID(setup["clinic_id"]),
    )
    forbid = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers={"Authorization": f"Bearer {hyg_token}"},
        json={"installments": 8},
    )
    assert forbid.status_code == 403, forbid.text

    # Admin in another clinic -> 404 (clinic isolation)
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Synthetic Clinic",
        tax_id="B22222222",
        address={"street": "x", "city": "y"},
        settings={},
    )
    other_user = User(
        id=uuid4(),
        email=f"other-{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("SyntheticPass123!"),
        first_name="Other",
        last_name="Admin",
        is_active=True,
    )
    db_session.add_all([other_clinic, other_user])
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=other_user.id,
            clinic_id=other_clinic.id,
            role="admin",
        )
    )
    await db_session.commit()
    other_token = create_access_token(
        user_id=other_user.id,
        clinic_id=other_clinic.id,
    )
    not_found = await client.put(
        f"{base}/{plan_id}/items/{item_id}/installments",
        headers={"Authorization": f"Bearer {other_token}"},
        json={"installments": 8},
    )
    assert not_found.status_code == 404, not_found.text


@pytest.mark.asyncio
async def test_catalog_is_recurring_flag_and_system_item_lock(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    """Catalog is_recurring is exposed via odontogram-treatments and editable on system items without breaking locked fields (#1530)."""
    # Elevate setup user to admin so catalog.write is granted
    membership = (
        await db_session.execute(
            select(ClinicMembership).where(
                ClinicMembership.clinic_id == UUID(setup["clinic_id"]),
                ClinicMembership.user_id == UUID(setup["user_id"]),
            )
        )
    ).scalar_one()
    membership.role = "admin"
    await db_session.commit()

    sys_id = await _seed_recurring_catalog_item(
        db_session,
        setup["clinic_id"],
        code="SYS-ORTHO-FEE",
        is_recurring=False,
        is_system=True,
    )

    # Resubmitting locked fields unchanged while toggling is_recurring succeeds
    get_r = await client.get(f"/api/v1/catalog/items/{sys_id}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text
    current = get_r.json()["data"]
    assert current["is_recurring"] is False

    upd_ok = await client.put(
        f"/api/v1/catalog/items/{sys_id}",
        headers=auth_headers,
        json={
            "internal_code": current["internal_code"],
            "category_id": current["category_id"],
            "pricing_strategy": current["pricing_strategy"],
            "treatment_scope": current["treatment_scope"],
            "is_diagnostic": current["is_diagnostic"],
            "requires_surfaces": current["requires_surfaces"],
            "is_recurring": True,
        },
    )
    assert upd_ok.status_code == 200, upd_ok.text
    assert upd_ok.json()["data"]["is_recurring"] is True

    # Exposed in /catalog/odontogram-treatments for TreatmentBar
    odo = await client.get("/api/v1/catalog/odontogram-treatments", headers=auth_headers)
    assert odo.status_code == 200, odo.text
    found = next(t for t in odo.json()["data"] if t["id"] == sys_id)
    assert found["is_recurring"] is True

    # Changing a locked field on the system item still returns 403
    upd_locked = await client.put(
        f"/api/v1/catalog/items/{sys_id}",
        headers=auth_headers,
        json={"internal_code": "RENAMED-CODE", "is_recurring": False},
    )
    assert upd_locked.status_code == 403, upd_locked.text
