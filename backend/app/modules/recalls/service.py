"""Recalls module service layer.

Static-method classes — routers stay thin, business logic lives here.
Multi-tenancy is mandatory: every query filters by ``clinic_id``.
"""

from __future__ import annotations

import logging
from calendar import monthrange
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership, User
from app.core.events import event_bus
from app.core.events.types import EventType
from app.core.utils.dates import clinic_today_for, clinic_zone_for
from app.modules.agenda.models import Appointment
from app.modules.patients.models import Patient

from .models import (
    DEFAULT_CATEGORY_TO_REASON,
    DEFAULT_REASON_INTERVALS,
    MAX_REASON_INTERVAL_MONTHS,
    Recall,
    RecallContactAttempt,
    RecallSettings,
)

logger = logging.getLogger(__name__)


# Status sets used in multiple queries.
TO_CALL_STATUSES = ("pending", "contacted_no_answer")
ACTIVE_STATUSES = (*TO_CALL_STATUSES, "contacted_scheduled")
OPEN_STATUSES = ACTIVE_STATUSES + ("needs_review",)
TERMINAL_STATUSES = ("done", "cancelled")


class RecallClosedError(Exception):
    """The action needs an open recall, and this one is done or cancelled."""


class RecallDuplicateError(Exception):
    """A PATCH would give the patient a second active recall for one reason;
    ``create`` folds that case into the existing row (#1453)."""

    def __init__(self, existing_id: UUID) -> None:
        super().__init__(str(existing_id))
        self.existing_id = existing_id


class RecallReferenceError(ValueError):
    """An appointment or professional id that isn't this clinic's (or, for an
    appointment, this patient's). Both columns are plain FKs, so an unknown id
    was a 500 and another clinic's id was stored."""


async def _author_name(db: AsyncSession, user_id: UUID) -> str:
    """The user's display name for a note stamp (the id if the user is gone)."""
    row = (
        await db.execute(select(User.first_name, User.last_name).where(User.id == user_id))
    ).one_or_none()
    if row is None:
        return str(user_id)
    return f"{row.first_name} {row.last_name}".strip() or str(user_id)


async def _check_professional(db: AsyncSession, clinic_id: UUID, user_id: UUID | None) -> None:
    if user_id is None:
        return
    member = await db.scalar(
        select(ClinicMembership.id)
        .where(
            ClinicMembership.clinic_id == clinic_id,
            ClinicMembership.user_id == user_id,
            ClinicMembership.is_professional.is_(True),
        )
        .limit(1)
    )
    if member is None:
        raise RecallReferenceError("Invalid professional for this clinic")


async def _check_appointment(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID, appointment_id: UUID | None
) -> None:
    """The linked appointment must be this patient's: completing it closes the
    recall (``on_appointment_completed``), so another patient's visit would
    mark this patient's recall done."""
    if appointment_id is None:
        return
    found = await db.scalar(
        select(Appointment.id).where(
            Appointment.id == appointment_id,
            Appointment.clinic_id == clinic_id,
            Appointment.patient_id == patient_id,
        )
    )
    if found is None:
        raise RecallReferenceError("Appointment not found for this patient")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize_due_month(d: date) -> date:
    """Always day-1 of the month — keeps the index selective."""
    return date(d.year, d.month, 1)


def _overdue(today: date):
    """Use the exact deadline, or the end of the target month if only a month is known."""
    return case(
        (Recall.due_date.is_not(None), Recall.due_date < today),
        else_=Recall.due_month < _normalize_due_month(today),
    )


def _to_call(today: date):
    return or_(
        Recall.status.in_(TO_CALL_STATUSES),
        and_(
            Recall.status == "contacted_scheduled",
            Recall.linked_appointment_id.is_(None),
            _overdue(today),
        ),
    )


def _add_months(d: date, months: int) -> date:
    """Add N calendar months to a day-1 date, returning a day-1 date."""
    base = _normalize_due_month(d)
    total = base.year * 12 + (base.month - 1) + months
    year, month = divmod(total, 12)
    return date(year, month + 1, 1)


def _move_due_date(d: date | None, due_month: date) -> date | None:
    """Keep an exact due day in the target month, clamping short months."""
    if d is None:
        return None
    return date(
        due_month.year, due_month.month, min(d.day, monthrange(due_month.year, due_month.month)[1])
    )


