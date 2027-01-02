"""Tests for GDPR Art. 17 erasure coverage of core agent tables (#685)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents.models import Agent, AgentApprovalQueue, AgentAuditLog, AgentSession
from app.core.auth.models import Clinic
from app.core.erasure.registry import SubjectErasureRegistry, erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.patients.models import Patient


async def _make_agent_and_session(
    db: AsyncSession,
    clinic_id,
    *,
    session_metadata: dict | None = None,
) -> tuple[Agent, AgentSession]:
    agent = Agent(
        id=uuid4(),
        clinic_id=clinic_id,
        name="Copilot",
        type="copilot",
        mode="supervised",
        config={},
        status="active",
    )
    db.add(agent)
    await db.flush()

    session = AgentSession(
        id=uuid4(),
        agent_id=agent.id,
        clinic_id=clinic_id,
        status="active",
        session_metadata=session_metadata or {},
    )
    db.add(session)
    await db.flush()
    return agent, session


@pytest.mark.asyncio
async def test_erasure_redacts_agent_audit_logs_and_reports_agents_coverage(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    """Reproduces #685: erased patient PII must not survive in core agent tables,
    and the DSR coverage list must include an honest ``agents`` scope row."""
    from app.core.erasure.registry import register_core_contributors

    test_patient.email = "olivia.wilson@example.com"
    test_patient.phone = "+34600111222"
    test_patient.national_id = "12345678Z"

    other_patient = Patient(
        id=uuid4(),
        clinic_id=test_clinic.id,
        first_name="Other",
        last_name="Patient",
        email="other.patient@example.com",
        phone="+34600999888",
        national_id="87654321X",
    )
    db_session.add(other_patient)
    await db_session.flush()

    pid = str(test_patient.id)
    other_pid = str(other_patient.id)

    agent, session = await _make_agent_and_session(
        db_session,
        test_clinic.id,
        session_metadata={
            "patient_id": pid,
            "email": "olivia.wilson@example.com",
            "phone": "+34600111222",
            "national_id": "12345678Z",
            "topic": "recall",
        },
    )

    # 1. Successful tool call returning the patient's PII verbatim.
    get_log = AgentAuditLog(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.get_patient",
        tool_arguments={"patient_id": pid},
        result={
            "id": pid,
            "full_name": "Olivia Wilson",
            "email": "olivia.wilson@example.com",
            "phone": "+34600111222",
            "dni": "12345678Z",
            "status": "active",
        },
        status="success",
        execution_time_ms=12,
    )

    # 2. Failed tool call whose arguments and error carry PII.
    failed_log = AgentAuditLog(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.update_patient",
        tool_arguments={
            "patient_id": pid,
            "email": "olivia.wilson@example.com",
            "phone": "+34600111222",
        },
        result=None,
        error="Validation failed for olivia.wilson@example.com",
        status="failed",
        execution_time_ms=3,
    )

    # 3. Search tool call containing BOTH the erased patient and another patient.
    search_log = AgentAuditLog(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.search_patients",
        tool_arguments={"query": "Patient"},
        result={
            "total": 2,
            "patients": [
                {
                    "id": pid,
                    "full_name": "Olivia Wilson",
                    "email": "olivia.wilson@example.com",
                    "phone": "+34600111222",
                },
                {
                    "id": other_pid,
                    "full_name": "Other Patient",
                    "email": "other.patient@example.com",
                    "phone": "+34600999888",
                },
            ],
        },
        status="success",
        execution_time_ms=15,
    )

    # 4. Approval queue entry referencing the erased patient.
    approval = AgentApprovalQueue(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.update_patient",
        arguments={
            "patient_id": pid,
            "email": "olivia.wilson@example.com",
            "phone": "+34600111222",
        },
        status="pending",
        review_notes="Confirm change to olivia.wilson@example.com",
    )

    db_session.add_all([get_log, failed_log, search_log, approval])
    await db_session.flush()

    for cat in ("email", "phone", "identity"):
        await RetentionService.create(
            db_session,
            test_clinic.id,
            RetentionPolicyCreate(data_category=cat, retention_years=0),
        )

    erasure_registry.clear()
    try:
        register_core_contributors(erasure_registry)
        result = await ErasureService.execute(
            db_session,
            test_clinic.id,
            patient_id=test_patient.id,
            categories=["email", "phone", "identity"],
            rationale="Art.17 erasure request",
        )
    finally:
        erasure_registry.clear()

    assert result is not None
    coverage = {c.scope: c for c in result.coverage}
    assert "agents" in coverage
    assert coverage["agents"].status == "erased"

    await db_session.refresh(get_log)
    await db_session.refresh(failed_log)
    await db_session.refresh(search_log)
    await db_session.refresh(approval)
    await db_session.refresh(session)

    # Erased patient's PII is redacted across all three core agent tables.
    assert get_log.result is not None
    assert get_log.result["email"] == "[erased]"
    assert get_log.result["phone"] == "[erased]"
    assert get_log.result["dni"] == "[erased]"
    assert get_log.result["id"] == pid

    assert failed_log.tool_arguments["email"] == "[erased]"
    assert failed_log.tool_arguments["phone"] == "[erased]"
    assert failed_log.error is None

    # Search result redacts only the erased patient, never the other patient.
    assert search_log.result is not None
    erased_entry, other_entry = search_log.result["patients"]
    assert erased_entry["email"] == "[erased]"
    assert erased_entry["phone"] == "[erased]"
    assert other_entry["email"] == "other.patient@example.com"
    assert other_entry["phone"] == "+34600999888"

    # Approval queue arguments and review_notes are scrubbed.
    assert approval.arguments["email"] == "[erased]"
    assert approval.arguments["phone"] == "[erased]"
    assert approval.review_notes is None

    # Session metadata is scrubbed while non-PII metadata stays.
    assert session.session_metadata["email"] == "[erased]"
    assert session.session_metadata["phone"] == "[erased]"
    assert session.session_metadata["national_id"] == "[erased]"
    assert session.session_metadata["topic"] == "recall"


@pytest.mark.asyncio
async def test_erasure_only_redacts_requested_categories_in_agent_logs(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    """An email-only erasure redacts email keys but leaves phone keys intact."""
    from app.core.erasure.registry import register_core_contributors

    pid = str(test_patient.id)
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    log = AgentAuditLog(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.get_patient",
        tool_arguments={"patient_id": pid},
        result={"id": pid, "email": "keep-not@example.com", "phone": "+34600111222"},
        status="success",
        execution_time_ms=5,
    )
    db_session.add(log)
    await db_session.flush()

    await RetentionService.create(
        db_session,
        test_clinic.id,
        RetentionPolicyCreate(data_category="email", retention_years=0),
    )

    erasure_registry.clear()
    try:
        register_core_contributors(erasure_registry)
        result = await ErasureService.execute(
            db_session,
            test_clinic.id,
            patient_id=test_patient.id,
            categories=["email"],
            rationale="Art.17 email only",
        )
    finally:
        erasure_registry.clear()

    assert result is not None
    assert {c.scope: c.status for c in result.coverage}["agents"] == "erased"

    await db_session.refresh(log)
    assert log.result is not None
    assert log.result["email"] == "[erased]"
    assert log.result["phone"] == "+34600111222"


@pytest.mark.asyncio
async def test_agents_contributor_reports_retained_and_not_applicable(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    """Retained-only runs report ``retained`` without mutating logs;
    unrelated categories report ``not_applicable``."""
    from app.core.agents.erasure import AgentsErasureContributor

    contributor = AgentsErasureContributor()
    pid = str(test_patient.id)
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    log = AgentAuditLog(
        id=uuid4(),
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        tool_name="patients.get_patient",
        tool_arguments={"patient_id": pid},
        result={"id": pid, "email": "retained@example.com"},
        status="success",
        execution_time_ms=4,
    )
    db_session.add(log)
    await db_session.flush()

    retained_cov = await contributor.erase(
        test_clinic.id, test_patient.id, [], ["email"], db_session
    )
    assert retained_cov.scope == "agents"
    assert retained_cov.status == "retained"

    na_cov = await contributor.erase(
        test_clinic.id, test_patient.id, ["marketing_preferences"], [], db_session
    )
    assert na_cov.scope == "agents"
    assert na_cov.status == "not_applicable"

    refreshed = (
        await db_session.execute(select(AgentAuditLog).where(AgentAuditLog.id == log.id))
    ).scalar_one()
    assert refreshed.result is not None
    assert refreshed.result["email"] == "retained@example.com"


def test_core_contributors_register_alongside_all_modules_without_conflict() -> None:
    """Core ``agents`` contributor registers alongside all shipped modules,
    is idempotent on repeated calls, and survives ``unregister_module``."""
    from app.core.erasure.registry import register_core_contributors
    from app.core.plugins.loader import discover_modules

    registry = SubjectErasureRegistry()
    register_core_contributors(registry)
    # Idempotent when mount_modules is called more than once.
    register_core_contributors(registry)
    for module in discover_modules():
        registry.register_from(module)

    assert "agents" in registry.scopes()
    registry.unregister_module("gdpr")
    assert "agents" in registry.scopes()
