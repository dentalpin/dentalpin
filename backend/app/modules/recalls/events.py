"""Recalls module event subscribers.

Reacts to lifecycle events from ``patients``, ``agenda`` and
``treatment_plan``. All cross-module data is consumed via event
payloads — recalls never imports another module's models, except
``Patient`` (which is in ``manifest.depends``) for read-side queries.

Registered in :class:`~app.modules.recalls.RecallsModule.get_event_handlers`.

All state-changing handlers here are **transactional** (ADR 0019): they
declare ``db`` and run inside the publisher's session. A recall's link to an
appointment is an FK to ``appointments.id``, so an own-session handler cannot
even write it before the publisher commits — the row is invisible to a second
connection and the FK check fails (issue #183). Running in-tx also keeps the
recall's state and the appointment's state from diverging when one of them
rolls back.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.utils.dates import clinic_zone_for

from .models import Recall
from .service import RecallClosedError, RecallService, RecallSettingsService

logger = logging.getLogger(__name__)


def _safe_uuid(raw: Any) -> UUID | None:
    if raw is None:
        return None
    if isinstance(raw, UUID):
        return raw
    try:
        return UUID(str(raw))
    except (ValueError, TypeError):
        return None


async def on_appointment_scheduled(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Link an explicit recall or auto-link a single eligible candidate.

    Transactional: ``Recall.linked_appointment_id`` is an FK to the
    appointment the publisher has only flushed, so this has to run on the
    publisher's session.

    Match policy (V1): same patient + the appointment date is on or
    after the recall's ``due_month`` (which is day-1 of the target
    month). Reason match is best-effort since agenda's
    ``treatment_type`` is free-text — we don't gate on it.
    """
    appointment_id = _safe_uuid(data.get("appointment_id"))
    clinic_id = _safe_uuid(data.get("clinic_id"))
    patient_id = _safe_uuid(data.get("patient_id"))
    start_time_raw = data.get("start_time")
    if not (appointment_id and clinic_id and patient_id and start_time_raw):
        return

    try:
        start_time = (
            start_time_raw
            if isinstance(start_time_raw, datetime)
            else datetime.fromisoformat(str(start_time_raw))
        )
    except (TypeError, ValueError):
        return

    recall_id = _safe_uuid(data.get("recall_id"))
    if data.get("recall_id") is not None and recall_id is None:
        return
    if recall_id is None:
        settings = await RecallSettingsService.get_or_create(db, clinic_id)
        if not settings.auto_link_on_appointment_scheduled:
            return
    # ``start_time`` is an instant; ``due_month`` is a clinic calendar month.
    # Its UTC date put a Jan 31 evening appointment in a UTC-6 clinic in
    # February, and a Feb 1 morning one in a UTC+9 clinic in January.
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=UTC)
    zone = await clinic_zone_for(db, clinic_id)
    await RecallService.auto_link_for_appointment(
        db,
        clinic_id=clinic_id,
        patient_id=patient_id,
        appointment_id=appointment_id,
        appointment_date=start_time.astimezone(zone).date(),
        recall_id=recall_id,
    )


async def on_appointment_completed(data: dict[str, Any], *, db: AsyncSession) -> None:
    """If a recall was linked to the completed appointment, mark it done.

    Transactional: the recall closes with the appointment or not at all.
    """
    appointment_id = _safe_uuid(data.get("appointment_id"))
    clinic_id = _safe_uuid(data.get("clinic_id"))
    if not (appointment_id and clinic_id):
        return

    result = await db.execute(
        select(Recall).where(
            Recall.clinic_id == clinic_id,
            Recall.linked_appointment_id == appointment_id,
            or_(
                Recall.status.in_(("contacted_scheduled", "pending")),
                # Parked by the patient archive: the visit still happened,
                # and ``patient.restored`` would otherwise bring back a
                # recall linked to a completed appointment (#1573).
                and_(
                    Recall.status == "needs_review",
                    Recall.status_before_archive.is_not(None),
                ),
            ),
        )
    )
    for recall in result.scalars().all():
        try:
            await RecallService.mark_done(
                db,
                clinic_id=clinic_id,
                recall_id=recall.id,
                by_user=None,
                commit=False,
            )
        except RecallClosedError:
            # Closed by someone else after the query above; nothing to do.
            continue


