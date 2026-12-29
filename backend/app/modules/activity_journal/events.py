"""Transactional event handlers (ADR 0019) — the whole point of this module.

Every handler declares ``db``, so the bus treats it as transactional: the
row is flushed inside the *publisher's* transaction and committed (or
rolled back) with it. A handler failure aborts the publisher's operation
rather than silently losing the audit entry.

Subscription set: every EventType whose publishers all pass ``db=db``
(audited across ``app/``). Events published from non-transactional
contexts (gateways, background tasks, migration tooling — e.g.
``email.*``, ``copilot.*``, ``migration.*``, legacy odontogram updates)
are deliberately NOT subscribed: the bus raises RuntimeError when a
transactional handler receives no session, so subscribing to them would
crash those flows. See ``docs/technical/activity_journal/events.md`` for
the full inclusion/exclusion rationale.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events.types import EventType

from .models import ActivityJournalEntry

logger = logging.getLogger(__name__)

# Every event type whose publishers all publish inside a DB transaction.
# Events with any db-less publisher (email.*, copilot.*, migration.*,
# legacy odontogram updates, ...) are excluded on purpose — a
# transactional handler without a session raises RuntimeError and would
# break those flows. See docs/technical/activity_journal/events.md.
# Single source of truth: the module subscribes to this list and
# ``GET /activity_journal/event-types`` serves it to the journal page's
# event-type filter, so the filter cannot drift from the subscriptions.
SUBSCRIBED_EVENT_TYPES: list[str] = [
    # Agenda (incl. the dynamic status-map publishes in agenda/service.py)
    EventType.APPOINTMENT_SCHEDULED,
    EventType.APPOINTMENT_CONFIRMED,
    EventType.APPOINTMENT_CHECKED_IN,
    EventType.APPOINTMENT_IN_TREATMENT,
    EventType.APPOINTMENT_COMPLETED,
    EventType.APPOINTMENT_CANCELLED,
    EventType.APPOINTMENT_NO_SHOW,
    # Daily sheet printed (publisher passes db=db): who, day, blocks included.
    EventType.AGENDA_DAY_SHEET_PRINTED,
    # Budgets
    EventType.BUDGET_SENT,
    EventType.BUDGET_ACCEPTED,
    EventType.BUDGET_REJECTED,
    EventType.BUDGET_CANCELLED,
    EventType.BUDGET_RENEGOTIATED,
    EventType.BUDGET_SUPERSEDED,
    # Billing / payments
    EventType.INVOICE_SENT,
    EventType.PAYMENT_ALLOCATED,
    EventType.PAYMENT_REFUNDED,
    # Patients
    EventType.PATIENT_CREATED,
    EventType.PATIENT_ARCHIVED,
    # Recalls / treatments / lab
    EventType.RECALL_CREATED,
    EventType.ODONTOGRAM_TREATMENT_PERFORMED,
    EventType.LAB_ORDER_STATUS_CHANGED,
    EventType.TREATMENT_PLAN_TREATMENT_ADDED,
    EventType.TREATMENT_PLAN_TREATMENT_REMOVED,
    EventType.TREATMENT_PLAN_ITEM_SESSION_COMPLETED,
    EventType.TREATMENT_PLAN_BUDGET_SYNC_REQUESTED,
    # Documents — generated PDFs and unsigned consent deletions.
    EventType.DOCUMENT_GENERATED,
    EventType.DOCUMENT_CONSENT_DELETED,
    # Prescriptions — issue/cancel lifecycle (publisher passes db=db).
    EventType.PRESCRIPTION_ISSUED,
    EventType.PRESCRIPTION_CANCELLED,
    # Staff attendance — clock punches (publisher passes db=db).
    EventType.STAFF_ATTENDANCE_CLOCKED,
    # Treasury — transfers and corrections (publisher passes db=db).
    EventType.TREASURY_TRANSFERRED,
    EventType.TREASURY_CORRECTED,
]


# Payload keys inspected for actor attribution, in priority order. Only
# keys that hold a *user* id across all subscribed publishers are listed
# (each ``*_by`` key below is a ``users.id`` FK or ``ctx.user_id`` at its
# publish site) — e.g. ``professional_id`` may point at a catalog
# professional rather than a user, so it is not listed.
_ACTOR_KEYS = (
    "user_id",
    "actor_id",
    "created_by",
    "recorded_by",  # who logged a performed treatment (performed_by may be another professional)
    "changed_by",  # agenda status transitions
    "performed_by",  # odontogram.treatment.performed
    "completed_by",  # treatment_plan.item_session_completed
    "refunded_by",  # payment.refunded
    "cancelled_by",  # budget.cancelled / budget.renegotiated
    "resent_by",  # budget.superseded
    "accepted_by",  # budget.accepted (ctx.user_id; null on a public-link accept)
    "rejected_by",  # budget.rejected (ctx.user_id; null on a public-link reject)
    "sent_by",  # budget.sent / invoice.sent
    "recommended_by",  # recall.created
    "generated_by",  # document.generated (absent on a public consent signature)
)

# Payload keys that identify the row the event is about (after
# clinic_id/patient_id/actor keys are excluded). First match wins.
_SOURCE_ID_SUFFIX = "_id"


def _uuid_or_none(value) -> UUID | None:
    """Parse loosely: these handlers run inside the publisher's
    transaction, so a malformed id must degrade to NULL rather than
    abort the business operation being audited."""
    if not value or not str(value).strip():
        return None
    try:
        return UUID(str(value))
    except ValueError:
        return None


def _source_table(event_type_value: str) -> str:
    """``appointment.scheduled`` -> ``appointment`` (the event namespace)."""
    return event_type_value.split(".", 1)[0]


def _parse_occurred_at(data: dict) -> datetime:
    raw = data.get("occurred_at") or data.get("changed_at")
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            logger.warning("activity_journal: unparseable occurred_at %r", raw)
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    return datetime.now(UTC)


def make_handler(event_type_value: str):
    """Build a transactional handler bound to one event type value."""

    async def _record(data: dict, db: AsyncSession) -> None:
        clinic_id = _uuid_or_none(data.get("clinic_id"))
        if clinic_id is None:
            # A journal row without a clinic cannot be scoped or isolated;
            # skip instead of crashing the publisher's business operation.
            logger.warning(
                "activity_journal: %s payload without valid clinic_id — skipped",
                event_type_value,
            )
            return

        actor_id = next(
            (aid for k in _ACTOR_KEYS if (aid := _uuid_or_none(data.get(k))) is not None),
            None,
        )

        patient_id = _uuid_or_none(data.get("patient_id"))

        source_entity_id = next(
            (
                sid
                for key, value in data.items()
                if key.endswith(_SOURCE_ID_SUFFIX)
                and key not in ("clinic_id", "patient_id", *_ACTOR_KEYS)
                and (sid := _uuid_or_none(value)) is not None
            ),
            None,
        )
        # Patient-only events (e.g. patient.created) carry no separate
        # entity id — the row is about the patient itself.
        source_entity_id = source_entity_id or patient_id

        db.add(
            ActivityJournalEntry(
                clinic_id=clinic_id,
                event_type=event_type_value,
                actor_id=actor_id,
                patient_id=patient_id,
                source_table=_source_table(event_type_value),
                source_entity_id=source_entity_id,
                payload=dict(data),
                occurred_at=_parse_occurred_at(data),
            )
        )
        # flush, never commit — ADR 0019 transactional handler.

    _record.__name__ = f"on_{event_type_value.replace('.', '_')}"
    _record.__qualname__ = _record.__name__
    return _record


def build_handlers(event_types) -> dict:
    """Map each EventType constant to its transactional handler."""
    return {et: make_handler(et.value if hasattr(et, "value") else str(et)) for et in event_types}
