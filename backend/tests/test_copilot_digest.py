"""Copilot morning digest (proactivity v1).

Covers the settings opt-in (PATCH validation + recipient defaulting)
and the task itself: disabled clinics are skipped, enabled clinics get
one digest built through the tool registry with the recipient's role
permissions, and ``copilot.digest.sent`` is published.

The task opens its own sessions via ``async_session_maker``, so test
fixtures must be committed before invoking it.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings as app_settings
from app.core.events import event_bus
from app.core.events.types import EventType
from app.core.llm.factory import ANTHROPIC_SPEC
from app.core.llm.registry import llm_provider_registry
from app.database import engine
from app.modules.copilot.service import CopilotSettingsService
from app.modules.copilot.tasks import send_morning_digests


@pytest_asyncio.fixture(autouse=True)
async def _dispose_global_pool():
    """Drop the global engine's pool around every test.

    ``send_morning_digests`` opens sessions through the global
    ``async_session_maker``; lingering pool connections from a previous
    test's event loop trigger "attached to a different loop" (same
    pattern as ``test_patient_timeline.py``).
    """
    await engine.dispose()
    yield
    await engine.dispose()


async def _set_clinic_tz(db: AsyncSession, clinic_id, tz: str) -> None:
    await db.execute(
        text("UPDATE clinics SET timezone = :tz WHERE id = :id"), {"tz": tz, "id": clinic_id}
    )
    await db.commit()


@pytest.mark.asyncio
async def test_settings_patch_enables_digest_and_defaults_recipient(
    client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"digest_enabled": True, "digest_hour": 7},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["digest_enabled"] is True
    assert data["digest_hour"] == 7
    # Recipient defaults to the user who flipped the switch.
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert data["digest_recipient_user_ids"] == [me.json()["data"]["user"]["id"]]


@pytest.mark.asyncio
async def test_settings_patch_digest_only_does_not_require_openai_key(
    client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    """Digest opt-in is no-LLM: must work even when OPENAI_API_KEY is unset."""
    monkeypatch.setattr(app_settings, "OPENAI_API_KEY", "")
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"digest_enabled": True},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text


@pytest.mark.asyncio
async def test_settings_patch_provider_change_requires_openai_key(
    client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    monkeypatch.setattr(app_settings, "OPENAI_API_KEY", "")
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"provider": "openai"},
        headers=auth_headers,
    )
    assert res.status_code == 400
    assert "OPENAI_API_KEY" in res.text


@pytest.mark.asyncio
async def test_settings_patch_provider_change_requires_anthropic_key(
    client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    monkeypatch.setattr(app_settings, "ANTHROPIC_API_KEY", "")
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"provider": "anthropic"},
        headers=auth_headers,
    )
    assert res.status_code == 400
    assert "ANTHROPIC_API_KEY" in res.text


@pytest.mark.asyncio
async def test_settings_patch_provider_change_to_ollama_needs_no_key(
    client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """Ollama is keyless: selecting it must not hit the missing-key guard."""
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"provider": "ollama"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["provider"] == "ollama"
    assert body["model"] == app_settings.COPILOT_MODEL_CHAT_OLLAMA


@pytest.mark.asyncio
async def test_settings_patch_provider_switch_defaults_model(
    client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    """Switching provider without naming a model must not keep the other vendor's model id."""
    monkeypatch.setattr(app_settings, "ANTHROPIC_API_KEY", "test-key")
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"provider": "anthropic"},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["provider"] == "anthropic"
    assert body["model"] == app_settings.COPILOT_MODEL_CHAT_ANTHROPIC