async def on_appointment_cancelled(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Unlink the cancelled appointment from any recall and revert
    the recall to ``pending`` so it shows up on the call list again.

    Transactional: leaving a recall pointing at a cancelled appointment
    (or freeing it for a cancellation that rolled back) both put the call
    list out of sync with the agenda.
    """
    await _release_appointment(data, db=db)


async def on_appointment_no_show(data: dict[str, Any], *, db: AsyncSession) -> None:
    """A missed visit frees the recall like a cancellation does (#1308).

    Without it the recall stayed ``contacted_scheduled`` and linked to the
    no-show for ever: off the call list, skipped by auto-link, and never
    closed by the patient's next completed visit.

    Transactional, for the same reason as :func:`on_appointment_cancelled`.
    """
    await _release_appointment(data, db=db)


async def _release_appointment(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Unlink the appointment from its open recalls and send a
    ``contacted_scheduled`` recall back to ``pending``."""
    appointment_id = _safe_uuid(data.get("appointment_id"))
    clinic_id = _safe_uuid(data.get("clinic_id"))
    if not (appointment_id and clinic_id):
        return

    result = await db.execute(
        select(Recall).where(
            Recall.clinic_id == clinic_id,
            Recall.linked_appointment_id == appointment_id,
        )
    )
    now = datetime.now(UTC)
    for recall in result.scalars().all():
        if recall.status in ("done", "cancelled"):
            continue
        recall.linked_appointment_id = None
        if recall.status == "contacted_scheduled":
            recall.status = "pending"
        recall.updated_at = now


async def on_treatment_plan_completed(data: dict[str, Any]) -> None:
    """Reserved hook for future analytics. The actual suggestion is
    pulled by the frontend via ``GET /recalls/suggestions/next``;
    keeping the handler stateless avoids race conditions and stale
    suggestion rows when the user dismisses a hint.

    The handler still runs so module manifests / event catalogs stay
    consistent and so we have a place to extend later (e.g. notify a
    pro of upcoming auto-suggestions). For now it just logs.

    own-session: payload-only, no DB access at all.
    """
    if not data.get("treatment_category_key"):
        return
    logger.debug(
        "recalls.on_treatment_plan_completed: clinic=%s patient=%s category=%s",
        data.get("clinic_id"),
        data.get("patient_id"),
        data.get("treatment_category_key"),
    )


async def on_patient_archived(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Move active recalls to the ``needs_review`` bucket when the
    patient is archived. Never deletes — the call list filter keeps
    them out of the active queue while preserving history.

    Transactional: this is a cascade of the archive, so it lives or dies
    with it. Otherwise a failed archive leaves the recalls parked.
    """
    patient_id = _safe_uuid(data.get("patient_id"))
    clinic_id = _safe_uuid(data.get("clinic_id"))
    if not patient_id:
        return

    stmt = select(Recall).where(
        Recall.patient_id == patient_id,
        Recall.status.in_(("pending", "contacted_no_answer", "contacted_scheduled")),
    )
    if clinic_id:
        stmt = stmt.where(Recall.clinic_id == clinic_id)
    result = await db.execute(stmt)
    now = datetime.now(UTC)
    for recall in result.scalars().all():
        # The marker ``patient.restored`` reads: only recalls parked here
        # come back, with the status they had (#1573).
        recall.status_before_archive = recall.status
        recall.status = "needs_review"
        recall.updated_at = now


async def on_patient_restored(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Reverse :func:`on_patient_archived`: the recalls it parked in
    ``needs_review`` get back the status they had, so they return to the
    call list, the counters and the auto-link (#1573).

    Only recalls carrying ``status_before_archive`` are touched, and only
    while they are still in ``needs_review``; one staff closed, snoozed or
    worked in the meantime keeps its status. A ``contacted_scheduled``
    recall whose appointment was cancelled or missed meanwhile (the link is
    gone) comes back ``pending``.

    Transactional (ADR 0019): it lives or dies with the restore.
    """
    patient_id = _safe_uuid(data.get("patient_id"))
    clinic_id = _safe_uuid(data.get("clinic_id"))
    if not (patient_id and clinic_id):
        return

    result = await db.execute(
        select(Recall).where(
            Recall.clinic_id == clinic_id,
            Recall.patient_id == patient_id,
            Recall.status_before_archive.is_not(None),
        )
    )
    now = datetime.now(UTC)
    for recall in result.scalars().all():
        previous = recall.status_before_archive
        recall.status_before_archive = None
        if recall.status == "needs_review":
            if previous == "contacted_scheduled" and recall.linked_appointment_id is None:
                previous = "pending"
            recall.status = previous
        recall.updated_at = now
    # Flush only: the publisher owns the commit.
    await db.flush()
