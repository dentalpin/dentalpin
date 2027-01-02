"""Tests for the tool registry and its invocation chokepoint."""

from __future__ import annotations

import pytest
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents import AgentContext, AgentMode, Tool, ToolCategory, tool_registry
from app.core.agents.guardrails import reset_counters
from app.core.agents.models import Agent, AgentSession
from app.core.plugins.base import BaseModule


class _PingArgs(BaseModel):
    message: str


async def _ping_handler(ctx: AgentContext, params: _PingArgs) -> dict:
    return {"echo": params.message, "clinic": str(ctx.clinic_id)}


class _FixtureModule(BaseModule):
    """Throwaway module used only in tests."""

    manifest = {
        "name": "fixture_agents",
        "version": "0.0.1",
        "summary": "Throwaway fixture.",
        "category": "official",
        "installable": True,
        "auto_install": True,
        "removable": True,
    }

    def get_models(self) -> list:
        return []

    def get_router(self) -> APIRouter:
        return APIRouter()

    def get_tools(self) -> list[Tool]:
        return [
            Tool(
                name="ping",
                description="Echo a message back.",
                parameters=_PingArgs,
                handler=_ping_handler,
                permissions=["fixture_agents.ping"],
                category=ToolCategory.READ,
            ),
            Tool(
                name="delete_everything",
                description="Pretend to delete everything. Used for guardrail tests.",
                parameters=_PingArgs,
                handler=_ping_handler,
                permissions=["fixture_agents.delete"],
                category=ToolCategory.DESTRUCTIVE,
            ),
        ]


async def _make_agent_and_session(db: AsyncSession, clinic_id) -> tuple:
    agent = Agent(
        clinic_id=clinic_id,
        name="test",
        type="fixture",
        mode="autonomous",
        config={},
    )
    db.add(agent)
    await db.flush()
    session = AgentSession(agent_id=agent.id, clinic_id=clinic_id)
    db.add(session)
    await db.flush()
    return agent, session


@pytest.fixture(autouse=True)
def _register_fixture_module():
    module = _FixtureModule()
    tool_registry.register_from(module)
    reset_counters()
    yield
    tool_registry.unregister_module("fixture_agents")
    reset_counters()


def test_tools_are_namespaced_by_module():
    names = tool_registry.list()
    assert "fixture_agents.ping" in names
    assert "fixture_agents.delete_everything" in names


def test_duplicate_registration_raises():
    from app.core.agents.tools.registry import ToolRegistryError

    with pytest.raises(ToolRegistryError):
        tool_registry.register_from(_FixtureModule())


def test_schemas_for_anthropic_dialect():
    schemas = tool_registry.schemas_for(["fixture_agents.ping"], dialect="anthropic")
    assert schemas[0]["name"] == "fixture_agents.ping"
    assert "input_schema" in schemas[0]
    assert schemas[0]["input_schema"]["properties"]["message"]["type"] == "string"


def test_schemas_for_openai_dialect():
    schemas = tool_registry.schemas_for(["fixture_agents.ping"], dialect="openai")
    assert schemas[0]["type"] == "function"
    assert schemas[0]["function"]["name"] == "fixture_agents.ping"


@pytest.mark.asyncio
async def test_call_success_writes_audit_row(db_session, test_clinic):
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["fixture_agents.ping"],
        tools=tool_registry,
        db=db_session,
    )

    result = await tool_registry.call(ctx, "fixture_agents.ping", {"message": "hi"})

    assert result.ok is True
    assert result.data == {"echo": "hi", "clinic": str(test_clinic.id)}

    from sqlalchemy import select

    from app.core.agents.models import AgentAuditLog

    rows = (
        (
            await db_session.execute(
                select(AgentAuditLog).where(AgentAuditLog.session_id == session.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].status == "SUCCESS"
    assert rows[0].tool_name == "fixture_agents.ping"


@pytest.mark.asyncio
async def test_call_unknown_tool_raises(db_session, test_clinic):
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["*"],
        tools=tool_registry,
        db=db_session,
    )
    from app.core.agents.tools.registry import ToolRegistryError

    with pytest.raises(ToolRegistryError):
        await tool_registry.call(ctx, "fixture_agents.does_not_exist", {})


@pytest.mark.asyncio
async def test_call_missing_permission_blocks(db_session, test_clinic):
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=[],  # no permissions
        tools=tool_registry,
        db=db_session,
    )
    result = await tool_registry.call(ctx, "fixture_agents.ping", {"message": "x"})
    assert result.ok is False
    assert "permission denied" in (result.error or "")


@pytest.mark.asyncio
async def test_call_validation_error_records_failure(db_session, test_clinic):
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["fixture_agents.ping"],
        tools=tool_registry,
        db=db_session,
    )
    # missing required 'message' arg
    result = await tool_registry.call(ctx, "fixture_agents.ping", {})
    assert result.ok is False
    assert "validation error" in (result.error or "")


