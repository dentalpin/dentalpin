"""orthodontics agent tools: the copilot can find a patient's case id.

``get_ortho_case_status`` and ``register_ortho_control`` take a
``case_id``, but the only tool that returned case ids was
``list_overdue_ortho_controls``. A case whose control is on time had no
id the agent could read, so it could not register that control (#1733).
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents import AgentContext, AgentMode
from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import hash_password
from app.modules.orthodontics.schemas import OrthoCaseCreate
from app.modules.orthodontics.service import OrthoCaseService
from app.modules.orthodontics.tools import get_tools


def _tool(name: str):
    tool = next((t for t in get_tools() if t.name == name), None)
    assert tool is not None, f"{name} is missing from the orthodontics tool set"
    return tool


async def _professional(db: AsyncSession, clinic_id) -> User:
    user = User(
        id=uuid4(),
        email=f"ortho-tools-{uuid4().hex[:6]}@t.c",
        password_hash=hash_password("TestPass1234"),
        first_name="Orto",
        last_name="Doncista",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic_id, role="dentist"))
    await db.commit()
    return user


def _ctx(db: AsyncSession, clinic_id, supervisor_id=None) -> AgentContext:
    return AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=clinic_id,
        mode=AgentMode.SUPERVISED,
        permissions=["orthodontics.cases.read", "orthodontics.controls.write"],
        tools=tool_registry,
        db=db,
        supervisor_id=supervisor_id,
    )


@pytest.mark.asyncio
async def test_agent_registers_control_on_a_case_that_is_not_overdue(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(
        db_session,
        test_clinic.id,
        OrthoCaseCreate(
            patient_id=test_patient.id,
            appliance_type="aligners",
            start_date=date(2026, 1, 15),
        ),
    )
    await db_session.commit()
    ctx = _ctx(db_session, test_clinic.id, supervisor_id=doc.id)

    # Not overdue: the overdue list cannot hand out this id.
    overdue = _tool("list_overdue_ortho_controls")
    result = await overdue.handler(ctx, overdue.parameters(limit=30))
    assert result["cases"] == []

    lister = _tool("list_patient_ortho_cases")
    assert lister.permissions == ["orthodontics.cases.read"]
    result = await lister.handler(ctx, lister.parameters(patient_id=test_patient.id))
    assert [c["id"] for c in result["cases"]] == [case.id]
    listed = result["cases"][0]
    assert listed["patient_id"] == test_patient.id
    assert listed["status"] == "active"
    assert listed["appliance_type"] == "aligners"

    # The listed id drives the status read and the control registration.
    status = _tool("get_ortho_case_status")
    result = await status.handler(ctx, status.parameters(case_id=listed["id"]))
    assert result["id"] == case.id

    register = _tool("register_ortho_control")
    result = await register.handler(
        ctx, register.parameters(case_id=listed["id"], aligner_number=2, next_control_weeks=4)
    )
    assert "error" not in result
    assert result["case_id"] == case.id

    result = await lister.handler(ctx, lister.parameters(patient_id=test_patient.id))
    assert result["cases"][0]["control_count"] == 1

    # Clinic scoped: the same patient id under another clinic lists nothing.
    other = _ctx(db_session, uuid4())
    result = await lister.handler(other, lister.parameters(patient_id=test_patient.id))
    assert result["cases"] == []
