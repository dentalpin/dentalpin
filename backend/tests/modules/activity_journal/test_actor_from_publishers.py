"""activity_journal: the real publishers name the acting staff member.

The journal takes ``actor_id`` from the first ``_ACTOR_KEYS`` key in the
payload. These events were published without one, so their rows had no
actor and the staff filter never found them (#1953). Each step goes
through the HTTP route a staff member uses.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.activity_journal.models import ActivityJournalEntry
from tests.modules.billing.test_issue_billing_snapshot import _draft
from tests.modules.billing.test_issue_billing_snapshot import _patient as _billing_patient
from tests.test_treatment_plan import _seed_catalog_crown

EXPECTED = {
    "patient.created",
    "appointment.scheduled",
    "treatment_plan.treatment_added",
    "treatment_plan.treatment_removed",
    "treatment_plan.budget_sync_requested",
    "budget.sent",
    "budget.rejected",
    "invoice.sent",
    "recall.created",
    "patient.archived",
}


async def _ok(response, code: int = 200) -> dict:
    assert response.status_code == code, response.text
    return response.json()["data"] if response.content else {}


async def _plan_item(
    client: AsyncClient, headers: dict, patient_id: str, crown: str, plan_id: str, tooth: int
) -> str:
    treatment = await _ok(
        await client.post(
            f"/api/v1/odontogram/patients/{patient_id}/treatments",
            headers=headers,
            json={"catalog_item_id": crown, "tooth_numbers": [tooth], "status": "planned"},
        ),
        201,
    )
    item = await _ok(
        await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
            headers=headers,
            json={"treatment_id": treatment["id"]},
        ),
        201,
    )
    return item["id"]


@pytest.mark.asyncio
async def test_staff_actions_are_attributed_to_the_acting_user(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    me = await _ok(await client.get("/api/v1/auth/me", headers=auth_headers))
    actor = UUID(me["user"]["id"])
    clinic_id = test_clinic.id
    headers = auth_headers
    crown = await _seed_catalog_crown(db_session, clinic_id)
    # The booked professional is a different user, so the actor cannot
    # come from ``professional_id`` by accident.
    dentist = User(
        email="dentist-jac@example.com", password_hash="x", first_name="D", last_name="G"
    )
    db_session.add(dentist)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=dentist.id, clinic_id=clinic_id, role="dentist")
    )
    await db_session.commit()

    patient = await _ok(
        await client.post(
            "/api/v1/patients",
            headers=headers,
            json={"first_name": "Ana", "last_name": "Ruiz", "phone": "+34600111222"},
        ),
        201,
    )
    patient_id = patient["id"]
    # Some subscribers write in their own session: they need committed rows.
    await db_session.commit()

    start = (datetime.now(UTC) + timedelta(days=3)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    await _ok(
        await client.post(
            "/api/v1/agenda/appointments",
            headers=headers,
            json={
                "patient_id": patient_id,
                "professional_id": str(dentist.id),
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(minutes=30)).isoformat(),
            },
        ),
        201,
    )

    plans = "/api/v1/treatment_plan/treatment-plans"
    plan = await _ok(
        await client.post(plans, headers=headers, json={"patient_id": patient_id, "title": "x"}),
        201,
    )
    plan_id = plan["id"]
    await _plan_item(client, headers, patient_id, crown, plan_id, 16)
    dropped = await _plan_item(client, headers, patient_id, crown, plan_id, 26)
    await _ok(await client.delete(f"{plans}/{plan_id}/items/{dropped}", headers=headers), 204)
    # The test session is shared across requests: re-read the plan items.
    await db_session.commit()
    db_session.expire_all()
    budget_id = (
        await _ok(await client.post(f"{plans}/{plan_id}/confirm", headers=headers, json={}))
    )["budget_id"]
    await _ok(await client.post(f"{plans}/{plan_id}/sync-budget", headers=headers))
    await _ok(
        await client.post(f"/api/v1/budget/budgets/{budget_id}/send", headers=headers, json={})
    )
    await _ok(
        await client.post(
            f"/api/v1/budget/budgets/{budget_id}/reject", headers=headers, json={"reason": "price"}
        )
    )

    billed = await _billing_patient(
        db_session, test_clinic, national_id="12345678Z", national_id_type="dni", email="p@x.es"
    )
    invoice = await _draft(db_session, test_clinic, billed)
    await _ok(
        await client.post(f"/api/v1/billing/invoices/{invoice.id}/issue", json={}, headers=headers)
    )
    await _ok(
        await client.post(
            f"/api/v1/billing/invoices/{invoice.id}/send-email",
            json={"send_method": "email"},
            headers=headers,
        )
    )

    await _ok(
        await client.post(
            "/api/v1/recalls/",
            headers=headers,
            json={"patient_id": patient_id, "due_month": "2027-06-01", "reason": "hygiene"},
        ),
        201,
    )
    await _ok(await client.delete(f"/api/v1/patients/{patient_id}", headers=headers), 204)

    rows = (
        (
            await db_session.execute(
                select(ActivityJournalEntry).where(ActivityJournalEntry.clinic_id == clinic_id)
            )
        )
        .scalars()
        .all()
    )
    actors = {row.event_type: row.actor_id for row in rows if row.event_type in EXPECTED}
    assert set(actors) == EXPECTED
    assert actors == dict.fromkeys(EXPECTED, actor)
