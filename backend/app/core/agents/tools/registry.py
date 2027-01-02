"""Global tool registry and single-chokepoint invocation path."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.agents.tools.schema import tool_to_anthropic_schema, tool_to_openai_schema
from app.core.agents.tools.tool import Tool, ToolResult

if TYPE_CHECKING:
    from app.core.agents.context import AgentContext
    from app.core.plugins.base import BaseModule

logger = logging.getLogger(__name__)


class ToolRegistryError(Exception):
    """Raised for registration conflicts or invocation failures."""


def undeclared_arguments(model: type[BaseModel], arguments: Any) -> list[str]:
    """Keys of ``arguments`` that ``model`` does not declare, sorted.

    A field's alias counts as declared. A model that opts into
    ``extra="allow"`` accepts any key, so nothing is undeclared.
    """
    if not isinstance(arguments, dict) or model.model_config.get("extra") == "allow":
        return []
    declared: set[str] = set()
    for name, info in model.model_fields.items():
        declared.add(name)
        for alias in (info.alias, info.validation_alias):
            if isinstance(alias, str):
                declared.add(alias)
    return sorted(str(key) for key in arguments if key not in declared)


def describe_validation_error(exc: Exception) -> str:
    """Which argument failed and why, without the value that was passed.

    ``str(ValidationError)`` prints every rejected input. The text goes back
    into the conversation, so it names fields and reasons only.
    """
    if not isinstance(exc, ValidationError):
        return type(exc).__name__
    parts = []
    for error in exc.errors(include_url=False, include_input=False):
        message = error["msg"]
        # An email's reason quotes part of the address.
        reason = (error.get("ctx") or {}).get("reason")
        if reason:
            message = message.replace(f": {reason}", "")
        field = ".".join(str(part) for part in error["loc"])
        parts.append(f"{field}: {message}" if field else message)
    return "; ".join(parts)


class ToolRegistry:
    """Namespace-aware registry of all tools exposed by loaded modules.

    Tools are keyed by their *qualified name* — ``{module}.{tool}`` —
    which mirrors how :mod:`app.core.plugins.registry` namespaces
    permissions. The registry is the single entry point agents must
    use to invoke tools: :meth:`call` enforces permission checks,
    guardrails, input validation and audit logging on every call.
    """

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._owners: dict[str, str] = {}  # qualified_name -> module_name

    # --- Registration ---------------------------------------------------

    def register_from(self, module: BaseModule) -> None:
        """Collect and namespace every tool a module exposes."""
        for tool in module.get_tools():
            qualified = f"{module.name}.{tool.name}"
            if qualified in self._tools:
                raise ToolRegistryError(
                    f"Tool '{qualified}' is already registered (owner: {self._owners[qualified]})"
                )
            self._tools[qualified] = tool
            self._owners[qualified] = module.name
            logger.info("Registered tool: %s (category=%s)", qualified, tool.category.value)

    def unregister_module(self, module_name: str) -> None:
        """Drop every tool owned by ``module_name`` (for module uninstall)."""
        to_drop = [q for q, owner in self._owners.items() if owner == module_name]
        for qualified in to_drop:
            del self._tools[qualified]
            del self._owners[qualified]

    def clear(self) -> None:
        """Reset the registry. Test-only."""
        self._tools.clear()
        self._owners.clear()

    # --- Introspection --------------------------------------------------

    def get(self, qualified_name: str) -> Tool | None:
        return self._tools.get(qualified_name)

    def list(self) -> list[str]:
        """All qualified tool names currently registered."""
        return sorted(self._tools.keys())

    def schemas_for(self, qualified_names: list[str], dialect: str = "anthropic") -> list[dict]:
        """Return JSON Schemas for a subset of tools, for LLM prompts.

        ``dialect`` is ``"anthropic"`` or ``"openai"``.
        """
        serializer = tool_to_anthropic_schema if dialect == "anthropic" else tool_to_openai_schema
        out: list[dict] = []
        for qualified in qualified_names:
            tool = self._tools.get(qualified)
            if tool is None:
                raise ToolRegistryError(f"Unknown tool: {qualified}")
            out.append(serializer(tool, qualified))
        return out

    # --- Invocation (the chokepoint) ------------------------------------

    async def call(
        self,
        ctx: AgentContext,
        qualified_name: str,
        arguments: dict[str, Any],
        *,
        rollback_on_error: bool = False,
    ) -> ToolResult:
        """Invoke a tool with enforcement.

        Enforcement order:

        1. Tool exists
        2. ``ctx.allowed_tools`` subset check, when the context declares one
        3. Undeclared-argument check: a key the parameter model does not
           declare fails the call, naming the key and the accepted ones
        4. Guardrails check (rate limit, blocked, require-approval)
        5. RBAC permission check against ``ctx.permissions``
        6. Pydantic validation of ``arguments``
        7. Handler execution
        8. Audit-log write (regardless of success/failure)

        The subset check runs before guardrails on purpose: a call the
        agent was never allowed to make should not consume its rate
        limit or open an approval request.

        A caller that commits after a failed call passes
        ``rollback_on_error=True``, so work the handler flushed before it
        raised is not committed with the audit row. The rollback also
        discards the caller's own uncommitted work and expires its ORM
        rows: commit first, and refresh what is used afterwards.
        """
        from app.core.agents.guardrails import GuardrailDecision
        from app.core.agents.guardrails import check as guardrails_check
        from app.core.agents.service import ApprovalService, AuditService

        tool = self._tools.get(qualified_name)
        if tool is None:
            raise ToolRegistryError(f"Unknown tool: {qualified_name}")

        # Tool subsetting (#558). `is not None` rather than a truthiness
        # test: an empty list is a declaration that this agent may call
        # nothing, while None means no subsetting was requested at all.
        # Exact names only -- the module-author contract calls this "a
        # hard list", so no wildcard expansion.
        if ctx.allowed_tools is not None and qualified_name not in ctx.allowed_tools:
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                error=f"not in allowed_tools: {qualified_name}",
                status="BLOCKED",
                execution_time_ms=0,
            )
            return ToolResult(ok=False, error=f"not in allowed_tools: {qualified_name}")

        # Undeclared arguments fail before the guardrails, so a malformed
        # call neither uses up the rate limit nor opens an approval request
        # that could only fail once approved. ``_invoke`` checks again for
        # replays of stored arguments (``execute_approved``).
        rejected = await self._reject_undeclared(ctx, tool, qualified_name, arguments)
        if rejected is not None:
            return rejected

        decision = guardrails_check(ctx, tool, qualified_name, ctx.guardrail_config)
        if decision is GuardrailDecision.BLOCK:
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                error="blocked by guardrails",
                status="BLOCKED",
                execution_time_ms=0,
            )
            return ToolResult(ok=False, error="blocked by guardrails")

        if decision is GuardrailDecision.REQUIRE_APPROVAL:
            request = await ApprovalService.request_approval(
                ctx,
                qualified_name,
                arguments,
                reason="guardrail policy requires review",
            )
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                result={"approval_request_id": str(request.id)},
                status="PENDING_APPROVAL",
                execution_time_ms=0,
            )
            return ToolResult(
                ok=False,
                data={"approval_request_id": str(request.id)},
                error="pending approval",
            )

        return await self._invoke(
            ctx, tool, qualified_name, arguments, rollback_on_error=rollback_on_error
        )

    async def execute_approved(
        self,
        ctx: AgentContext,
        qualified_name: str,
        arguments: dict[str, Any],
    ) -> ToolResult:
        """Run a call a human has approved from the approval queue.

        ``ctx`` is the *reviewer's* context: ``ctx.permissions`` are the
        reviewer's grants, since they are the one authorizing the action
        and the original session's grants may be stale or gone. The
        guardrail step is skipped, otherwise the call would just queue
        again; the hard ``blocked_tools`` list is still honoured. The
        stored ``arguments`` are re-validated, as the row can be old.
        If the handler raises, uncommitted work is rolled back first, so
        the caller must commit its own state (the request row) beforehand.

        Never raises: every outcome is a :class:`ToolResult` with an
        audit row, so the caller can record ``executed`` or ``failed``.
        """
        from app.core.agents.guardrails import _matches_any, default_config
        from app.core.agents.service import AuditService

        tool = self._tools.get(qualified_name)
        if tool is None:
            error = f"Unknown tool: {qualified_name}"
        elif _matches_any(qualified_name, (ctx.guardrail_config or default_config).blocked_tools):
            error = "blocked by guardrails"
        else:
            return await self._invoke(ctx, tool, qualified_name, arguments, rollback_on_error=True)
        await AuditService.record(
            ctx, qualified_name, arguments, error=error, status="BLOCKED", execution_time_ms=0
        )
        return ToolResult(ok=False, error=error)

    async def _reject_undeclared(
        self,
        ctx: AgentContext,
        tool: Tool,
        qualified_name: str,
        arguments: dict[str, Any],
    ) -> ToolResult | None:
        """Fail a call that passes an argument the tool does not declare.

        Pydantic drops keys a model does not declare, so without this the
        call would answer as if the argument had not been passed ("page 2"
        returning page 1). The error names the keys and the accepted ones
        so the model can retry. ``None`` when every key is declared.
        """
        from app.core.agents.service import AuditService

        unknown = undeclared_arguments(tool.parameters, arguments)
        if not unknown:
            return None
        accepted = ", ".join(tool.parameters.model_fields) or "(none)"
        error = (
            f"validation error: unknown argument(s): {', '.join(unknown)}; "
            f"this tool accepts: {accepted}"
        )
        await AuditService.record(
            ctx,
            qualified_name,
            arguments,
            error=error,
            status="FAILED",
            execution_time_ms=0,
        )
        return ToolResult(ok=False, error=error)

    async def _invoke(
        self,
        ctx: AgentContext,
        tool: Tool,
        qualified_name: str,
        arguments: dict[str, Any],
        *,
        rollback_on_error: bool = False,
    ) -> ToolResult:
        """RBAC check, validation, handler and audit row (steps 5-8).

        Shared by :meth:`call` and :meth:`execute_approved`.
        ``rollback_on_error`` rolls the session back when the handler
        raises, so a failed run leaves no half-written change behind.
        (A savepoint would be tidier, but handlers commit their own
        work, which a savepoint does not allow.)
        """
        from app.core.agents.service import AuditService
        from app.core.agents.tooling import jsonify
        from app.core.auth.permissions import permission_matches

        for required in tool.permissions:
            if not any(permission_matches(required, granted) for granted in ctx.permissions):
                await AuditService.record(
                    ctx,
                    qualified_name,
                    arguments,
                    error=f"permission denied: {required}",
                    status="BLOCKED",
                    execution_time_ms=0,
                )
                return ToolResult(ok=False, error=f"permission denied: {required}")

        rejected = await self._reject_undeclared(ctx, tool, qualified_name, arguments)
        if rejected is not None:
            return rejected

        try:
            validated = tool.parameters.model_validate(arguments)
        except Exception as exc:
            error = f"validation error: {describe_validation_error(exc)}"
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                error=error,
                status="FAILED",
                execution_time_ms=0,
            )
            return ToolResult(ok=False, error=error)

        t0 = time.monotonic()
        try:
            raw = await tool.handler(ctx, validated)
            data = jsonify(raw)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                result=data,
                status="SUCCESS",
                execution_time_ms=elapsed_ms,
            )
            return ToolResult(ok=True, data=data, execution_time_ms=elapsed_ms)
        except Exception as exc:
            if rollback_on_error:
                # Take back what the handler left uncommitted before the
                # audit row is written.
                await ctx.db.rollback()
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            await AuditService.record(
                ctx,
                qualified_name,
                arguments,
                error=str(exc),
                status="FAILED",
                execution_time_ms=elapsed_ms,
            )
            logger.exception("Tool %s raised", qualified_name)
            # The audit row and the log keep the full text; the caller gets
            # the field and the reason, or the kind of database error.
            if isinstance(exc, ValidationError):
                error = f"validation error: {describe_validation_error(exc)}"
            elif isinstance(exc, SQLAlchemyError):
                error = f"database error: {type(exc).__name__}"
            else:
                error = str(exc)
            return ToolResult(ok=False, error=error, execution_time_ms=elapsed_ms)


# Global singleton
tool_registry = ToolRegistry()
