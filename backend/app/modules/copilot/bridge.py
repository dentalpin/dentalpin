"""Orchestrator bridge — wires a conversation to the core engine.

Builds the :class:`AgentContext` (permissions = the caller's own, a
guardrail config that defers writes to inline confirmation, audit linked
to the core agent session), reconstructs the message history, drives
``run_turn``, persists the new messages, and yields ``TurnEvent``s that
the router frames as SSE. Provider is injectable for tests.
"""

from __future__ import annotations

import secrets
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.agents.context import AgentContext, AgentMode
from app.core.agents.guardrails import GuardrailConfig
from app.core.agents.orchestrator import ConfirmationRequired, ToolCallFinished, TurnUsage, run_turn
from app.core.agents.redaction import Redactor
from app.core.agents.tools.registry import tool_registry
from app.core.auth.permissions import permission_matches
from app.core.llm.base import ProviderMessage, Role, TextBlock, ToolResultBlock, ToolUseBlock
from app.core.llm.factory import get_provider, get_provider_spec
from app.core.utils.dates import clinic_zone_for

from .models import CopilotConversation, CopilotSettings
from .serde import message_from_row
from .service import ClinicBudgetGuard, ConversationService

_BASE_PROMPT = (
    "Eres el copiloto de DentalPin, asistente de una clínica dental. "
    "Respondes en español, con concisión y precisión. Usa las herramientas "
    "disponibles para consultar y actuar sobre los datos de la clínica; no "
    "inventes información que no provenga de una herramienta. Para acciones "
    "que modifican datos (crear, reservar, cancelar) llama a la herramienta "
    "correspondiente: el sistema pedirá confirmación al usuario antes de "
    "ejecutarla. Nunca asumas permisos que no tengas. "
    "Lo facturado y lo cobrado son ejes contables separados: NUNCA "
    "calcules, restes ni muestres la diferencia entre ellos (deuda, "
    "pendiente, morosidad). Informa cada eje por separado si te lo piden."
)

# Multi-step recipes the model chains with its own tool calls. The tool
# list is already filtered per-user (RBAC) and per-redaction; if a step's
# tool is missing, the model skips it and says so.
_PLAYBOOKS = (
    "\n\nGuiones habituales (encadena las herramientas tú mismo; si te "
    "falta una herramienta para un paso, dilo y continúa con el resto):\n"
    "- Briefing del día: get_day_overview(hoy) → list_due_recalls(overdue=true) → "
    "list_budgets(status=['sent']). Resume en tres bloques: citas, llamadas "
    "pendientes, presupuestos sin respuesta.\n"
    "- Preparar visita de un paciente: get_patient → su cita (get_appointment "
    "o get_day_overview) → list_due_recalls(patient_id) → "
    "list_budgets(patient_id, status=['sent','accepted']) → "
    "patient_payment_history. Devuelve un resumen de una pantalla. No hay "
    "herramientas clínicas (odontograma, historia médica): dilo si te lo piden.\n"
    "- Cubrir un hueco por cancelación: tras cancel_appointment (o si el "
    "usuario menciona un hueco) → list_due_recalls(overdue=true), prioriza "
    "priority=high → propón 2-3 candidatos con su teléfono → si el usuario "
    "elige uno y confirma: book_appointment → log_contact_attempt("
    "outcome='scheduled', linked_appointment_id=la cita creada)."
)

SYSTEM_PROMPT = _BASE_PROMPT + _PLAYBOOKS

_WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


async def _system_prompt(db: AsyncSession, clinic_id: UUID, *, now: datetime | None = None) -> str:
    """``SYSTEM_PROMPT`` plus the clinic's current date and zone (#1104).

    Built per turn: in the constant the date would freeze at import time.
    "Today" is the clinic's day, not the server's (UTC), so "hoy" and
    "mañana" resolve on the clinic's calendar, and naive times the model
    sends are clinic-local, the same contract as the agenda tools.

    The clock line changes every minute, so it goes last. If providers get
    a ``cache_control`` breakpoint later, put it on ``SYSTEM_PROMPT`` and
    keep this line after it, or the cached prefix misses every minute.
    """
    zone = await clinic_zone_for(db, clinic_id)
    local = (now or datetime.now(UTC)).astimezone(zone)
    offset = local.strftime("%z")
    return SYSTEM_PROMPT + (
        f"\n\nAhora en la clínica: {_WEEKDAYS[local.weekday()]} {local:%Y-%m-%d}, "
        f"{local:%H:%M} (zona horaria {zone.key}, UTC{offset[:3]}:{offset[3:]}). "
        "Interpreta «hoy», «mañana» y las horas sin zona en esta hora local."
    )


