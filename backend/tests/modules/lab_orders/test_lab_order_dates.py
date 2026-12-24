"""received_date / expected_date consistency on lab orders (#1398).

Leaving ``received`` must drop the receipt date, and neither the receipt
nor the expected date may lie before the date the work was sent. Run
through the HTTP routes (the list page's status selector sends only
``{"status": ...}``) and the ``update_lab_order_status`` agent tool.
"""

from uuid import UUID, uuid4

import pytest

from app.core.agents import AgentContext, AgentMode
from app.core.agents.tools.registry import tool_registry
from app.modules.contacts.models import Contact
from app.modules.lab_orders.tools import UpdateLabOrderStatusArgs, get_tools

P = "/api/v1/lab_orders"


async def _setup(client, db_session, auth_headers, test_clinic, test_patient):
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    lab = Contact(clinic_id=test_clinic.id, name="Lab", contact_type="lab", is_active=True)
    db_session.add(lab)
    await db_session.commit()
    response = await client.post(
        f"{P}/",
        json={
            "patient_id": str(test_patient.id),
            "lab_contact_id": str(lab.id),
            "work_type": "crown",
            "sent_date": "2026-11-20",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return headers, response.json()["data"]["id"], lab


@pytest.mark.asyncio
async def test_leaving_received_clears_received_date(
    client, db_session, auth_headers, test_clinic, test_patient
):
    headers, order_id, _ = await _setup(client, db_session, auth_headers, test_clinic, test_patient)

    received = await client.patch(f"{P}/{order_id}", json={"status": "received"}, headers=headers)
    assert received.status_code == 200, received.text
    assert received.json()["data"]["received_date"] is not None

    for next_status in ("ready", "received", "sent", "received", "cancelled"):
        response = await client.patch(
            f"{P}/{order_id}", json={"status": next_status}, headers=headers
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["status"] == next_status
        if next_status == "received":
            assert data["received_date"] is not None
        else:
            assert data["received_date"] is None, (next_status, data["received_date"])


@pytest.mark.asyncio
async def test_status_tool_leaving_received_clears_received_date(
    client, db_session, auth_headers, test_clinic, test_patient
):
    headers, order_id, _ = await _setup(client, db_session, auth_headers, test_clinic, test_patient)
    tool = next(t for t in get_tools() if t.name == "update_lab_order_status")
    ctx = AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=test_clinic.id,
        mode=AgentMode.SUPERVISED,
        permissions=["lab_orders.read", "lab_orders.write"],
        tools=tool_registry,
        db=db_session,
    )
    await tool.handler(ctx, UpdateLabOrderStatusArgs(order_id=UUID(order_id), status="received"))
    await tool.handler(ctx, UpdateLabOrderStatusArgs(order_id=UUID(order_id), status="ready"))

    detail = await client.get(f"{P}/{order_id}", headers=headers)
    assert detail.json()["data"]["status"] == "ready"
    assert detail.json()["data"]["received_date"] is None


@pytest.mark.asyncio
async def test_create_expected_date_before_sent_date_is_rejected(
    client, db_session, auth_headers, test_clinic, test_patient
):
    headers, _, lab = await _setup(client, db_session, auth_headers, test_clinic, test_patient)

    created = await client.post(
        f"{P}/",
        json={
            "patient_id": str(test_patient.id),
            "lab_contact_id": str(lab.id),
            "work_type": "crown",
            "sent_date": "2026-11-20",
            "expected_date": "2026-11-19",
        },
        headers=headers,
    )
    assert created.status_code == 422, created.text


@pytest.mark.asyncio
async def test_patch_dates_before_stored_sent_date_are_rejected(
    client, db_session, auth_headers, test_clinic, test_patient
):
    headers, order_id, _ = await _setup(client, db_session, auth_headers, test_clinic, test_patient)

    # Only one side is in the PATCH: compared against the stored sent_date.
    for body in (
        {"expected_date": "2026-11-19"},
        {"received_date": "2020-01-01"},
        {"status": "received", "received_date": "2026-11-19"},
    ):
        response = await client.patch(f"{P}/{order_id}", json=body, headers=headers)
        assert response.status_code == 422, (body, response.text)

    unchanged = (await client.get(f"{P}/{order_id}", headers=headers)).json()["data"]
    assert unchanged["status"] == "sent"
    assert unchanged["expected_date"] is None
    assert unchanged["received_date"] is None

    # Same day as sent_date is fine.
    ok = await client.patch(
        f"{P}/{order_id}",
        json={"expected_date": "2026-11-20", "status": "received", "received_date": "2026-11-20"},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["received_date"] == "2026-11-20"


async def _status_journal(db_session, clinic_id):
    from sqlalchemy import select

    from app.modules.activity_journal.models import ActivityJournalEntry

    return (
        (
            await db_session.execute(
                select(ActivityJournalEntry)
                .where(
                    ActivityJournalEntry.clinic_id == clinic_id,
                    ActivityJournalEntry.event_type == "lab_order.status_changed",
                )
                .order_by(ActivityJournalEntry.occurred_at)
            )
        )
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_status_change_is_journaled_as_the_user(
    client, db_session, auth_headers, test_clinic, test_patient
):
    """The journal row for a status change names who changed it (#1750)."""
    headers, order_id, _ = await _setup(client, db_session, auth_headers, test_clinic, test_patient)
    me = await client.get("/api/v1/auth/me", headers=headers)
    user_id = UUID(me.json()["data"]["user"]["id"])

    response = await client.patch(f"{P}/{order_id}", json={"status": "received"}, headers=headers)
    assert response.status_code == 200, response.text

    (entry,) = await _status_journal(db_session, test_clinic.id)
    assert entry.actor_id == user_id
    assert str(entry.source_entity_id) == order_id


@pytest.mark.asyncio
async def test_status_tool_journals_the_supervisor(
    client, db_session, auth_headers, test_clinic, test_patient
):
    """A copilot status change is the supervising user's action (#1750)."""
    headers, order_id, _ = await _setup(client, db_session, auth_headers, test_clinic, test_patient)
    me = await client.get("/api/v1/auth/me", headers=headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    tool = next(t for t in get_tools() if t.name == "update_lab_order_status")
    ctx = AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=test_clinic.id,
        mode=AgentMode.SUPERVISED,
        permissions=["lab_orders.read", "lab_orders.write"],
        tools=tool_registry,
        db=db_session,
        supervisor_id=user_id,
    )
    await tool.handler(ctx, UpdateLabOrderStatusArgs(order_id=UUID(order_id), status="received"))

    (entry,) = await _status_journal(db_session, test_clinic.id)
    assert entry.actor_id == user_id
