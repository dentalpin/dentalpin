"""``GET /agents/audit``: your own tool calls, or the clinic's with ``agents.manage``."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents.models import Agent, AgentAuditLog, AgentSession
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password


@pytest.mark.asyncio
async def test_audit_lists_own_calls_unless_the_caller_manages_agents(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    admin_id = await db_session.scalar(
        select(ClinicMembership.user_id).where(
            ClinicMembership.clinic_id == test_clinic.id, ClinicMembership.role == "admin"
        )
    )
    dentist = User(
        email="audit-dentist@example.com",
        password_hash=hash_password("TestPass1234"),
        first_name="Audit",
        last_name="Dentist",
    )
    agent = Agent(clinic_id=test_clinic.id, name="a", type="fixture", mode="autonomous", config={})
    db_session.add_all([dentist, agent])
    await db_session.flush()
    db_session.add(ClinicMembership(user_id=dentist.id, clinic_id=test_clinic.id, role="dentist"))
    session = AgentSession(agent_id=agent.id, clinic_id=test_clinic.id)
    db_session.add(session)
    await db_session.flush()
    for supervisor_id, tool in ((admin_id, "x.admins"), (dentist.id, "x.own"), (None, "x.job")):
        db_session.add(
            AgentAuditLog(
                agent_id=agent.id,
                session_id=session.id,
                clinic_id=test_clinic.id,
                supervisor_id=supervisor_id,
                tool_name=tool,
                status="SUCCESS",
            )
        )
    await db_session.commit()
    token = create_access_token(dentist.id, token_version=dentist.token_version)
    dentist_headers = {"Authorization": f"Bearer {token}", "X-Clinic-Id": str(test_clinic.id)}

    async def tools(headers: dict) -> set[str]:
        response = await client.get("/api/v1/agents/audit", headers=headers)
        assert response.status_code == 200, response.text
        return {row["tool_name"] for row in response.json()["data"]}

    assert await tools(dentist_headers) == {"x.own"}
    assert await tools(auth_headers) == {"x.admins", "x.own", "x.job"}