# Copilot gates writes via inline confirmation (a turn-level pause), so
# the approval-queue triggers are disabled. Rate limits + denylist stay.
COPILOT_GUARDRAILS = GuardrailConfig(
    require_approval_for=[],
    auto_require_approval_for_destructive=False,
    blocked_tools=[],
)

# The morning digest and the Pending drawer make a fixed set of read-only
# calls chosen by server code, not by a model loop, and they reuse one
# long-lived session (per recipient / per clinic). The chat's
# per-minute and per-session caps would count every morning or drawer
# open against that session for the life of the process and then block
# all calls, silently emptying the digest / drawer (#1277). Lift both
# caps here; the chat keeps ``COPILOT_GUARDRAILS``.
FIXED_READ_GUARDRAILS = replace(
    COPILOT_GUARDRAILS,
    max_actions_per_minute=sys.maxsize,
    max_actions_per_session=sys.maxsize,
)


def _tool_names_for(permissions: list[str], *, include_free_text: bool = True) -> list[str]:
    """Registry tools the caller is allowed to use (AND of permissions).

    With ``include_free_text=False`` (redaction on), tools flagged
    ``exposes_free_text`` are excluded — their prose results can't be
    tokenized, so they never reach the cloud provider.
    """
    out: list[str] = []
    for name in tool_registry.list():
        tool = tool_registry.get(name)
        if tool is None:
            continue
        if not include_free_text and tool.exposes_free_text:
            continue
        if all(
            any(permission_matches(req, granted) for granted in permissions)
            for req in tool.permissions
        ):
            out.append(name)
    return out


def _build_context(
    *,
    db: AsyncSession,
    clinic_id: UUID,
    permissions: list[str],
    user_id: UUID,
    agent_id: UUID,
    session_id: UUID,
) -> AgentContext:
    return AgentContext(
        agent_id=agent_id,
        session_id=session_id,
        clinic_id=clinic_id,
        mode=AgentMode.AUTONOMOUS,  # writes gated by inline confirm, not the queue
        permissions=permissions,
        tools=tool_registry,
        db=db,
        supervisor_id=user_id,
        guardrail_config=COPILOT_GUARDRAILS,
    )


def _dialect_for(provider_name: str) -> str:
    """Tool-schema dialect for the conversation's provider."""
    return get_provider_spec(provider_name).tool_dialect


async def _ensure_redaction_salt(db: AsyncSession, conv: CopilotConversation) -> str:
    """Per-conversation token salt (#586), persisted beside the context.

    Generated once on first redactor build and never rotated: tokens the
    model saw in earlier turns must keep resolving. Stored as a column,
    never inside the context blob (which is seeded and logged) and never
    emitted anywhere.
    """
    if not conv.redaction_salt:
        conv.redaction_salt = secrets.token_hex(16)
        await db.flush()
    return conv.redaction_salt


def _redactor_for(
    conv: CopilotConversation, settings_row: CopilotSettings, salt: str | None
) -> Redactor:
    r = Redactor(enabled=settings_row.redaction_enabled, salt=salt)
    r.seed(conv.context)
    return r


async def _history(db: AsyncSession, conv: CopilotConversation) -> list[ProviderMessage]:
    rows = await ConversationService.list_messages(db, conv.id)
    return [message_from_row(m.role, m.content) for m in rows]


async def _persist_tail(
    db: AsyncSession, conv: CopilotConversation, history: list[ProviderMessage], start: int
) -> None:
    for msg in history[start:]:
        await ConversationService.append_message(db, conv, role=msg.role.value, blocks=msg.content)


async def drive_turn(
    *,
    db: AsyncSession,
    conv: CopilotConversation,
    settings_row: CopilotSettings,
    permissions: list[str],
    user_id: UUID,
    agent_id: UUID,
    session_id: UUID,
    user_text: str,
    provider=None,
) -> AsyncIterator:
    """Append the user message, run one turn, persist + yield events."""
    history = await _history(db, conv)
    user_msg = ProviderMessage(Role.USER, [TextBlock(user_text)])
    await ConversationService.append_message(db, conv, role="user", blocks=user_msg.content)
    history.append(user_msg)

    provider = provider or get_provider(conv.provider)
    salt = await _ensure_redaction_salt(db, conv)
    redactor = _redactor_for(conv, settings_row, salt)
    budget = ClinicBudgetGuard(settings_row, conv)
    ctx = _build_context(
        db=db,
        clinic_id=conv.clinic_id,
        permissions=permissions,
        user_id=user_id,
        agent_id=agent_id,
        session_id=session_id,
    )

    start = len(history)
    async for ev in run_turn(
        ctx=ctx,
        provider=provider,
        system=await _system_prompt(db, conv.clinic_id),
        history=history,
        tool_names=_tool_names_for(permissions, include_free_text=not redactor.enabled),
        redactor=redactor,
        model=conv.model,
        max_tokens=settings.COPILOT_MAX_TOKENS,
        budget=budget,
        dialect=_dialect_for(conv.provider),
    ):
        yield ev
    await _persist_tail(db, conv, history, start)


