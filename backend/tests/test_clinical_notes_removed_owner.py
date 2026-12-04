"""Notes on a removed plan item or a deleted plan stay visible (#1401).

Removing the last plan item soft-deletes its planned Treatment and deleting
a plan soft-deletes the plan. The notes stay attached (module CLAUDE.md), so
the patient feed and the per-owner list must keep returning them, flagged
``linked.removed``. Writing a new note on a removed owner is still refused.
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

NOTES = "/api/v1/clinical_notes"


async def _setup(db: AsyncSession, client: AsyncClient, h: dict) -> dict:
    me = await client.get("/api/v1/auth/me", headers=h)
    user_id = me.json()["data"]["user"]["id"]
    clinic = Clinic(id=uuid4(), name="C", tax_id="B99999999", address={}, settings={})
    db.add(clinic)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="dentist"))
    vat = VatType(clinic_id=clinic.id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db.add(vat)
    await db.flush()
    cat = TreatmentCategory(clinic_id=clinic.id, key="r", names={"es": "R"}, is_system=True)
    db.add(cat)
    await db.flush()
    crown = TreatmentCatalogItem(
        clinic_id=clinic.id,
        category_id=cat.id,
        internal_code="CR",
        names={"es": "Corona"},
        default_price=Decimal("500.00"),
        pricing_strategy="per_tooth",
        treatment_scope="tooth",
        vat_type_id=vat.id,
    )
    db.add(crown)
    await db.flush()
    db.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic.id,
            catalog_item_id=crown.id,
            odontogram_treatment_type="crown",
            clinical_category="restauradora",
            visualization_rules=[],
            visualization_config={},
        )
    )
    await db.commit()
    p = await client.post(
        "/api/v1/patients", headers=h, json={"first_name": "Ana", "last_name": "P"}
    )
    other = await client.post(
        "/api/v1/patients", headers=h, json={"first_name": "Otro", "last_name": "Q"}
    )
    return {
        "pid": p.json()["data"]["id"],
        "other_pid": other.json()["data"]["id"],
        "crown": str(crown.id),
    }


async def _feed(client: AsyncClient, h: dict, pid: str) -> dict[str, dict]:
    r = await client.get(f"{NOTES}/patients/{pid}/recent", headers=h)
    assert r.status_code == 200, r.text
    return {e["body"]: e["linked"] for e in r.json()["data"]}


async def _note(client, h, note_type, owner_type, owner_id, body):
    return await client.post(
        f"{NOTES}/notes",
        headers=h,
        json={"note_type": note_type, "owner_type": owner_type, "owner_id": owner_id, "body": body},
    )


@pytest.mark.asyncio
async def test_notes_survive_item_removal_and_plan_deletion(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    h = auth_headers
    s = await _setup(db_session, client, h)
    pid = s["pid"]
    tr = await client.post(
        f"/api/v1/odontogram/patients/{pid}/treatments",
        headers=h,
        json={"catalog_item_id": s["crown"], "tooth_numbers": [16], "status": "planned"},
    )
    assert tr.status_code == 201, tr.text
    tid = tr.json()["data"]["id"]
    plan = await client.post(
        "/api/v1/treatment_plan/treatment-plans", headers=h, json={"patient_id": pid}
    )
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["data"]["id"]
    item = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=h,
        json={"treatment_id": tid},
    )
    assert item.status_code == 201, item.text
    item_id = item.json()["data"]["id"]

    t_body = "Patient declined crown on 16: cost"
    p_body = "Plan discussed, wants to think about it"
    assert (await _note(client, h, "treatment", "treatment", tid, t_body)).status_code == 201
    assert (await _note(client, h, "treatment_plan", "plan", plan_id, p_body)).status_code == 201

    feed = await _feed(client, h, pid)
    assert t_body in feed and p_body in feed

    # Removing the last item soft-deletes the planned crown.
    rm = await client.delete(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}", headers=h
    )
    assert rm.status_code == 204, rm.text

    feed = await _feed(client, h, pid)
    assert t_body in feed, "treatment note vanished after its plan item was removed"
    assert feed[t_body]["removed"] is True
    assert feed[t_body]["label"] == "Corona"
    assert feed[t_body]["tooth_number"] == 16
    assert feed[p_body]["removed"] is False  # the plan itself is still live

    by_owner = await client.get(
        f"{NOTES}/notes", headers=h, params={"owner_type": "treatment", "owner_id": tid}
    )
    assert by_owner.status_code == 200, by_owner.text
    assert [n["body"] for n in by_owner.json()["data"]] == [t_body]

    # No new note on a removed owner.
    assert (await _note(client, h, "treatment", "treatment", tid, "late")).status_code == 404

    d = await client.delete(f"/api/v1/treatment_plan/treatment-plans/{plan_id}", headers=h)
    assert d.status_code == 204, d.text

    feed = await _feed(client, h, pid)
    assert p_body in feed, "plan note vanished after the plan was deleted"
    assert feed[p_body]["removed"] is True
    assert t_body in feed

    by_plan = await client.get(
        f"{NOTES}/notes", headers=h, params={"owner_type": "plan", "owner_id": plan_id}
    )
    assert by_plan.status_code == 200, by_plan.text
    assert [n["body"] for n in by_plan.json()["data"]] == [p_body]
    assert (await _note(client, h, "treatment_plan", "plan", plan_id, "late")).status_code == 404

    # Still patient-scoped: the other patient's feed shows none of it.
    assert await _feed(client, h, s["other_pid"]) == {}
