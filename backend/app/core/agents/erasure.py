"""GDPR erasure contributor for core AI agent tables (#685).

Owns the ``agents`` coverage scope: redacts erased patient contact and
identity copies from ``agent_audit_logs``, ``agent_approval_queue``, and
``agent_sessions`` inside the erasure transaction and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`.

Lives in core alongside the agent models (ADR 0038 extended with core
contributors) so ``gdpr`` pulls it through ``erasure_registry`` without
direct imports.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Text, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents.models import AgentApprovalQueue, AgentAuditLog, AgentSession
from app.core.agents.redaction import _EMAIL_KEYS, _NATIONAL_ID_KEYS, _PHONE_KEYS
from app.core.erasure.types import ErasureContributor, ErasureCoverage

#: Left in place of redacted JSONB values so the audit row still shows that
#: a field was present and deliberately cleared under Art. 17.
ERASED_PLACEHOLDER = "[erased]"

#: Erasure categories mapped to the JSONB keys that hold copies of those fields.
_CATEGORY_KEYS: dict[str, frozenset[str]] = {
    "email": frozenset(_EMAIL_KEYS),
    "phone": frozenset(_PHONE_KEYS | {"secondary_phones"}),
    "identity": frozenset(_NATIONAL_ID_KEYS),
}

_CATEGORIES = frozenset(_CATEGORY_KEYS)


def _dict_matches_patient(data: Any, pid_str: str) -> bool:
    """Return True when ``data`` is a dict identifying ``pid_str``."""
    return isinstance(data, dict) and (
        data.get("patient_id") == pid_str or data.get("id") == pid_str
    )


def _redact_jsonb(
    obj: Any,
    keys: frozenset[str],
    pid_str: str,
    *,
    in_patient_scope: bool,
    in_list: bool = False,
) -> tuple[Any, bool]:
    """Recursively redact ``keys`` in dicts belonging to ``pid_str``.

    Returns ``(new_obj, changed)``. A list element that carries its own
    ``id`` or ``patient_id`` for a *different* record (for example, another
    patient in ``patients.search_patients`` results) is left untouched.
    """
    if isinstance(obj, dict):
        matches_here = _dict_matches_patient(obj, pid_str)
        if in_list and not matches_here and ("id" in obj or "patient_id" in obj):
            scope_here = False
        else:
            scope_here = in_patient_scope or matches_here

        changed = False
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if scope_here and k.lower() in keys and v is not None and v != ERASED_PLACEHOLDER:
                out[k] = ERASED_PLACEHOLDER
                changed = True
            else:
                new_v, child_changed = _redact_jsonb(
                    v, keys, pid_str, in_patient_scope=scope_here, in_list=False
                )
                out[k] = new_v
                changed = changed or child_changed
        return (out if changed else obj, changed)

    if isinstance(obj, list):
        changed = False
        new_items: list[Any] = []
        for item in obj:
            new_item, item_changed = _redact_jsonb(
                item, keys, pid_str, in_patient_scope=in_patient_scope, in_list=True
            )
            new_items.append(new_item)
            changed = changed or item_changed
        return (new_items if changed else obj, changed)

    return (obj, False)


class AgentsErasureContributor(ErasureContributor):
    """Redact erased patient data from core agent audit, approval and session tables."""

    @property
    def scope(self) -> str:
        return "agents"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Redact copies of erased categories from core agent JSONB and text fields.

        Runs inside the erasure's transaction: all queries filter by
        ``clinic_id`` and no commit is performed here. Audit, approval and
        session rows themselves stay as the clinic's accountability trail;
        only the erased contact/identity values (and free-text error /
        review notes on calls scoped to this patient) are scrubbed.
        """
        erased_set = set(erased)
        keys = frozenset(k for cat in erased_set for k in _CATEGORY_KEYS.get(cat, ()))
        if keys:
            pid_str = str(patient_id)

            # 1. agent_audit_logs: tool_arguments, result, error
            logs = (
                (
                    await db.execute(
                        select(AgentAuditLog).where(
                            AgentAuditLog.clinic_id == clinic_id,
                            or_(
                                cast(AgentAuditLog.tool_arguments, Text).contains(pid_str),
                                cast(AgentAuditLog.result, Text).contains(pid_str),
                            ),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for log in logs:
                top_scoped = _dict_matches_patient(
                    log.tool_arguments, pid_str
                ) or _dict_matches_patient(log.result, pid_str)
                new_args, args_changed = _redact_jsonb(
                    log.tool_arguments, keys, pid_str, in_patient_scope=top_scoped
                )
                if args_changed:
                    log.tool_arguments = new_args
                if log.result is not None:
                    new_result, result_changed = _redact_jsonb(
                        log.result, keys, pid_str, in_patient_scope=top_scoped
                    )
                    if result_changed:
                        log.result = new_result
                if top_scoped and log.error is not None:
                    log.error = None

            # 2. agent_approval_queue: arguments, review_notes
            approvals = (
                (
                    await db.execute(
                        select(AgentApprovalQueue).where(
                            AgentApprovalQueue.clinic_id == clinic_id,
                            cast(AgentApprovalQueue.arguments, Text).contains(pid_str),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for entry in approvals:
                top_scoped = _dict_matches_patient(entry.arguments, pid_str)
                new_args, args_changed = _redact_jsonb(
                    entry.arguments, keys, pid_str, in_patient_scope=top_scoped
                )
                if args_changed:
                    entry.arguments = new_args
                if top_scoped and entry.review_notes is not None:
                    entry.review_notes = None

            # 3. agent_sessions: session_metadata
            sessions = (
                (
                    await db.execute(
                        select(AgentSession).where(
                            AgentSession.clinic_id == clinic_id,
                            cast(AgentSession.session_metadata, Text).contains(pid_str),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for session in sessions:
                top_scoped = _dict_matches_patient(session.session_metadata, pid_str)
                new_meta, meta_changed = _redact_jsonb(
                    session.session_metadata, keys, pid_str, in_patient_scope=top_scoped
                )
                if meta_changed:
                    session.session_metadata = new_meta

        status: Literal["erased", "retained", "not_applicable"]
        if _CATEGORIES & erased_set:
            status = "erased"
        elif _CATEGORIES & set(retained):
            status = "retained"
        else:
            status = "not_applicable"
        return ErasureCoverage(
            scope=self.scope,
            status=status,
            detail=(
                "Erased contact and identity fields redacted from agent audit logs, "
                "approval queue entries and session metadata."
            ),
        )