@pytest.mark.asyncio
async def test_settings_patch_uses_registered_provider_metadata(
    client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    spec = replace(
        ANTHROPIC_SPEC,
        name="registry-test",
        label="Registry Test",
        default_model="registry-default-model",
    )
    llm_provider_registry.register(spec)
    monkeypatch.setattr(app_settings, "ANTHROPIC_API_KEY", "")

    try:
        response = await client.patch(
            "/api/v1/copilot/settings",
            json={"provider": spec.name},
            headers=auth_headers,
        )
        assert response.status_code == 400
        assert spec.api_key_setting is not None
        assert spec.api_key_setting in response.text

        monkeypatch.setattr(app_settings, "ANTHROPIC_API_KEY", "test-key")
        response = await client.patch(
            "/api/v1/copilot/settings",
            json={"provider": spec.name},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["model"] == spec.default_model
    finally:
        llm_provider_registry.unregister(spec.name)


@pytest.mark.asyncio
async def test_settings_patch_rejects_bad_hour(
    client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"digest_hour": 25},
        headers=auth_headers,
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_digest_skips_disabled_clinics(db_session: AsyncSession, test_clinic) -> None:
    await CopilotSettingsService.get_or_create(db_session, test_clinic.id)
    await db_session.commit()

    seen: list[dict] = []
    event_bus.subscribe(EventType.COPILOT_DIGEST_SENT, lambda data: seen.append(data))
    await send_morning_digests(datetime(2032, 1, 5, 8, 0))
    assert seen == []


@pytest.mark.asyncio
async def test_digest_sends_for_enabled_clinic(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    # The /me user is admin of test_clinic (conftest fixture).
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]

    from uuid import UUID

    # Pin the clinic to UTC so the hour gate is unambiguous (the digest
    # hour is interpreted in the clinic's timezone, v2).
    await _set_clinic_tz(db_session, test_clinic.id, "UTC")
    row = await CopilotSettingsService.update(
        db_session,
        test_clinic.id,
        {"digest_enabled": True, "digest_hour": 8},
        acting_user_id=UUID(user_id),
    )
    assert row.digest_recipient_user_ids == [user_id]
    await db_session.commit()

    seen: list[dict] = []
    event_bus.subscribe(EventType.COPILOT_DIGEST_SENT, lambda data: seen.append(data))

    # Hour mismatch → nothing.
    await send_morning_digests(datetime(2032, 1, 5, 9, 0, tzinfo=UTC))
    assert seen == []

    # Hour match → one digest, event published.
    await send_morning_digests(datetime(2032, 1, 5, 8, 0, tzinfo=UTC))
    assert len(seen) == 1
    assert seen[0]["clinic_id"] == str(test_clinic.id)
    assert seen[0]["recipient_user_id"] == user_id
    assert seen[0]["date"] == "2032-01-05"


@pytest.mark.asyncio
async def test_digest_audit_trail_lands_in_agent_logs(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """Digest tool calls go through the registry → audit rows exist."""
    from uuid import UUID

    from app.core.agents.models import AgentAuditLog

    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    await _set_clinic_tz(db_session, test_clinic.id, "UTC")
    await CopilotSettingsService.update(
        db_session,
        test_clinic.id,
        {"digest_enabled": True, "digest_hour": 6},
        acting_user_id=UUID(me.json()["data"]["user"]["id"]),
    )
    await db_session.commit()

    await send_morning_digests(datetime(2032, 1, 6, 6, 0, tzinfo=UTC))

    names = list(
        await db_session.scalars(
            select(AgentAuditLog.tool_name).where(AgentAuditLog.clinic_id == test_clinic.id)
        )
    )
    assert "agenda.get_day_overview" in names
    assert "recalls.list_due_recalls" in names
    assert "budget.list_budgets" in names


@pytest.mark.asyncio
async def test_digest_hour_is_clinic_timezone(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """The hour gate compares against the clinic's local hour, not UTC."""
    from uuid import UUID

    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    # Fixed UTC+5 offset (no DST) → 06:00 UTC is 11:00 local.
    await _set_clinic_tz(db_session, test_clinic.id, "Etc/GMT-5")
    await CopilotSettingsService.update(
        db_session,
        test_clinic.id,
        {"digest_enabled": True, "digest_hour": 11},
        acting_user_id=UUID(user_id),
    )
    await db_session.commit()

    seen: list[dict] = []
    event_bus.subscribe(EventType.COPILOT_DIGEST_SENT, lambda data: seen.append(data))

    # 11:00 UTC would match a naive server-local gate but is 16:00 local.
    await send_morning_digests(datetime(2032, 1, 6, 11, 0, tzinfo=UTC))
    assert seen == []

    # 06:00 UTC == 11:00 in the clinic's timezone → fires.
    await send_morning_digests(datetime(2032, 1, 6, 6, 0, tzinfo=UTC))
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_digest_sends_one_email_per_recipient(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """Two recipients → two digests, each scoped to its own user."""
    from uuid import UUID, uuid4

    from app.core.auth.models import ClinicMembership, User
    from app.core.auth.service import hash_password

    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    admin_id = me.json()["data"]["user"]["id"]

    # A second clinic member.
    other = User(
        id=uuid4(),
        email="recall.staff@demo.clinic",
        password_hash=hash_password("TestPass1234"),
        first_name="Reca",
        last_name="Staff",
        is_active=True,
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(), user_id=other.id, clinic_id=test_clinic.id, role="receptionist"
        )
    )
    await _set_clinic_tz(db_session, test_clinic.id, "UTC")
    await CopilotSettingsService.update(
        db_session,
        test_clinic.id,
        {
            "digest_enabled": True,
            "digest_hour": 8,
            "digest_recipient_user_ids": [admin_id, str(other.id)],
        },
        acting_user_id=UUID(admin_id),
    )
    await db_session.commit()

    seen: list[dict] = []
    event_bus.subscribe(EventType.COPILOT_DIGEST_SENT, lambda data: seen.append(data))
    await send_morning_digests(datetime(2032, 1, 5, 8, 0, tzinfo=UTC))
    recipients = {e["recipient_user_id"] for e in seen}
    assert recipients == {admin_id, str(other.id)}


@pytest.mark.asyncio
async def test_settings_patch_rejects_non_member_recipient(
    client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    from uuid import uuid4

    res = await client.patch(
        "/api/v1/copilot/settings",
        json={"digest_enabled": True, "digest_recipient_user_ids": [str(uuid4())]},
        headers=auth_headers,
    )
    assert res.status_code == 400
    assert "clinic members" in res.text.lower()


async def _enable_digest_for_me(
    db: AsyncSession, client: AsyncClient, auth_headers: dict, clinic_id
) -> str:
    from uuid import UUID

    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    await _set_clinic_tz(db, clinic_id, "UTC")
    await CopilotSettingsService.update(
        db,
        clinic_id,
        {"digest_enabled": True, "digest_hour": 8},
        acting_user_id=UUID(user_id),
    )
    await db.commit()
    return user_id


@pytest.mark.asyncio
async def test_digest_reuses_one_agent_and_session_across_days(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """Daily runs must not add an agent + session row each morning (#1277)."""
    from app.core.agents.models import Agent, AgentSession

    await _enable_digest_for_me(db_session, client, auth_headers, test_clinic.id)

    for day in (5, 6, 7):
        await send_morning_digests(datetime(2032, 1, day, 8, 0, tzinfo=UTC))

    agents = list(await db_session.scalars(select(Agent).where(Agent.clinic_id == test_clinic.id)))
    assert len(agents) == 1, [a.name for a in agents]
    sessions = list(
        await db_session.scalars(
            select(AgentSession).where(
                AgentSession.clinic_id == test_clinic.id,
                AgentSession.session_metadata.op("->>")("surface") == "copilot_digest",
            )
        )
    )
    assert len(sessions) == 1


@pytest.mark.asyncio
async def test_digest_shares_the_clinic_copilot_agent(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """The digest attaches to the clinic's existing copilot agent (chat/Pending)."""
    from app.core.agents.models import Agent

    resp = await client.get("/api/v1/copilot/pending", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    await _enable_digest_for_me(db_session, client, auth_headers, test_clinic.id)

    await send_morning_digests(datetime(2032, 1, 5, 8, 0, tzinfo=UTC))

    agents = list(await db_session.scalars(select(Agent).where(Agent.clinic_id == test_clinic.id)))
    assert [a.name for a in agents] == ["Copilot"]


@pytest.mark.asyncio
async def test_digest_picks_oldest_of_legacy_duplicate_agents(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic
) -> None:
    """Clinics left with one "Copilot digest" agent per past morning keep
    them all (history), and new runs attach to the oldest one."""
    from datetime import timedelta

    from app.core.agents.models import Agent, AgentAuditLog, AgentSession

    user_id = await _enable_digest_for_me(db_session, client, auth_headers, test_clinic.id)
    base = datetime(2031, 12, 1, tzinfo=UTC)
    legacy = []
    # Insert newest first so insertion order differs from age order.
    for i in (2, 0, 1):
        agent = Agent(
            clinic_id=test_clinic.id,
            name="Copilot digest",
            type="copilot",
            mode="autonomous",
            config={},
        )
        db_session.add(agent)
        await db_session.flush()
        agent.created_at = base + timedelta(days=i)
        legacy.append((i, agent.id))
    await db_session.commit()
    oldest_id = next(aid for i, aid in legacy if i == 0)

    for day in (5, 6):
        await send_morning_digests(datetime(2032, 1, day, 8, 0, tzinfo=UTC))

    agent_ids = set(
        await db_session.scalars(select(Agent.id).where(Agent.clinic_id == test_clinic.id))
    )
    assert agent_ids == {aid for _, aid in legacy}
    sessions = list(
        await db_session.scalars(
            select(AgentSession).where(
                AgentSession.clinic_id == test_clinic.id,
                AgentSession.session_metadata.op("->>")("surface") == "copilot_digest",
            )
        )
    )
    assert [(s.agent_id, str(s.supervisor_id)) for s in sessions] == [(oldest_id, user_id)]
    audit_agents = set(
        await db_session.scalars(
            select(AgentAuditLog.agent_id).where(AgentAuditLog.clinic_id == test_clinic.id)
        )
    )
    assert audit_agents == {oldest_id}


@pytest.mark.asyncio
async def test_digest_keeps_data_after_many_runs_in_one_process(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, test_clinic, monkeypatch
) -> None:
    """The reused digest session must not hit the chat's lifetime guardrail
    cap (100 calls per session, in-process): 40 mornings x 3 reads would
    block every call from day 34 on and the digest would go silent."""
    from types import SimpleNamespace

    from app.core.agents import guardrails

    user_id = await _enable_digest_for_me(db_session, client, auth_headers, test_clinic.id)
    # A minute or more between runs, so only the lifetime cap is in play.
    clock = [1000.0]
    monkeypatch.setattr(guardrails, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    seen: list[dict] = []
    event_bus.subscribe(EventType.COPILOT_DIGEST_SENT, lambda data: seen.append(data))
    for day in range(40):
        clock[0] += 3600
        await send_morning_digests(datetime(2032, 2, 1, 8, 0, tzinfo=UTC) + timedelta(days=day))

    mine = [e for e in seen if e["recipient_user_id"] == user_id]
    assert len(mine) == 40, f"digest stopped after {len(mine)} runs"


@pytest.mark.asyncio
async def test_digest_reports_real_totals_and_skips_cancelled_appointments(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict,
    test_clinic,
    test_patient,
    monkeypatch,
) -> None:
    """60 overdue recalls and 55 sent budgets must not read as 30 / 20, and
    a cancelled or no-show appointment is not one of today's appointments."""
    import re
    from datetime import date
    from uuid import UUID, uuid4

    from app.core.auth.models import ClinicMembership, User
    from app.modules.agenda.service import AppointmentService
    from app.modules.budget.models import Budget
    from app.modules.copilot import tasks
    from app.modules.recalls.models import Recall

    user_id = await _enable_digest_for_me(db_session, client, auth_headers, test_clinic.id)
    user = await db_session.get(User, UUID(user_id))
    for i in range(60):
        db_session.add(
            Recall(
                id=uuid4(),
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                due_month=date(2020, 1 + i % 12, 1),
                reason="checkup",
                status="pending",
            )
        )
    for i in range(55):
        db_session.add(
            Budget(
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                budget_number=f"PRES-2031-{i:04d}",
                status="sent",
                valid_from=date(2031, 1, 1),
                created_by=user.id,
            )
        )
    membership = await db_session.scalar(
        select(ClinicMembership).where(
            ClinicMembership.clinic_id == test_clinic.id, ClinicMembership.user_id == user.id
        )
    )
    membership.is_professional = True
    for hour, status in ((9, "scheduled"), (10, "cancelled"), (11, "no_show")):
        appt = await AppointmentService.create_appointment(
            db_session,
            test_clinic.id,
            {
                "patient_id": test_patient.id,
                "professional_id": user.id,
                "start_time": datetime(2032, 1, 5, hour, 0, tzinfo=UTC),
                "end_time": datetime(2032, 1, 5, hour, 30, tzinfo=UTC),
            },
            send_patient_notification=False,
        )
        appt.status = status
    await db_session.commit()

    sent: list[dict] = []

    class _CapturingEmail:
        async def send_templated(self, **kwargs):
            sent.append(kwargs)
            return type("R", (), {"status": type("S", (), {"value": "sent"})()})()

    monkeypatch.setattr(tasks, "EmailService", _CapturingEmail)
    await send_morning_digests(datetime(2032, 1, 5, 8, 0, tzinfo=UTC))
    assert len(sent) == 1

    from app.core.email.service import EmailService

    renderer = EmailService()
    renderer._initialize()
    html = renderer._render_template("copilot_morning_digest", "en", sent[0]["context"])
    headings = re.findall(r"<h3>(.*?)</h3>", html)
    assert headings == [
        "Today's appointments (1)",
        "Overdue recalls (60)",
        "Unanswered budgets (55)",
    ]
    # The rows shown stay bounded, and the email says how many are left out.
    assert html.count("Priority</div>") == tasks.DIGEST_SECTION_LIMIT
    assert "+10 more" in html
    assert "+5 more" in html
    # Every locale shows the real totals too.
    from app.core.email.service import TEMPLATES_DIR

    for loc in sorted(p.name for p in TEMPLATES_DIR.iterdir() if p.is_dir()):
        page = renderer._render_template("copilot_morning_digest", loc, sent[0]["context"])
        assert "(60)</h3>" in page and "(55)</h3>" in page, loc
        assert ">+10 " in page or "மேலும் 10<" in page, loc
