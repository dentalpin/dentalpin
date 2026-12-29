# Copilot module

Conversational AI agent over DentalPin (issue #81). A thin **surface**
over the core agentic engine (`app/core/agents` + `app/core/llm`): it
persists conversations, streams chat over SSE, and gates writes with
inline confirmation. RBAC parity is the whole point — the agent can
never see or do anything the calling user couldn't through the UI.

## Public API

Routes mounted at `/api/v1/copilot/`.

- `POST   /sessions`                          — create chat session; `copilot.chat`
- `GET    /sessions`                          — list (own, or all with `read_all`); `copilot.history.read`
- `GET    /sessions/{id}/messages`            — replay transcript; `copilot.history.read`
- `POST   /sessions/{id}/messages`            — send a turn, **SSE** stream; `copilot.chat`
- `POST   /sessions/{id}/confirmations/{cid}` — confirm/reject a pending write, **SSE**; `copilot.chat`
- `POST   /sessions/{id}/end`                 — close; `copilot.chat`
- `GET    /settings` · `PATCH /settings`      — provider/model/budget/digest; `copilot.configure`
- `GET    /metrics`                            — usage observability (read-only); `copilot.supervise`
- `GET    /pending`                            — "Pendientes" feed (read-only, deep-links); `copilot.chat`
- `GET    /nudges`                             — active proactive nudges (viewer-gated); `copilot.chat`
- `POST   /nudges/{id}/dismiss`               — dismiss a nudge; `copilot.chat`

SSE events: `token`, `tool_call`, `tool_result`, `confirmation_required`,
`usage`, `done`, `budget_exceeded`, `error`.

## Dependencies

`manifest.depends = []`. Copilot consumes tools through the global
registry only; it never imports another module's service. Modules
participate by registering their own `tools.py`.

## Permissions

`copilot.chat`, `copilot.history.read`, `copilot.history.read_all`,
`copilot.supervise`, `copilot.configure` (declared relative; registry
namespaces them).

## Tools exposed

None — copilot is a consumer, not a provider, of tools.

## Events emitted

| Event | When | Payload keys |
|---|---|---|
| `copilot.session.started` | new conversation | `clinic_id`, `conversation_id`, `user_id` |
| `copilot.session.ended` | conversation closed | `clinic_id`, `conversation_id` |
| `copilot.digest.sent` | morning digest emailed | `clinic_id`, `recipient_user_id`, `date`, `email_status` |

(`copilot.tool.invoked` / `copilot.budget.threshold_reached` remain
reserved — the `GET /metrics` dashboard reads `agent_audit_logs` directly
rather than emitting per-call events.)

## Events consumed

| Event | Handler | Effect |
|---|---|---|
| `appointment.cancelled` | `events.on_appointment_cancelled` | create a `copilot_nudges` row ("fill the freed slot from recalls?"), deduped per appointment, only for a slot later today; expires when it begins (#1311) |

Subscription only — copilot never imports the publisher (ADR 0003), so
`depends = []` holds.

## Lifecycle

- `installable=True`, `auto_install=False` (optional module, opt-in per
  project rule), `removable=True`. Own Alembic branch `("copilot",)`.

## Gotchas / non-obvious invariants

- **Inline confirmation, not the approval queue.** A WRITE/DESTRUCTIVE
  tool suspends the turn (an assistant `tool_use` block with no matching
  `tool_result` in `copilot_messages`); the user resolves it via the
  confirmations endpoint. The core `AgentApprovalQueue` is reserved for
  the later service/supervisor mode. `COPILOT_GUARDRAILS` disables the
  queue triggers but keeps rate limits + denylist. The digest and the
  Pending drawer use `FIXED_READ_GUARDRAILS` instead: same denylist, no
  per-minute / per-session cap. They make fixed server-chosen reads on a
  reused session, and the in-process counters are never pruned, so the
  chat caps would block them for good after ~34 mornings / 50 drawer
  opens (#1277).
- **History is real space.** `copilot_messages` store real values; the
  redactor tokenizes only on the way to the provider. Tokens are
  deterministic *per conversation* (salted, `redaction_salt` column),
  so a resumed turn re-derives the same token while other
  conversations see unrelated ones (#586).
- **`AgentContext.permissions` is the caller's effective grant set** (flag-aware:
  DB resolution when `RBAC_FROM_DB` is on, the static merged map otherwise)
  — identical to what routers enforce. Every tool call re-checks at the chokepoint.
- **PHI redaction is mandatory** by default (`copilot_settings.redaction_enabled`).
  Tools flagged `exposes_free_text` are excluded from the cloud path.
  What the redactor does and does not guarantee (pseudonymization, the
  free-text gap, cross-session correlation):
  `docs/technical/copilot-agentic-architecture.md` §15.
- **A confirmed write commits before the follow-up call (#1093).**
  `bridge.resume_turn` commits the tool's write, its audit row and the
  `tool_result` message (or the rejection marker) before streaming
  `tool_result` and before calling the provider again. The router's
  rollback on a later error then loses only the model's reply; a
  re-confirm finds the stored result and replays it (#532).
- **SSE owns its DB session.** Streaming endpoints open their own
  `async_session_maker` session for the stream, not `Depends(get_db)`.
- **Morning digest (proactivity v1).** `tasks.py::send_morning_digests`
  runs hourly — registered via `get_scheduled_jobs()` (the module owns
  the `ScheduledJob` spec; the scheduler imports nothing) — and emails a deterministic
  (no-LLM) briefing to opted-in clinics
  (`copilot_settings.digest_enabled/digest_hour/digest_recipient_user_ids`,
  migrations `cop_0002`/`cop_0003`). **v2:** `digest_recipient_user_ids`
  is a JSONB list (one email per recipient, each scoped to that
  recipient's role) and `digest_hour` is matched against the **clinic's
  local hour** (`clinics.timezone`), not server-local. The recipient list
  has no FK — a deleted/expelled user leaves a stale id, which the task
  skips when it doesn't resolve to an active clinic member. Data is
  gathered ONLY via `tool_registry.call()` with the recipient's role
  permissions — never query other modules' tables from the task. Config
  UI at `/settings/integrations/copilot`. Each run reuses the clinic's
  one copilot agent (`service.get_or_create_copilot_agent`, oldest
  `type="copilot"` row) and one session per recipient
  (`surface=copilot_digest`) — never a new agent per morning (#1277).
  Recalls/budgets are fetched with `limit=DIGEST_SECTION_LIMIT` (50) and
  the headings use the tools' `total` plus a "+N more" line, never the
  row count; today's appointments drop `cancelled`/`no_show` (#1549). Design:
  `docs/technical/copilot/proactivity.md` + ADR 0014.
- **Nudges are event-driven, not LLM.** `events.on_appointment_cancelled`
  writes a `copilot_nudges` row; the drawer (`CopilotNudges.vue`) renders
  the localized text + chat prompt from `kind` + `payload` (the row
  stores no copy, so it stays locale-correct). Deduped per clinic on
  `dedupe_key`; `expires_at` is the start of the freed slot and expired
  rows are filtered out (no purge needed). `required_permission` gates
  visibility per viewer. Acting on a nudge sends its prompt as a chat
  turn and dismisses it.
- **Usage metrics read `agent_audit_logs`.** `GET /metrics`
  (`CopilotMetricsService`) joins audit logs to copilot agents
  (`agents.type == "copilot"`); there's no copilot-owned metrics table.
- **Pendientes aggregates via tools, not imports** (ADR 0015).
  `PendingService` calls `recalls.list_due_recalls` / `budget.list_budgets`
  through the registry with the caller's role — same path as chat/digest,
  so RBAC parity holds and `depends = []` stays true. It reuses the
  per-clinic agent (`get_or_create_copilot_agent`, same as chat/digest)
  + one session (metadata `surface=copilot_pending`) so a
  drawer open doesn't insert rows each time. Read-only: items deep-link to
  the owning module; the agent writes nothing here.
  `GET /pending` returns `{items, sections}`: each source is called with
  an explicit `limit=PENDING_SECTION_LIMIT` (20) and its `section` carries
  the tool's real `total` plus a link to the full filtered list, so the
  drawer shows "Showing N of M · See all" instead of a silent cap (#1137).
  A new source must report its `total` the same way.
- **Card amounts use the clinic currency** (#1177). `useCopilotFormat().money()`
  falls back to `useCurrency().currency` when a result has no `currency`
  (only payments tools return one). The generic result card formats a
  numeric key matching `MONEY_HINT` as money except counts: `COUNT_KEYS`
  (`total_patients`, `total_appointments`, `completed_total`) and a list
  envelope's `total` (`{total, <list>: [...]}` with no `id`; a single
  record such as `get_invoice` keeps its money `total`). A new tool
  returning a count whose key matches `MONEY_HINT` needs a `COUNT_KEYS` entry.

## Related ADRs / docs

- `docs/technical/copilot-agentic-architecture.md` (the full plan)
- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0002-per-module-alembic-branches.md`

## CHANGELOG

See `./CHANGELOG.md`.
