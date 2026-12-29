"""AppointmentService — business logic for scheduling.

Moved from ``app.modules.clinical.service`` in Fase B.2 chunk 1.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.models import ClinicMembership
from app.core.events import EventType, event_bus
from app.modules.catalog.models import TreatmentCatalogItem  # noqa: F401
from app.modules.patients.models import Patient

from .locks import lock_clinic
from .models import (
    Appointment,
    AppointmentCabinetEvent,
    AppointmentStatusEvent,
    Cabinet,
)
from .planned_work import planned_work_registry
from .tz import as_utc, get_clinic_tz

# Canonical state machine. Mirrored in the frontend composable
# ``useAppointmentStatus.ts`` and kept in sync via a parity test
# (``tests/test_state_machine_parity.py``). Terminal states map to the
# empty set.
VALID_TRANSITIONS: dict[str, set[str]] = {
    "scheduled": {"confirmed", "checked_in", "cancelled", "no_show"},
    "confirmed": {"checked_in", "cancelled", "no_show"},
    "checked_in": {"in_treatment", "cancelled"},
    "in_treatment": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
    "no_show": set(),
}


_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _plain_excerpt(text: str, limit: int = 200) -> str:
    """Strip HTML + collapse whitespace for event/timeline payload excerpts."""
    stripped = _HTML_TAG_RE.sub(" ", text or "")
    collapsed = _WS_RE.sub(" ", stripped).strip()
    return collapsed[:limit]


def _treatments_loader_options() -> list:
    """Complete loader options for ``Appointment.treatments`` from the
    planned-work provider — the relationship itself is installed by the
    provider's module (#337), so both the attribute and its eager-load
    graph live on the owning side. Empty when no provider is registered
    (the attribute then doesn't exist and must not be referenced)."""
    provider = planned_work_registry.get()
    return provider.appointment_loader_options() if provider else []


class InvalidTransitionError(ValueError):
    """Raised when a requested status transition is not allowed."""


class AlreadyInStateError(ValueError):
    """Raised when a transition targets the appointment's current state."""


class InvalidTimeRangeError(ValueError):
    """Raised when an appointment would not end strictly after it starts (#1242)."""


class PatientNotFoundError(ValueError):
    """Raised when the patient is archived or not a patient of this clinic."""

    def __init__(self) -> None:
        super().__init__("Patient not found")


class InvalidProfessionalError(ValueError):
    """Raised when the user is not a professional of this clinic."""

    def __init__(self) -> None:
        super().__init__("Invalid professional: must be a dentist or hygienist in this clinic")


def _check_time_range(start: datetime, end: datetime) -> None:
    """Reject a zero-length or inverted appointment (#1242)."""
    if end <= start:
        raise InvalidTimeRangeError("end_time must be after start_time")


class CabinetRequiredError(ValueError):
    """Raised when moving to ``in_treatment`` without a cabinet assigned."""


#: Check-in window around ``start_time`` (ADR 0037, closes the #464
#: missing date guard). Accepts from two hours before start until one
#: hour after end, compared in UTC (instants need no timezone).
CHECKIN_WINDOW_BEFORE_MINUTES = 120
CHECKIN_WINDOW_AFTER_MINUTES = 60


class CheckinWindowError(ValueError):
    """Raised when a check-in falls outside the start_time window.

    Carries a machine-stable ``code`` (``"too_early"`` /
    ``"window_closed"``) plus the appointment start rendered in the
    clinic wall-clock, so the public page can message precisely
    without doing timezone math client-side.
    """

    def __init__(self, code: str, local_start: str) -> None:
        super().__init__(code)
        self.code = code
        self.local_start = local_start


class CabinetService:
    """CRUD for clinic cabinets."""

    @staticmethod
    async def list_cabinets(db: AsyncSession, clinic_id: UUID) -> list[Cabinet]:
        result = await db.execute(
            select(Cabinet)
            .where(Cabinet.clinic_id == clinic_id)
            .order_by(Cabinet.display_order, Cabinet.name)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_cabinet(db: AsyncSession, clinic_id: UUID, cabinet_id: UUID) -> Cabinet | None:
        result = await db.execute(
            select(Cabinet).where(Cabinet.id == cabinet_id, Cabinet.clinic_id == clinic_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_name(db: AsyncSession, clinic_id: UUID, name: str) -> Cabinet | None:
        result = await db.execute(
            select(Cabinet).where(Cabinet.clinic_id == clinic_id, Cabinet.name == name)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create_cabinet(db: AsyncSession, clinic_id: UUID, data: dict) -> Cabinet:
        if data.get("display_order") is None:
            # Append at the end.
            max_order = (
                await db.execute(
                    select(func.coalesce(func.max(Cabinet.display_order), -1)).where(
                        Cabinet.clinic_id == clinic_id
                    )
                )
            ).scalar_one()
            data["display_order"] = int(max_order) + 1
        if data.get("is_active") is None:
            data["is_active"] = True

        cabinet = Cabinet(clinic_id=clinic_id, **data)
        db.add(cabinet)
        await db.flush()
        await db.refresh(cabinet)
        return cabinet

    @staticmethod
    async def update_cabinet(db: AsyncSession, cabinet: Cabinet, data: dict) -> Cabinet:
        old_name = cabinet.name
        for key, value in data.items():
            if value is not None:
                setattr(cabinet, key, value)
        await db.flush()

        # Keep the denormalized appointments.cabinet string in sync.
        if "name" in data and data["name"] != old_name:
            from sqlalchemy import update as sql_update

            await db.execute(
                sql_update(Appointment)
                .where(
                    Appointment.clinic_id == cabinet.clinic_id,
                    Appointment.cabinet_id == cabinet.id,
                )
                .values(cabinet=cabinet.name)
            )

        return cabinet

    @staticmethod
    async def has_history(db: AsyncSession, cabinet: Cabinet) -> bool:
        """Whether any appointment or cabinet event still references the cabinet."""
        for stmt in (
            select(Appointment.id).where(Appointment.cabinet_id == cabinet.id),
            select(AppointmentCabinetEvent.id).where(
                or_(
                    AppointmentCabinetEvent.from_cabinet_id == cabinet.id,
                    AppointmentCabinetEvent.to_cabinet_id == cabinet.id,
                )
            ),
        ):
            if (await db.execute(stmt.limit(1))).first() is not None:
                return True
        return False

    @staticmethod
    async def delete_cabinet(db: AsyncSession, cabinet: Cabinet) -> None:
        await db.delete(cabinet)
        await db.flush()


class AppointmentService:
    """Service for appointment operations."""

    @staticmethod
    async def list_appointments(
        db: AsyncSession,
        clinic_id: UUID,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        cabinet: str | None = None,
        professional_id: UUID | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 100,
        *,
        patient_id: UUID | None = None,
        order: str = "asc",
    ) -> tuple[list[Appointment], int]:
        """List appointments with filters.

        Naive ``start_date``/``end_date`` are clinic-local (issue #161).
        ``order`` sorts by ``start_time`` (``asc`` default, ``desc`` for
        most-recent-first consumers).
        """
        if (start_date and start_date.tzinfo is None) or (end_date and end_date.tzinfo is None):
            tz = await get_clinic_tz(db, clinic_id)
            if start_date and start_date.tzinfo is None:
                start_date = start_date.replace(tzinfo=tz)
            if end_date and end_date.tzinfo is None:
                end_date = end_date.replace(tzinfo=tz)

        page_size = min(max(page_size, 1), 500)
        page = max(page, 1)
        offset = (page - 1) * page_size

        query = (
            select(Appointment)
            .options(
                selectinload(Appointment.patient),
                selectinload(Appointment.professional),
                # The whole treatments graph (relationship + planned-item
                # chain + catalog item) comes from the provider (#309/#337).
                *_treatments_loader_options(),
            )
            .where(Appointment.clinic_id == clinic_id)
        )

        if start_date:
            query = query.where(Appointment.start_time >= start_date)
        if end_date:
            query = query.where(Appointment.start_time <= end_date)
        if cabinet:
            query = query.where(Appointment.cabinet == cabinet)
        if professional_id:
            query = query.where(Appointment.professional_id == professional_id)
        if patient_id:
            query = query.where(Appointment.patient_id == patient_id)
        if status:
            query = query.where(Appointment.status == status)

        count_filters = [Appointment.clinic_id == clinic_id]
        if start_date:
            count_filters.append(Appointment.start_time >= start_date)
        if end_date:
            count_filters.append(Appointment.start_time <= end_date)
        if cabinet:
            count_filters.append(Appointment.cabinet == cabinet)
        if professional_id:
            count_filters.append(Appointment.professional_id == professional_id)
        if patient_id:
            count_filters.append(Appointment.patient_id == patient_id)
        if status:
            count_filters.append(Appointment.status == status)
        total = (
            await db.execute(select(func.count(Appointment.id)).where(*count_filters))
        ).scalar() or 0

        query = query.order_by(
            Appointment.start_time.desc() if order == "desc" else Appointment.start_time,
            Appointment.id,
        )
        query = query.offset(offset).limit(page_size)
        result = await db.execute(query)
        return list(result.scalars().all()), total

    @staticmethod
    async def list_professional_appointment_days(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        start: date,
        end: date,
        clinic_tz: ZoneInfo,
        professional_id: UUID | None = None,
    ) -> list[tuple[UUID, date, int]]:
        """Count non-cancelled appointments by professional and local start day."""
        local_date = cast(func.timezone(clinic_tz.key, Appointment.start_time), Date)
        query = select(Appointment.professional_id, local_date, func.count()).where(
            Appointment.clinic_id == clinic_id,
            Appointment.status != "cancelled",
            Appointment.start_time >= datetime.combine(start, time.min, tzinfo=clinic_tz),
            Appointment.start_time <= datetime.combine(end, time.max, tzinfo=clinic_tz),
        )
        if professional_id is not None:
            query = query.where(Appointment.professional_id == professional_id)

        result = await db.execute(
            query.group_by(local_date, Appointment.professional_id).order_by(
                local_date, Appointment.professional_id
            )
        )
        return [(professional, day, count) for professional, day, count in result]

    @staticmethod
    async def list_status_events(
        db: AsyncSession, clinic_id: UUID, appointment_id: UUID
    ) -> list[AppointmentStatusEvent]:
        """Return the full audit trail for an appointment in chronological
        order. ``clinic_id`` is enforced here so the history endpoint stays
        multi-tenant safe.
        """
        result = await db.execute(
            select(AppointmentStatusEvent)
            .options(selectinload(AppointmentStatusEvent.actor))
            .where(
                AppointmentStatusEvent.appointment_id == appointment_id,
                AppointmentStatusEvent.clinic_id == clinic_id,
            )
            .order_by(AppointmentStatusEvent.changed_at)
        )
        return list(result.scalars().all())

    @staticmethod
    async def list_cabinet_events(
        db: AsyncSession, clinic_id: UUID, appointment_id: UUID
    ) -> list[AppointmentCabinetEvent]:
        """Return the cabinet assignment history for an appointment
        (chronological, multi-tenant-safe)."""
        result = await db.execute(
            select(AppointmentCabinetEvent)
            .options(
                selectinload(AppointmentCabinetEvent.actor),
                selectinload(AppointmentCabinetEvent.from_cabinet),
                selectinload(AppointmentCabinetEvent.to_cabinet),
            )
            .where(
                AppointmentCabinetEvent.appointment_id == appointment_id,
                AppointmentCabinetEvent.clinic_id == clinic_id,
            )
            .order_by(AppointmentCabinetEvent.changed_at)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_appointment(
        db: AsyncSession, clinic_id: UUID, appointment_id: UUID
    ) -> Appointment | None:
        result = await db.execute(
            select(Appointment)
            .options(
                selectinload(Appointment.patient),
                selectinload(Appointment.professional),
                # The whole treatments graph (relationship + planned-item
                # chain + catalog item) comes from the provider (#309/#337).
                *_treatments_loader_options(),
            )
            .where(
                Appointment.id == appointment_id,
                Appointment.clinic_id == clinic_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def validate_patient_access(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> bool:
        result = await db.execute(
            select(Patient.id).where(
                Patient.id == patient_id,
                Patient.clinic_id == clinic_id,
                Patient.status != "archived",
            )
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def validate_professional_access(
        db: AsyncSession, clinic_id: UUID, professional_id: UUID
    ) -> bool:
        result = await db.execute(
            select(ClinicMembership.id)
            .where(
                ClinicMembership.user_id == professional_id,
                ClinicMembership.clinic_id == clinic_id,
                ClinicMembership.is_professional.is_(True),
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def _validate_people(db: AsyncSession, clinic_id: UUID, data: dict) -> None:
        """Check the patient and professional named in ``data``, when present."""
        patient_id = data.get("patient_id")
        if patient_id and not await AppointmentService.validate_patient_access(
            db, clinic_id, patient_id
        ):
            raise PatientNotFoundError
        professional_id = data.get("professional_id")
        if professional_id and not await AppointmentService.validate_professional_access(
            db, clinic_id, professional_id
        ):
            raise InvalidProfessionalError

    @staticmethod
    async def validate_planned_items(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        planned_item_ids: list[UUID],
    ) -> None:
        """Validate planned treatment items for appointment.

        Raises ValueError with details if validation fails.
        """
        if not planned_item_ids:
            return

        provider = planned_work_registry.get()
        if provider is None:
            # treatment_plan is non-removable, so this only happens in a
            # process that never registered modules — refuse rather than
            # book against unvalidated planned work.
            raise ValueError("Planned-work provider not available")

        errors = await provider.validate_bookable_items(db, clinic_id, patient_id, planned_item_ids)
        if errors:
            raise ValueError("; ".join(errors))

    @staticmethod
    async def _resolve_cabinet(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict,
        current_cabinet_id: UUID | None = None,
        allow_inactive: bool = False,
    ) -> None:
        """Ensure ``data`` ends up with matching ``cabinet_id`` + ``cabinet``.

        Accepts either ``cabinet_id`` or the ``cabinet`` name; if neither
        is provided, leaves both as ``None`` — cabinet assignment is now
        deferred-by-design (issue #51). Raises ``ValueError`` when a
        non-null reference can't be resolved, or when it names an inactive
        cabinet other than ``current_cabinet_id`` (the one an edited
        appointment already sits in, which may stay there). ``allow_inactive``
        skips the inactive check entirely (historical imports only).
        """
        cabinet_id = data.get("cabinet_id")
        cabinet_name = data.get("cabinet")

        cab: Cabinet | None = None
        if cabinet_id:
            cab = await CabinetService.get_cabinet(db, clinic_id, cabinet_id)
            if cab is None:
                raise ValueError(f"Cabinet not found: {cabinet_id}")
        elif cabinet_name:
            cab = await CabinetService.get_by_name(db, clinic_id, cabinet_name)
            if cab is None:
                raise ValueError(f"Cabinet not found: {cabinet_name}")

        if (
            cab is not None
            and not cab.is_active
            and not allow_inactive
            and cab.id != current_cabinet_id
        ):
            raise ValueError(f"Cabinet is inactive: {cab.name}")

        if cab is not None:
            data["cabinet_id"] = cab.id
            data["cabinet"] = cab.name
        else:
            # Deferred assignment — the appointment exists without a chair.
            data["cabinet_id"] = None
            data["cabinet"] = None

    @staticmethod
    async def _normalize_times(db: AsyncSession, clinic_id: UUID, data: dict) -> None:
        """Normalize ``start_time``/``end_time`` in ``data`` to UTC instants.

        Naive values are interpreted as clinic-local wall-clock (issue
        #161); aware values keep their instant. No-op when neither field
        is present (e.g. partial updates).
        """
        keys = [k for k in ("start_time", "end_time") if isinstance(data.get(k), datetime)]
        if not keys:
            return
        tz = await get_clinic_tz(db, clinic_id)
        for key in keys:
            data[key] = as_utc(data[key], tz)

    @staticmethod
    async def create_appointment(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict,
        created_by: UUID | None = None,
        historical_import: bool = False,
        send_patient_notification: bool = True,
    ) -> Appointment:
        """Create an appointment. Raises IntegrityError on slot conflict.

        Raises ``PatientNotFoundError`` / ``InvalidProfessionalError`` when
        either is not of this clinic, so every caller gets the check.

        ``historical_import`` lets an import keep past appointments of
        patients now archived, staff who no longer practise and cabinets now
        inactive (#1237); it skips the people check, so the importer resolves
        both ids within the clinic. Every live booking path leaves it ``False``.

        Records the synthetic initial status event (``from_status=None``,
        ``to_status=<status>``) so downstream analytics can always count on
        the history being complete from first principles.
        """
        await lock_clinic(db, clinic_id)
        planned_item_ids = data.pop("planned_item_ids", None)
        recall_id = data.pop("recall_id", None)

        if not historical_import:
            await AppointmentService._validate_people(db, clinic_id, data)

        await AppointmentService._normalize_times(db, clinic_id, data)
        if data.get("start_time") is not None and data.get("end_time") is not None:
            _check_time_range(data["start_time"], data["end_time"])

        await AppointmentService._resolve_cabinet(
            db, clinic_id, data, allow_inactive=historical_import
        )

        if planned_item_ids and data.get("patient_id"):
            await AppointmentService.validate_planned_items(
                db, clinic_id, data["patient_id"], planned_item_ids
            )

        now = datetime.now(UTC)
        data.setdefault("current_status_since", now)

        # If the caller pre-assigned a cabinet (the happy path when the
        # chair is known up-front), stamp the denormalized audit columns so
        # the UI doesn't need to join the event table.
        if data.get("cabinet_id") is not None:
            data.setdefault("cabinet_assigned_at", now)
            data.setdefault("cabinet_assigned_by", created_by)

        appointment = Appointment(clinic_id=clinic_id, **data)
        db.add(appointment)

        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise

        db.add(
            AppointmentStatusEvent(
                clinic_id=clinic_id,
                appointment_id=appointment.id,
                from_status=None,
                to_status=appointment.status,
                changed_at=appointment.current_status_since,
                changed_by=created_by,
            )
        )

        # Seed the cabinet audit trail for pre-assigned appointments —
        # deferred ones get their first event when the receptionist drops
        # the card on a cabinet in the kanban.
        if appointment.cabinet_id is not None:
            db.add(
                AppointmentCabinetEvent(
                    clinic_id=clinic_id,
                    appointment_id=appointment.id,
                    from_cabinet_id=None,
                    to_cabinet_id=appointment.cabinet_id,
                    changed_at=now,
                    changed_by=created_by,
                )
            )

        if planned_item_ids:
            provider = planned_work_registry.get()
            if provider:
                await provider.attach_planned_items(db, appointment.id, planned_item_ids)

        await event_bus.publish(
            EventType.APPOINTMENT_SCHEDULED,
            {
                "appointment_id": str(appointment.id),
                "clinic_id": str(appointment.clinic_id),
                "patient_id": str(appointment.patient_id) if appointment.patient_id else None,
                "professional_id": str(appointment.professional_id),
                "start_time": appointment.start_time.isoformat(),
                "end_time": appointment.end_time.isoformat(),
                "treatment_type": appointment.treatment_type,
                "cabinet": appointment.cabinet,
                "created_by": str(created_by) if created_by else None,
                **({"recall_id": str(recall_id)} if recall_id else {}),
                **({"send_patient_notification": False} if not send_patient_notification else {}),
            },
            db=db,
        )

        await db.refresh(appointment, ["patient", "professional", "treatments"])
        for treatment in appointment.treatments:
            await db.refresh(treatment, ["planned_item", "catalog_item"])
            if treatment.planned_item:
                await db.refresh(treatment.planned_item, ["treatment", "treatment_plan"])
                if treatment.planned_item.treatment:
                    await db.refresh(treatment.planned_item.treatment, ["teeth", "catalog_item"])

        return appointment

    @staticmethod
    async def update_appointment(
        db: AsyncSession,
        appointment: Appointment,
        data: dict,
        changed_by: UUID | None = None,
    ) -> Appointment:
        """Update an appointment.

        When ``data`` carries a ``status`` field, the status change is funneled
        through :meth:`transition` so the audit trail, ``current_status_since``
        and the bus events stay consistent with every other path that mutates
        status.
        """
        await lock_clinic(db, appointment.clinic_id)
        # The caller may have loaded the appointment before we waited.
        await db.refresh(appointment)
        await AppointmentService._validate_people(db, appointment.clinic_id, data)
        requested_status = data.pop("status", None)

        planned_item_ids = data.pop("planned_item_ids", None)

        await AppointmentService._normalize_times(db, appointment.clinic_id, data)
        # Check the merged range: a payload may carry only one of the two
        # times (#1242). Untouched times skip the check, so a legacy bad row
        # can still be edited.
        new_start, new_end = data.get("start_time"), data.get("end_time")
        if new_start is not None or new_end is not None:
            _check_time_range(new_start or appointment.start_time, new_end or appointment.end_time)

        # Cabinet changes go through assign_cabinet() so the audit trail
        # + bus event fire. Pop the fields here and apply after the core
        # update has flushed. A null explicit in data means "unassign" —
        # the service distinguishes that from "field not present" via
        # sentinel below.
        _cabinet_unset = object()
        requested_cabinet_id = data.pop("cabinet_id", _cabinet_unset)
        requested_cabinet_name = data.pop("cabinet", _cabinet_unset)
        cabinet_change_requested = not (
            requested_cabinet_id is _cabinet_unset and requested_cabinet_name is _cabinet_unset
        )
        resolved_cabinet_id: UUID | None = None
        if cabinet_change_requested:
            tmp: dict = {
                "cabinet_id": (
                    None if requested_cabinet_id is _cabinet_unset else requested_cabinet_id
                ),
                "cabinet": (
                    None if requested_cabinet_name is _cabinet_unset else requested_cabinet_name
                ),
            }
            await AppointmentService._resolve_cabinet(
                db, appointment.clinic_id, tmp, current_cabinet_id=appointment.cabinet_id
            )
            resolved_cabinet_id = tmp["cabinet_id"]

        if planned_item_ids:
            planned_item_ids = list(dict.fromkeys(planned_item_ids))
            patient_id = data.get("patient_id") or appointment.patient_id
            if patient_id:
                to_validate = planned_item_ids
                if patient_id == appointment.patient_id:
                    # The modal resends every link on save. Only a new one is
                    # a booking: an item completed since it was booked may
                    # stay (#1017).
                    await db.refresh(appointment, ["treatments"])
                    linked = {t.planned_treatment_item_id for t in appointment.treatments}
                    to_validate = [i for i in planned_item_ids if i not in linked]
                await AppointmentService.validate_planned_items(
                    db, appointment.clinic_id, patient_id, to_validate
                )

        for key, value in data.items():
            if value is not None:
                setattr(appointment, key, value)

        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise

        if planned_item_ids is not None:
            # Sync, don't re-create: a link row holds the visit note and the
            # completed flag (#1017).
            position = {item_id: i for i, item_id in enumerate(planned_item_ids)}
            await db.refresh(appointment, ["treatments"])
            kept = set()
            for existing in list(appointment.treatments):
                if existing.planned_treatment_item_id in position:
                    kept.add(existing.planned_treatment_item_id)
                else:
                    await db.delete(existing)
            await db.flush()

            added = [i for i in planned_item_ids if i not in kept]
            provider = planned_work_registry.get()
            if provider and added:
                await provider.attach_planned_items(db, appointment.id, added)

            await db.refresh(appointment, ["treatments"])
            for link in appointment.treatments:
                link.display_order = position.get(
                    link.planned_treatment_item_id, link.display_order
                )
            await db.flush()
            await db.refresh(appointment, ["treatments"])
            for treatment in appointment.treatments:
                await db.refresh(treatment, ["planned_item", "catalog_item"])
                if treatment.planned_item:
                    await db.refresh(treatment.planned_item, ["treatment", "treatment_plan"])
                    if treatment.planned_item.treatment:
                        await db.refresh(
                            treatment.planned_item.treatment, ["teeth", "catalog_item"]
                        )

        if cabinet_change_requested and resolved_cabinet_id != appointment.cabinet_id:
            await AppointmentService.assign_cabinet(
                db, appointment, resolved_cabinet_id, changed_by=changed_by
            )

        if requested_status is not None and requested_status != appointment.status:
            await AppointmentService.transition(
                db, appointment, requested_status, changed_by=changed_by
            )
        else:
            await event_bus.publish(
                EventType.APPOINTMENT_UPDATED,
                {
                    "appointment_id": str(appointment.id),
                    "clinic_id": str(appointment.clinic_id),
                    "patient_id": (str(appointment.patient_id) if appointment.patient_id else None),
                },
            )

        return appointment

    @staticmethod
    async def cancel_appointment(
        db: AsyncSession,
        appointment: Appointment,
        changed_by: UUID | None = None,
    ) -> Appointment:
        """Cancel an appointment (delegates to :meth:`transition`)."""
        if appointment.status == "cancelled":
            return appointment
        try:
            return await AppointmentService.transition(
                db, appointment, "cancelled", changed_by=changed_by
            )
        except AlreadyInStateError:
            # Cancelled by a concurrent request while this one waited.
            return appointment
        except InvalidTransitionError:
            # Terminal states (completed / no_show) are not cancellable by
            # contract — surface a 400 at the router layer.
            raise

    @staticmethod
    async def transition(
        db: AsyncSession,
        appointment: Appointment,
        to_status: str,
        changed_by: UUID | None = None,
        note: str | None = None,
    ) -> Appointment:
        """Transition an appointment to ``to_status``.

        - Validates against :data:`VALID_TRANSITIONS`.
        - Appends a row to ``appointment_status_events``.
        - Updates ``appointment.status`` and ``current_status_since``.
        - Publishes the specific bus event (completed / cancelled / no_show)
          so existing subscribers keep working. The generic
          ``APPOINTMENT_STATUS_CHANGED`` event is wired in chunk 2.

        Raises :class:`AlreadyInStateError` if ``to_status`` equals the
        current status, and :class:`InvalidTransitionError` otherwise.

        The row is locked and its status re-read first: the caller loaded it
        without a lock, so two requests at once (a double click, kiosk and
        reception) both passed the check and wrote two status events (#774).
        """
        await db.refresh(appointment, attribute_names=["status"], with_for_update=True)
        from_status = appointment.status

        if to_status == from_status:
            raise AlreadyInStateError(f"Appointment is already in status '{to_status}'")
        allowed = VALID_TRANSITIONS.get(from_status, set())
        if to_status not in allowed:
            raise InvalidTransitionError(f"Cannot transition from '{from_status}' to '{to_status}'")

        # Operational rule: a patient can't be "in treatment" without a
        # chair. The kanban UI forces the user to drop the card on a
        # specific cabinet box — if they somehow call the API directly
        # without one, fail loudly with a dedicated exception so the
        # frontend toast reads "Assign a cabinet first".
        if to_status == "in_treatment" and appointment.cabinet_id is None:
            raise CabinetRequiredError("A cabinet must be assigned before moving to 'in_treatment'")

        now = datetime.now(UTC)
        event = AppointmentStatusEvent(
            clinic_id=appointment.clinic_id,
            appointment_id=appointment.id,
            from_status=from_status,
            to_status=to_status,
            changed_at=now,
            changed_by=changed_by,
            note=note,
        )
        db.add(event)

        appointment.status = to_status
        appointment.current_status_since = now
        await db.flush()

        payload = {
            "appointment_id": str(appointment.id),
            "clinic_id": str(appointment.clinic_id),
            "patient_id": (str(appointment.patient_id) if appointment.patient_id else None),
            "professional_id": str(appointment.professional_id),
            "treatment_type": appointment.treatment_type,
            "cabinet": appointment.cabinet,
            "start_time": appointment.start_time.isoformat(),
            "end_time": appointment.end_time.isoformat(),
            "from_status": from_status,
            "to_status": to_status,
            "changed_at": now.isoformat(),
            "changed_by": str(changed_by) if changed_by else None,
            "note": note,
        }

        # Always publish the generic transition event — the recommended
        # subscription for new consumers.
        await event_bus.publish(EventType.APPOINTMENT_STATUS_CHANGED, payload)

        # Specific events are kept for backward compatibility with existing
        # subscribers (patient_timeline, billing hooks, etc.).
        specific = {
            "confirmed": EventType.APPOINTMENT_CONFIRMED,
            "checked_in": EventType.APPOINTMENT_CHECKED_IN,
            "in_treatment": EventType.APPOINTMENT_IN_TREATMENT,
            "completed": EventType.APPOINTMENT_COMPLETED,
            "cancelled": EventType.APPOINTMENT_CANCELLED,
            "no_show": EventType.APPOINTMENT_NO_SHOW,
        }.get(to_status)
        if specific is not None:
            await event_bus.publish(specific, payload, db=db)

        return appointment

    @staticmethod
    async def public_checkin(
        db: AsyncSession, appointment_id: UUID, clinic_id: UUID
    ) -> Appointment:
        """Consume a check-in token: resolve, window-check, transition, attribute.

        Keeps the resolve → transition → commit sequence in the service
        layer (routers stay thin). Fetches the appointment row lean — the
        public response only needs id/status, so the patient/professional
        graph is not eager-loaded here. Already-checked-in is idempotent
        (no error); unknown id raises KeyError; outside the
        start_time window raises CheckinWindowError (ADR 0037 closes the
        #464 missing date guard: check-in is only accepted from two
        hours before start until one hour after end, clinic wall-clock).
        """
        row = (
            await db.execute(
                select(Appointment).where(
                    Appointment.id == appointment_id,
                    Appointment.clinic_id == clinic_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise KeyError("Appointment not found")
        tz = await get_clinic_tz(db, clinic_id)
        now_utc = datetime.now(UTC)
        opens_at = row.start_time - timedelta(minutes=CHECKIN_WINDOW_BEFORE_MINUTES)
        closes_at = row.end_time + timedelta(minutes=CHECKIN_WINDOW_AFTER_MINUTES)
        if not (opens_at <= now_utc <= closes_at):
            local_start = row.start_time.astimezone(tz).strftime("%H:%M")
            code = "too_early" if now_utc < opens_at else "window_closed"
            raise CheckinWindowError(code, local_start)
        try:
            await AppointmentService.transition(db, row, "checked_in", note="kiosk-checkin")
        except AlreadyInStateError:
            pass
        return row

    @staticmethod
    async def assign_cabinet(
        db: AsyncSession,
        appointment: Appointment,
        cabinet_id: UUID | None,
        changed_by: UUID | None = None,
        note: str | None = None,
    ) -> Appointment:
        """Assign, reassign, or unassign (``cabinet_id=None``) a cabinet.

        - Resolves the target cabinet (validates it exists and belongs to
          the clinic). Detects slot conflicts with other non-cancelled
          appointments and raises ``IntegrityError`` via DB constraint.
        - Inserts an ``AppointmentCabinetEvent`` row.
        - Updates the denormalized audit columns on ``Appointment``.
        - Publishes ``APPOINTMENT_CABINET_CHANGED`` on the bus.

        Early-returns without touching anything if the target equals the
        current cabinet — a no-op from the operational perspective.
        """
        await lock_clinic(db, appointment.clinic_id)
        await db.refresh(appointment)
        from_cabinet_id = appointment.cabinet_id
        if cabinet_id == from_cabinet_id:
            return appointment

        target_cabinet: Cabinet | None = None
        if cabinet_id is not None:
            target_cabinet = await CabinetService.get_cabinet(db, appointment.clinic_id, cabinet_id)
            if target_cabinet is None:
                raise ValueError(f"Cabinet not found: {cabinet_id}")
            if not target_cabinet.is_active:
                raise ValueError(f"Cabinet is inactive: {target_cabinet.name}")

        now = datetime.now(UTC)
        db.add(
            AppointmentCabinetEvent(
                clinic_id=appointment.clinic_id,
                appointment_id=appointment.id,
                from_cabinet_id=from_cabinet_id,
                to_cabinet_id=cabinet_id,
                changed_at=now,
                changed_by=changed_by,
                note=note,
            )
        )

        appointment.cabinet_id = cabinet_id
        appointment.cabinet = target_cabinet.name if target_cabinet else None
        appointment.cabinet_assigned_at = now if cabinet_id is not None else None
        appointment.cabinet_assigned_by = changed_by if cabinet_id is not None else None

        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise

        await event_bus.publish(
            EventType.APPOINTMENT_CABINET_CHANGED,
            {
                "appointment_id": str(appointment.id),
                "clinic_id": str(appointment.clinic_id),
                "patient_id": (str(appointment.patient_id) if appointment.patient_id else None),
                "professional_id": str(appointment.professional_id),
                "from_cabinet_id": (str(from_cabinet_id) if from_cabinet_id else None),
                "to_cabinet_id": str(cabinet_id) if cabinet_id else None,
                "changed_at": now.isoformat(),
                "changed_by": str(changed_by) if changed_by else None,
                "note": note,
            },
        )

        return appointment

    # ------------------------------------------------------------------
    # Visit-level clinical note (AppointmentTreatment.notes)
    # ------------------------------------------------------------------

    @staticmethod
    async def update_appointment_treatment_note(
        db: AsyncSession,
        clinic_id: UUID,
        appointment_treatment_id: UUID,
        user_id: UUID,
        *,
        notes: str | None = None,
        completed_in_appointment: bool | None = None,
    ) -> object | None:
        """Update visit-level clinical note on an appointment-treatment row.

        The row type is treatment_plan-owned (#337); agenda handles it
        duck-typed through the planned-work provider.

        Publishes ``AGENDA_VISIT_NOTE_UPDATED`` so ``patient_timeline`` and
        other subscribers can record the change without importing agenda.
        """
        provider = planned_work_registry.get()
        row = (
            await provider.visit_note_row(db, clinic_id, appointment_treatment_id)
            if provider
            else None
        )
        if row is None:
            return None
        apt_treatment, appointment = row

        changed = False
        if notes is not None:
            apt_treatment.notes = notes
            changed = True
        if completed_in_appointment is not None:
            apt_treatment.completed_in_appointment = completed_in_appointment
            changed = True
        if not changed:
            return apt_treatment

        await db.flush()

        if notes is not None:
            excerpt = _plain_excerpt(notes)
            await event_bus.publish(
                EventType.AGENDA_VISIT_NOTE_UPDATED,
                {
                    "clinic_id": str(clinic_id),
                    "patient_id": str(appointment.patient_id) if appointment.patient_id else None,
                    "appointment_id": str(appointment.id),
                    "appointment_treatment_id": str(apt_treatment.id),
                    "plan_item_id": str(apt_treatment.planned_treatment_item_id)
                    if apt_treatment.planned_treatment_item_id
                    else None,
                    "user_id": str(user_id),
                    "body_excerpt": excerpt,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )

        return apt_treatment