@pytest.mark.asyncio
async def test_call_rejects_undeclared_argument(db_session, test_clinic):
    """An argument the tool does not declare fails instead of being dropped.

    Dropped silently, ``page: 2`` on a tool without ``page`` answered with
    page 1 as if it were page 2.
    """
    from sqlalchemy import select

    from app.core.agents.models import AgentAuditLog

    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["fixture_agents.ping"],
        tools=tool_registry,
        db=db_session,
    )
    result = await tool_registry.call(
        ctx, "fixture_agents.ping", {"message": "hi", "page": 2, "limit": 5}
    )
    assert result.ok is False
    assert result.data is None  # the handler did not run
    assert result.error == (
        "validation error: unknown argument(s): limit, page; this tool accepts: message"
    )
    rows = (
        (
            await db_session.execute(
                select(AgentAuditLog).where(AgentAuditLog.session_id == session.id)
            )
        )
        .scalars()
        .all()
    )
    assert [r.status for r in rows] == ["FAILED"]


def test_undeclared_arguments_accepts_aliases_and_extra_allow():
    from pydantic import ConfigDict, Field

    from app.core.agents.tools.registry import undeclared_arguments

    class _Aliased(BaseModel):
        day: str = Field(alias="date")

    class _Open(BaseModel):
        model_config = ConfigDict(extra="allow")

    assert undeclared_arguments(_Aliased, {"date": "x"}) == []
    assert undeclared_arguments(_Aliased, {"date": "x", "page": 2}) == ["page"]
    assert undeclared_arguments(_Open, {"anything": 1}) == []


@pytest.mark.parametrize("dialect", ["anthropic", "openai"])
def test_schema_forbids_additional_properties(dialect):
    schema = tool_registry.schemas_for(["fixture_agents.ping"], dialect=dialect)[0]
    params = schema["input_schema"] if dialect == "anthropic" else schema["function"]["parameters"]
    assert params["additionalProperties"] is False


def test_every_module_tool_schema_forbids_additional_properties():
    from app.core.plugins.registry import module_registry

    for module in module_registry.list_discovered():
        for tool in module.get_tools():
            qualified = f"{module.name}.{tool.name}"
            schema = tool_registry.schemas_for([qualified])[0]["input_schema"]
            assert schema.get("additionalProperties") is False, qualified


def test_unregister_module_drops_tools():
    assert "fixture_agents.ping" in tool_registry.list()
    tool_registry.unregister_module("fixture_agents")
    assert "fixture_agents.ping" not in tool_registry.list()
    # Re-register so the teardown is idempotent.
    tool_registry.register_from(_FixtureModule())


@pytest.mark.asyncio
async def test_every_existing_module_returns_a_list_of_tools():
    """Every module's get_tools() must return a list (default is empty)."""
    from app.core.plugins.registry import module_registry

    modules = module_registry.list_discovered()
    assert modules, "no modules loaded — conftest register_discovered failed"
    for module in modules:
        tools = module.get_tools()
        assert isinstance(tools, list), f"{module.name}.get_tools() must return list"
        for tool in tools:
            assert hasattr(tool, "name")
            assert hasattr(tool, "handler")


def test_validation_error_names_fields_not_values():
    from typing import Literal

    from pydantic import BaseModel, EmailStr, ValidationError

    from app.core.agents.tools.registry import describe_validation_error

    class Args(BaseModel):
        email: EmailStr
        age: int
        kind: Literal["a", "b"]

    with pytest.raises(ValidationError) as caught:
        Args.model_validate({"email": "ana@gil..example", "age": "Ana Gil", "kind": "Ana Gil"})

    message = describe_validation_error(caught.value)
    assert "Ana" not in message and "gil" not in message
    assert "email: value is not a valid email address" in message
    assert "age: Input should be a valid integer" in message
    assert "kind: Input should be 'a' or 'b'" in message


@pytest.mark.asyncio
async def test_call_validation_error_omits_the_input(db_session, test_clinic):
    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["fixture_agents.ping"],
        tools=tool_registry,
        db=db_session,
    )
    result = await tool_registry.call(ctx, "fixture_agents.ping", {"message": ["Ana Gil"]})
    assert result.ok is False
    assert "message" in result.error
    assert "Ana Gil" not in result.error


def _stricter_schema_in_the_handler():
    from pydantic import BaseModel, EmailStr

    class Stricter(BaseModel):
        email: EmailStr

    Stricter.model_validate({"email": "ana.gil@clinic"})


def _database_error():
    from sqlalchemy.exc import IntegrityError

    raise IntegrityError("INSERT INTO patients", {"first_name": "Ana Gil"}, Exception("dup"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fail,expected",
    [
        (
            _stricter_schema_in_the_handler,
            "validation error: email: value is not a valid email address",
        ),
        (_database_error, "database error: IntegrityError"),
    ],
)
async def test_handler_error_names_the_reason_only(
    db_session, test_clinic, monkeypatch, fail, expected
):
    from dataclasses import replace

    async def _fails(ctx, params):
        fail()

    agent, session = await _make_agent_and_session(db_session, test_clinic.id)
    tool = tool_registry.get("fixture_agents.ping")
    monkeypatch.setitem(tool_registry._tools, "fixture_agents.ping", replace(tool, handler=_fails))
    ctx = AgentContext(
        agent_id=agent.id,
        session_id=session.id,
        clinic_id=test_clinic.id,
        mode=AgentMode.AUTONOMOUS,
        permissions=["fixture_agents.ping"],
        tools=tool_registry,
        db=db_session,
    )
    result = await tool_registry.call(ctx, "fixture_agents.ping", {"message": "x"})
    assert result.error == expected