async def resume_turn(
    *,
    db: AsyncSession,
    conv: CopilotConversation,
    settings_row: CopilotSettings,
    permissions: list[str],
    user_id: UUID,
    agent_id: UUID,
    session_id: UUID,
    call_id: str,
    approve: bool,
    provider=None,
) -> AsyncIterator:
    """Execute (or skip) the pending tool, then resume the turn."""
    history = await _history(db, conv)
    pending = _find_pending(history, call_id)
    if pending is None:
        return
    already = _find_result(history, call_id)

    provider = provider or get_provider(conv.provider)
    salt = await _ensure_redaction_salt(db, conv)
    redactor = _redactor_for(conv, settings_row, salt)
    budget = ClinicBudgetGuard(settings_row, conv)
    ctx = _build_context(
        db=db,
        clinic_id=conv.clinic_id,
        permissions=permissions,
        user_id=user_id,
        agent_id=agent_id,
        session_id=session_id,
    )

    if approve:
        if already is not None:
            # Idempotent re-confirm (#532): a retry or double click
            # replays the stored result instead of re-executing the
            # write. Nothing is appended — the original result is
            # already in history and persisted.
            yield ToolCallFinished(call_id, pending.name, not already.is_error, already.content)
        else:
            # A handler can raise after it flushed part of its write (one line
            # of a receipt, say). Roll that back, or the commit below keeps
            # it. Commit first: the rollback must only undo the handler.
            await db.commit()
            res = await ctx.tools.call(ctx, pending.name, pending.input, rollback_on_error=True)
            if not res.ok:
                # The rollback expired the rows the rest of the turn reads.
                await db.refresh(conv)
                await db.refresh(settings_row)
            payload = res.data if res.ok else {"error": res.error}
            is_error = not res.ok
            tool_msg = ProviderMessage(Role.TOOL, [ToolResultBlock(call_id, payload, is_error)])
            history.append(tool_msg)
            await ConversationService.append_message(db, conv, role="tool", blocks=tool_msg.content)
            # Commit the write, its audit row and its tool message before
            # the follow-up model call (#1093): if that call fails, the
            # router rolls back only the model's reply, the user is not
            # told "done" about a write that never landed, and a retry
            # finds the stored result (#532) instead of executing again.
            await db.commit()
            yield ToolCallFinished(call_id, pending.name, res.ok, payload)
    else:
        payload = {"status": "cancelled_by_user"}
        tool_msg = ProviderMessage(Role.TOOL, [ToolResultBlock(call_id, payload, False)])
        history.append(tool_msg)
        await ConversationService.append_message(db, conv, role="tool", blocks=tool_msg.content)
        # Same boundary for a rejection: the decision is kept even if
        # the follow-up model call fails.
        await db.commit()

    start = len(history)
    async for ev in run_turn(
        ctx=ctx,
        provider=provider,
        system=await _system_prompt(db, conv.clinic_id),
        history=history,
        tool_names=_tool_names_for(permissions, include_free_text=not redactor.enabled),
        redactor=redactor,
        model=conv.model,
        max_tokens=settings.COPILOT_MAX_TOKENS,
        budget=budget,
        dialect=_dialect_for(conv.provider),
    ):
        yield ev
    await _persist_tail(db, conv, history, start)


def _find_pending(history: list[ProviderMessage], call_id: str) -> ToolUseBlock | None:
    for msg in reversed(history):
        if msg.role is Role.ASSISTANT:
            for block in msg.content:
                if isinstance(block, ToolUseBlock) and block.id == call_id:
                    return block
    return None


def _find_result(history: list[ProviderMessage], call_id: str) -> ToolResultBlock | None:
    # Oldest first: reject appends "cancelled" markers under the same id,
    # and a later approve must replay the execution result, not a marker.
    for msg in history:
        if msg.role is Role.TOOL:
            for block in msg.content:
                if isinstance(block, ToolResultBlock) and block.tool_call_id == call_id:
                    return block
    return None


__all__ = ["drive_turn", "resume_turn", "ConfirmationRequired", "TurnUsage"]