def _build_event_payload(recall: Recall) -> dict[str, Any]:
    return {
        "recall_id": str(recall.id),
        "clinic_id": str(recall.clinic_id),
        "patient_id": str(recall.patient_id),
        "reason": recall.reason,
        "due_month": recall.due_month.isoformat(),
        "priority": recall.priority,
        "status": recall.status,
        "recommended_by": str(recall.recommended_by) if recall.recommended_by else None,
    }


@dataclass
class RecallFilters:
    month: date | None = None  # any day in target month, normalised internally
    due_from: date | None = None
    due_to: date | None = None
    reason: str | None = None
    professional_id: UUID | None = None
    status: str | None = None
    priority: str | None = None
    exclude_closed: bool = False
    overdue: bool = False  # still to call + deadline has passed
    patient_id: UUID | None = None
    include_archived_patients: bool = False  # surfaces needs_review bucket
    include_do_not_contact: bool = False


# ---------------------------------------------------------------------------
# RecallService
# ---------------------------------------------------------------------------


class RecallService:
    """Business logic for ``recalls`` and ``recall_contact_attempts``."""

    # --- Read ----------------------------------------------------------------

    @staticmethod
    def _conditions(clinic_id: UUID, filters: RecallFilters, today: date) -> list[Any]:
        """One predicate builder for the list, export and dashboard counters."""
        # Both predicates matter: Recall.clinic_id scopes the rows, and
        # Patient.clinic_id keeps the join from ever surfacing a foreign
        # patient's name/phone if a stray cross-clinic recall exists
        # (defense in depth behind create()'s patient-clinic guard).
        conditions = [
            Recall.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
        ]

        if not filters.include_archived_patients:
            conditions.append(Patient.status != "archived")
        if not filters.include_do_not_contact:
            conditions.append(Patient.do_not_contact.is_(False))

        if filters.due_from is not None or filters.due_to is not None:
            conditions.append(Recall.due_date.is_not(None))
            if filters.due_from is not None:
                conditions.append(Recall.due_date >= filters.due_from)
            if filters.due_to is not None:
                conditions.append(Recall.due_date <= filters.due_to)
        elif filters.month and not filters.overdue:
            month = _normalize_due_month(filters.month)
            conditions.append(Recall.due_month == month)

        if filters.reason:
            conditions.append(Recall.reason == filters.reason)
        if filters.priority:
            conditions.append(Recall.priority == filters.priority)
        if filters.professional_id:
            conditions.append(Recall.assigned_professional_id == filters.professional_id)
        if filters.patient_id:
            conditions.append(Recall.patient_id == filters.patient_id)
        if filters.exclude_closed and not filters.status:
            conditions.append(Recall.status.not_in(TERMINAL_STATUSES))
        if filters.status and filters.status != "to_call":
            conditions.append(Recall.status == filters.status)
        if filters.status == "to_call" or filters.overdue:
            conditions.append(_to_call(today))
            if filters.overdue:
                conditions.append(_overdue(today))

        return conditions

    @staticmethod
    async def list(
        db: AsyncSession,
        clinic_id: UUID,
        filters: RecallFilters,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[Recall], int]:
        conditions = RecallService._conditions(
            clinic_id, filters, await clinic_today_for(db, clinic_id)
        )

        count_stmt = (
            select(func.count(Recall.id))
            .select_from(Recall)
            .join(Patient, Patient.id == Recall.patient_id)
            .where(*conditions)
        )
        total = int((await db.execute(count_stmt)).scalar_one() or 0)

        # Read the latest outcome and its timestamp with the page, without
        # fetching the history or issuing a query per row.
        latest = (
            select(RecallContactAttempt.attempted_at, RecallContactAttempt.outcome)
            .where(
                RecallContactAttempt.clinic_id == clinic_id,
                RecallContactAttempt.recall_id == Recall.id,
            )
            .order_by(RecallContactAttempt.attempted_at.desc(), RecallContactAttempt.id.desc())
            .limit(1)
            .lateral()
        )
        stmt = (
            select(Recall, Patient, latest.c.attempted_at, latest.c.outcome)
            .join(Patient, Patient.id == Recall.patient_id)
            .outerjoin(latest, true())
            .where(*conditions)
        )

        priority_order = case(
            (Recall.priority == "high", 0),
            (Recall.priority == "normal", 1),
            (Recall.priority == "low", 2),
            else_=3,
        )
        stmt = (
            stmt.order_by(priority_order, Recall.due_month, Recall.created_at, Recall.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await db.execute(stmt)
        rows = result.all()
        items: list[Recall] = []
        for recall, patient, attempted_at, outcome in rows:
            recall.last_attempt = (  # type: ignore[attr-defined]
                {"attempted_at": attempted_at, "outcome": outcome} if attempted_at else None
            )
            # Attach patient brief without a relationship — the API layer
            # serialises ``patient`` from the column we set here.
            recall.patient = patient  # type: ignore[attr-defined]
            items.append(recall)
        return items, total

    @staticmethod
    async def get(db: AsyncSession, clinic_id: UUID, recall_id: UUID) -> Recall | None:
        stmt = select(Recall).where(Recall.id == recall_id, Recall.clinic_id == clinic_id)
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_with_attempts(
        db: AsyncSession, clinic_id: UUID, recall_id: UUID
    ) -> tuple[Recall | None, list[RecallContactAttempt]]:
        recall = await RecallService.get(db, clinic_id, recall_id)
        if not recall:
            return None, []
        result = await db.execute(
            select(RecallContactAttempt)
            .where(RecallContactAttempt.recall_id == recall.id)
            .order_by(RecallContactAttempt.attempted_at.desc())
        )
        return recall, list(result.scalars().all())

    @staticmethod
    async def list_attempts(
        db: AsyncSession, clinic_id: UUID, recall_id: UUID
    ) -> list[RecallContactAttempt]:
        result = await db.execute(
            select(RecallContactAttempt)
            .where(
                RecallContactAttempt.clinic_id == clinic_id,
                RecallContactAttempt.recall_id == recall_id,
            )
            .order_by(RecallContactAttempt.attempted_at.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    async def attempt_author_names(
        db: AsyncSession, attempts: Sequence[RecallContactAttempt]
    ) -> dict[UUID, str]:
        """Display names of the users who logged ``attempts`` (one query).

        A user row that no longer exists is simply absent from the map.
        """
        return await RecallService.user_names(db, {a.attempted_by for a in attempts})

    @staticmethod
    async def user_names(db: AsyncSession, user_ids: set[UUID]) -> dict[UUID, str]:
        """Display names for ``user_ids`` (one query); unknown or nameless
        users are absent from the map."""
        if not user_ids:
            return {}
        rows = (
            await db.execute(
                select(User.id, User.first_name, User.last_name).where(User.id.in_(user_ids))
            )
        ).all()
        names: dict[UUID, str] = {}
        for row in rows:
            name = f"{row.first_name or ''} {row.last_name or ''}".strip()
            if name:
                names[row.id] = name
        return names

    @staticmethod
    async def list_for_patient(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, limit: int = 50
    ) -> list[Recall]:
        result = await db.execute(
            select(Recall)
            .where(Recall.clinic_id == clinic_id, Recall.patient_id == patient_id)
            .order_by(Recall.due_month.desc(), Recall.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    # --- Duplicate guard helper ---------------------------------------------

    @staticmethod
    async def find_pending_for(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, reason: str
    ) -> Recall | None:
        result = await db.execute(
            select(Recall).where(
                Recall.clinic_id == clinic_id,
                Recall.patient_id == patient_id,
                Recall.reason == reason,
                Recall.status.in_(ACTIVE_STATUSES),
            )
        )
        return result.scalars().first()

    # --- Write ---------------------------------------------------------------

    @staticmethod
    async def create(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict[str, Any],
        recommended_by: UUID | None,
    ) -> tuple[Recall, bool]:
        """Create or update-the-existing-pending row for the patient.

        Returns ``(recall, created)`` — ``created`` is False when the
        duplicate guard updated an existing row instead of inserting.
        Publishes ``recall.created`` only when ``created`` is True.

        Raises ``ValueError`` if ``patient_id`` does not belong to
        ``clinic_id`` — otherwise a caller (HTTP or copilot tool) could
        create a recall pointing at another clinic's patient and read
        that patient's name/phone back through the list/export (audit
        multi-tenancy #1). An archived patient counts as not found, as in
        the agenda: ``recall.created`` would queue a reminder to someone the
        clinic no longer treats (#1526).
        """
        patient_in_clinic = await db.execute(
            select(Patient.id).where(
                Patient.id == data["patient_id"],
                Patient.clinic_id == clinic_id,
                Patient.status != "archived",
            )
        )
        if patient_in_clinic.scalar_one_or_none() is None:
            raise ValueError("Patient not found in this clinic")
        await _check_professional(db, clinic_id, data.get("assigned_professional_id"))

        existing = await RecallService.find_pending_for(
            db, clinic_id, data["patient_id"], data["reason"]
        )
        normalised_due_month = _normalize_due_month(data["due_month"])

        if existing:
            existing.due_month = normalised_due_month
            existing.due_date = data.get("due_date")
            existing.priority = data.get("priority", existing.priority)
            existing.reason_note = data.get("reason_note")
            existing.assigned_professional_id = data.get("assigned_professional_id")
            existing.linked_treatment_id = data.get("linked_treatment_id")
            existing.linked_treatment_category_key = data.get("linked_treatment_category_key")
            await db.flush()
            return existing, False

        recall = Recall(
            clinic_id=clinic_id,
            patient_id=data["patient_id"],
            due_month=normalised_due_month,
            due_date=data.get("due_date"),
            reason=data["reason"],
            reason_note=data.get("reason_note"),
            priority=data.get("priority", "normal"),
            status="pending",
            recommended_by=recommended_by,
            assigned_professional_id=data.get("assigned_professional_id"),
            contact_attempt_count=0,
            linked_treatment_id=data.get("linked_treatment_id"),
            linked_treatment_category_key=data.get("linked_treatment_category_key"),
        )
        db.add(recall)
        await db.flush()
        await event_bus.publish(EventType.RECALL_CREATED, _build_event_payload(recall), db=db)
        return recall, True

    @staticmethod
    async def update(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        data: dict[str, Any],
    ) -> Recall | None:
        recall = await RecallService._get_open(db, clinic_id, recall_id)
        if not recall:
            return None
        new_reason = data.get("reason")
        if new_reason and new_reason != recall.reason:
            # Same rule as the create guard: one active recall per
            # (patient, reason). Checked before any field is touched.
            existing = await RecallService.find_pending_for(
                db, clinic_id, recall.patient_id, new_reason
            )
            if existing is not None:
                raise RecallDuplicateError(existing.id)
        if "due_month" in data and data["due_month"]:
            new_month = _normalize_due_month(data["due_month"])
            if new_month != recall.due_month and "due_date" not in data:
                recall.due_date = _move_due_date(recall.due_date, new_month)
            recall.due_month = new_month
        if "due_date" in data:
            recall.due_date = data["due_date"]
        if "reason" in data and data["reason"]:
            recall.reason = data["reason"]
        if "reason_note" in data:
            recall.reason_note = data["reason_note"]
        if "priority" in data and data["priority"]:
            recall.priority = data["priority"]
        if "assigned_professional_id" in data:
            await _check_professional(db, clinic_id, data["assigned_professional_id"])
            recall.assigned_professional_id = data["assigned_professional_id"]
        await db.flush()
        return recall

    @staticmethod
    async def _get_open(db: AsyncSession, clinic_id: UUID, recall_id: UUID) -> Recall | None:
        """Lock the recall and refuse a closed one, so a second concurrent
        call waits and then sees the first call's status (#804)."""
        recall = await RecallService.get(db, clinic_id, recall_id)
        if not recall:
            return None
        await db.refresh(recall, attribute_names=["status"], with_for_update=True)
        if recall.status in TERMINAL_STATUSES:
            raise RecallClosedError(recall.status)
        return recall

    @staticmethod
    async def snooze(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        months: int,
        reason_note: str | None,
        by_user: UUID | None,
    ) -> Recall | None:
        recall = await RecallService._get_open(db, clinic_id, recall_id)
        if not recall:
            return None
        recall.due_month = _add_months(recall.due_month, months)
        recall.due_date = _move_due_date(recall.due_date, recall.due_month)
        if reason_note:
            # The clinic's day and the author's name: the server's UTC day
            # is off by one for hours daily, and a raw UUID tells staff
            # nothing while eating the clamped note (#1148).
            day = datetime.now(await clinic_zone_for(db, clinic_id)).strftime("%Y-%m-%d")
            author = await _author_name(db, by_user) if by_user else "system"
            stamp = f"{day} ({author}): "
            recall.reason_note = (
                (recall.reason_note + "\n" if recall.reason_note else "")
                + stamp
                + f"snoozed +{months}mo · {reason_note}"
            )
        recall.status = "pending"
        # Put off means no longer that visit's recall: left linked, the old
        # appointment's completion closed it (#1010).
        recall.linked_appointment_id = None
        await db.flush()
        payload = _build_event_payload(recall)
        payload["snoozed_months"] = months
        await event_bus.publish(EventType.RECALL_SNOOZED, payload)
        return recall

    @staticmethod
    async def cancel(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        note: str | None,
        by_user: UUID | None,
    ) -> Recall | None:
        recall = await RecallService._get_open(db, clinic_id, recall_id)
        if not recall:
            return None
        recall.status = "cancelled"
        if note:
            recall.reason_note = (
                recall.reason_note + "\n" if recall.reason_note else ""
            ) + f"cancelled: {note}"
        await db.flush()
        await event_bus.publish(EventType.RECALL_CANCELLED, _build_event_payload(recall))
        return recall

    @staticmethod
    async def mark_done(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        by_user: UUID | None,
        commit: bool = True,
    ) -> Recall | None:
        recall = await RecallService._get_open(db, clinic_id, recall_id)
        if not recall:
            return None
        recall.status = "done"
        recall.completed_at = datetime.now(UTC)
        await db.flush()
        await event_bus.publish(EventType.RECALL_COMPLETED, _build_event_payload(recall))
        return recall

    @staticmethod
    async def log_attempt(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        attempt_data: dict[str, Any],
        by_user: UUID,
    ) -> tuple[Recall, RecallContactAttempt] | None:
        recall = await RecallService._get_open(db, clinic_id, recall_id)
        if not recall:
            return None
        await _check_appointment(
            db, clinic_id, recall.patient_id, attempt_data.get("linked_appointment_id")
        )
        attempt = RecallContactAttempt(
            recall_id=recall.id,
            clinic_id=clinic_id,
            attempted_by=by_user,
            channel=attempt_data["channel"],
            outcome=attempt_data["outcome"],
            note=attempt_data.get("note"),
        )
        db.add(attempt)
        recall.contact_attempt_count = (recall.contact_attempt_count or 0) + 1
        recall.last_contact_attempt_at = datetime.now(UTC)

        outcome = attempt_data["outcome"]
        linked = attempt_data.get("linked_appointment_id")
        if outcome == "scheduled":
            recall.status = "contacted_scheduled"
            if linked:
                recall.linked_appointment_id = linked
        elif outcome == "declined":
            recall.status = "contacted_declined"
        elif outcome in ("no_answer", "voicemail", "wrong_number"):
            if recall.status == "pending":
                recall.status = "contacted_no_answer"

        await db.flush()
        return recall, attempt

    @staticmethod
    async def link_appointment(
        db: AsyncSession,
        clinic_id: UUID,
        recall_id: UUID,
        appointment_id: UUID,
    ) -> Recall | None:
        recall = await RecallService.get(db, clinic_id, recall_id)
        if not recall:
            return None
        await _check_appointment(db, clinic_id, recall.patient_id, appointment_id)
        recall.linked_appointment_id = appointment_id
        if recall.status in ("pending", "contacted_no_answer"):
            recall.status = "contacted_scheduled"
        await db.flush()
        return recall

    @staticmethod
    async def auto_link_for_appointment(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        appointment_id: UUID,
        appointment_date: date,
        recall_id: UUID | None = None,
    ) -> Recall | None:
        """Called from ``on_appointment_scheduled``.

        Conservative auto-link policy: link the appointment only when
        the patient has *exactly one* active recall whose ``due_month``
        is at or before the appointment month. Bails out when there are
        zero or two-plus candidates so the system never silently
        attaches the appointment to the wrong recall — reception keeps
        the explicit "Agendar cita" path from a recall row when the
        patient has more than one active recall.
        """
        stmt = select(Recall).where(
            Recall.clinic_id == clinic_id,
            Recall.patient_id == patient_id,
            Recall.status.in_(
                (*ACTIVE_STATUSES, "contacted_declined", "needs_review")
                if recall_id is not None
                else ACTIVE_STATUSES
            ),
            Recall.linked_appointment_id.is_(None),
        )
        if recall_id is not None:
            # An explicit selection must never fall back to a different recall.
            stmt = stmt.where(Recall.id == recall_id)
        else:
            stmt = stmt.where(Recall.due_month <= _normalize_due_month(appointment_date))
        # Two candidates are enough to detect ambiguity.
        result = await db.execute(
            stmt.limit(2).with_for_update().execution_options(populate_existing=True)
        )
        candidates = list(result.scalars().all())
        if len(candidates) != 1:
            # Zero candidates: nothing to do.
            # Two-plus: ambiguous — let reception link manually.
            return None
        recall = candidates[0]
        recall.linked_appointment_id = appointment_id
        recall.status = "contacted_scheduled"
        await db.flush()
        return recall

    # --- Suggestion ----------------------------------------------------------

    @staticmethod
    async def suggest_next_for_treatment(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        treatment_category_key: str | None,
        treatment_id: UUID | None = None,
    ) -> dict[str, Any] | None:
        """Compute a non-binding next-recall suggestion.

        Returns ``None`` when the patient is excluded
        (archived / do_not_contact) or no mapping exists for the
        given category. Caller decides whether to materialise the
        suggestion as a recall (via POST /recalls).
        """
        patient = (
            await db.execute(
                select(Patient).where(
                    Patient.id == patient_id,
                    Patient.clinic_id == clinic_id,
                )
            )
        ).scalar_one_or_none()
        if not patient:
            return None
        if patient.status == "archived" or patient.do_not_contact:
            return None

        settings = await RecallSettingsService.get_or_create(db, clinic_id)
        reason = (
            settings.category_to_reason.get(treatment_category_key)
            if treatment_category_key
            else None
        )
        if not reason:
            return None
        interval = settings.reason_intervals.get(reason)
        # 0 / missing means "no suggestion". A value saved before the
        # 0..60 bound existed (negative, huge, non-integer) is skipped
        # the same way rather than guessed at: a negative one would
        # suggest a recall already overdue, a huge one overflows
        # ``date`` and turned this endpoint into a 500 (#1244).
        if (
            not isinstance(interval, int)
            or isinstance(interval, bool)
            or not 0 < interval <= MAX_REASON_INTERVAL_MONTHS
        ):
            return None
        due_month = _add_months(await clinic_today_for(db, clinic_id), interval)
        return {
            "patient_id": patient_id,
            "reason": reason,
            "due_month": due_month,
            "interval_months": interval,
            "treatment_category_key": treatment_category_key,
            "treatment_id": treatment_id,
            "matched_setting": True,
        }

    # --- Stats / export ------------------------------------------------------

    @staticmethod
    async def dashboard_stats(
        db: AsyncSession, clinic_id: UUID, today: date | None = None, month: date | None = None
    ) -> dict[str, int | float | None]:
        tz = await clinic_zone_for(db, clinic_id)
        today = today or datetime.now(tz).date()
        month_start = _normalize_due_month(today)
        month_end = _add_months(month_start, 1)
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        # "This month" is the clinic's month. A naive bound would be read in
        # the app process's zone, so the KPI moved with the container's TZ.
        month_start_at = datetime.combine(month_start, datetime.min.time(), tzinfo=tz)
        month_end_at = datetime.combine(month_end, datetime.min.time(), tzinfo=tz)

        async def count_where(*conditions: Any, filters: RecallFilters | None = None) -> int:
            stmt = (
                select(func.count())
                .select_from(Recall)
                .join(Patient, Patient.id == Recall.patient_id)
                .where(
                    *RecallService._conditions(clinic_id, filters or RecallFilters(), today),
                    *conditions,
                )
            )
            return int((await db.execute(stmt)).scalar_one() or 0)

        to_call = _to_call(today)
        due_this_week = await count_where(
            filters=RecallFilters(status="to_call", due_from=week_start, due_to=week_end)
        )
        due_this_month = await count_where(
            filters=RecallFilters(status="to_call", month=month_start)
        )
        due_next_month = await count_where(filters=RecallFilters(status="to_call", month=month_end))
        overdue = await count_where(filters=RecallFilters(status="to_call", overdue=True))
        scheduled = and_(Recall.status == "contacted_scheduled", ~to_call)
        scheduled_this_month = await count_where(scheduled, Recall.due_month == month_start)
        completed_this_month_count = await count_where(
            Recall.status == "done",
            Recall.completed_at >= month_start_at,
            Recall.completed_at < month_end_at,
        )
        # Count each contacted recall once in its target month. A manual
        # closure without a call or a linked visit is not a conversion.
        target_month = _normalize_due_month(month or today)
        contacted = or_(
            Recall.status.startswith("contacted_", autoescape=True),
            Recall.contact_attempt_count > 0,
            Recall.linked_appointment_id.is_not(None),
        )
        denominator = await count_where(Recall.due_month == target_month, contacted)
        converted = await count_where(
            Recall.due_month == target_month,
            contacted,
            or_(scheduled, Recall.status == "done"),
        )
        conversion_rate = round(converted / denominator, 4) if denominator else None
        return {
            "due_this_week": due_this_week,
            "due_this_month": due_this_month,
            "due_next_month": due_next_month,
            "overdue": overdue,
            "scheduled_this_month": scheduled_this_month,
            "completed_this_month": completed_this_month_count,
            "conversion_rate": conversion_rate,
        }

    @staticmethod
    async def export_rows(
        db: AsyncSession,
        clinic_id: UUID,
        filters: RecallFilters,
    ) -> Sequence[tuple[Recall, Patient]]:
        """Stream rows for CSV export. Same filter rules as ``list``."""
        items, _ = await RecallService.list(db, clinic_id, filters, page=1, page_size=10_000)
        # Patient was attached as ``recall.patient`` in ``list``.
        return [(r, r.patient) for r in items]  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# RecallSettingsService
# ---------------------------------------------------------------------------


class RecallSettingsService:
    @staticmethod
    async def get_or_create(db: AsyncSession, clinic_id: UUID) -> RecallSettings:
        result = await db.execute(
            select(RecallSettings).where(RecallSettings.clinic_id == clinic_id)
        )
        settings = result.scalar_one_or_none()
        if settings:
            return settings
        settings = RecallSettings(
            clinic_id=clinic_id,
            reason_intervals=dict(DEFAULT_REASON_INTERVALS),
            category_to_reason=dict(DEFAULT_CATEGORY_TO_REASON),
            auto_suggest_on_treatment_completed=True,
            auto_link_on_appointment_scheduled=True,
        )
        db.add(settings)
        await db.flush()
        return settings

    @staticmethod
    async def update(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict[str, Any],
    ) -> RecallSettings:
        settings = await RecallSettingsService.get_or_create(db, clinic_id)
        if "reason_intervals" in data and data["reason_intervals"] is not None:
            settings.reason_intervals = data["reason_intervals"]
        if "category_to_reason" in data and data["category_to_reason"] is not None:
            settings.category_to_reason = data["category_to_reason"]
        if (
            "auto_suggest_on_treatment_completed" in data
            and data["auto_suggest_on_treatment_completed"] is not None
        ):
            settings.auto_suggest_on_treatment_completed = data[
                "auto_suggest_on_treatment_completed"
            ]
        if (
            "auto_link_on_appointment_scheduled" in data
            and data["auto_link_on_appointment_scheduled"] is not None
        ):
            settings.auto_link_on_appointment_scheduled = data["auto_link_on_appointment_scheduled"]
        settings.updated_at = datetime.now(UTC)
        await db.flush()
        return settings


# ---------------------------------------------------------------------------
# Re-export for convenience.
# ---------------------------------------------------------------------------

__all__ = [
    "ACTIVE_STATUSES",
    "OPEN_STATUSES",
    "TERMINAL_STATUSES",
    "RecallDuplicateError",
    "RecallFilters",
    "RecallService",
    "RecallSettingsService",
    "_add_months",
    "_normalize_due_month",
]
