"""PatientService — business logic for patient CRUD.

Moved from ``app.modules.clinical.service`` in Fase B.1 chunk 2.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import case, cast, column, func, literal, or_, select, table, union_all
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import EventType, event_bus
from app.core.list_query import (
    parse_sort,
    phone_digits_match,
    phone_search_key,
    search_condition,
)

from .models import Patient
from .names import normalize_person_name

# Public field name → SQL column. Decouples the URL from internal naming
# and prevents callers from sorting by arbitrary columns.
#
# ``last_visit`` is handled out-of-band (see ``list_patients``) because it
# uses consumer-owned tables and ``patients`` is foundational
# (``depends=[]``) — same workaround as ``get_recent_patients``.
_SORT_ALLOW = {
    "last_name": Patient.last_name,
    "first_name": Patient.first_name,
    "created_at": Patient.created_at,
    "updated_at": Patient.updated_at,
}
_SORT_DEFAULT = "last_visit:desc"
_SORT_LAST_VISIT = "last_visit"

# Lightweight references avoid imports from consumer modules. The agenda
# ``appointments`` and odontogram ``treatments`` table names are contracts;
# coordinate renames of either table with this module.
_appointments_t = table(
    "appointments",
    column("id"),
    column("patient_id"),
    column("clinic_id"),
    column("start_time"),
    column("status"),
)


_treatments_t = table(
    "treatments",
    column("id"),
    column("patient_id"),
    column("clinic_id"),
    column("status"),
    column("performed_at"),
    column("deleted_at"),
)


def visit_events(clinic_id: UUID):
    """Eligible visit events, shared by list ordering and the agenda card.

    Future performed timestamps cannot establish a visit yet. Completed
    appointments keep their existing semantics. Notes and planned treatments
    are not visits. In a timestamp tie the card prefers the appointment.
    """
    return union_all(
        select(
            _appointments_t.c.patient_id,
            _appointments_t.c.id.label("event_id"),
            _appointments_t.c.start_time.label("visited_at"),
            literal("appointment").label("source"),
        ).where(
            _appointments_t.c.clinic_id == clinic_id,
            _appointments_t.c.patient_id.is_not(None),
            _appointments_t.c.status == "completed",
        ),
        select(
            _treatments_t.c.patient_id,
            _treatments_t.c.id.label("event_id"),
            _treatments_t.c.performed_at.label("visited_at"),
            literal("treatment").label("source"),
        ).where(
            _treatments_t.c.clinic_id == clinic_id,
            _treatments_t.c.status == "performed",
            _treatments_t.c.performed_at.is_not(None),
            _treatments_t.c.performed_at <= func.now(),
            _treatments_t.c.deleted_at.is_(None),
        ),
    ).subquery()


def last_visits(clinic_id: UUID):
    events = visit_events(clinic_id)
    return (
        select(events.c.patient_id, func.max(events.c.visited_at).label("last_visit"))
        .group_by(events.c.patient_id)
        .subquery()
    )


_NAME_FIELDS = ("first_name", "last_name")

# Fields a free-text search term is matched against. Concatenated
# ``first_name || ' ' || last_name`` is included so a single term can span
# the name boundary (e.g. matching "an Sm" against "Juan Smith").
_SEARCH_FIELDS = (
    Patient.first_name,
    Patient.last_name,
    Patient.phone,
    Patient.email,
    Patient.national_id,
    func.concat(Patient.first_name, " ", Patient.last_name),
)


def _search_condition(search: str | None):
    """Build the WHERE clause for a free-text patient search.

    Every whitespace-separated term must match some field, so "first
    last" and "last first" both find a patient whose name is split over
    two columns. A phone-shaped search also matches the stored phone on
    digits only, whatever its spacing or country prefix (#1373). The rules
    live in ``app.core.list_query.search_condition``, shared with leads.

    The same digits-only match runs over each ``secondary_phones`` number
    (#1652), so a landline the importer moved there still finds the
    patient. It is an ``EXISTS``, one row per patient, so the count and
    the pages stay right.
    """
    clause = search_condition(search, _SEARCH_FIELDS, phone_column=Patient.phone)
    key = phone_search_key(search)
    if clause is None or key is None:
        return clause
    return or_(clause, secondary_phone_match(key))


def secondary_phone_match(key: str):
    """Some ``secondary_phones[*].number`` holds ``key`` on digits only.

    Each number is compared on its own, so digits never run across two
    numbers. A NULL column or a JSON ``null`` (the importer writes
    ``None`` for "no extra numbers") is read as an empty list.
    """
    phones = case(
        (func.jsonb_typeof(Patient.secondary_phones) == "array", Patient.secondary_phones),
        else_=cast(literal("[]"), JSONB),
    )
    item = func.jsonb_array_elements(phones).table_valued(column("value", JSONB)).alias("sp")
    return (
        select(literal(1))
        .select_from(item)
        .where(phone_digits_match(item.c.value["number"].astext, key))
        .exists()
    )


class PatientService:
    """Service for patient CRUD."""

    @staticmethod
    async def get_recent_patients(
        db: AsyncSession,
        clinic_id: UUID,
        limit: int = 8,
    ) -> list[tuple[Patient, datetime | None]]:
        """Patients ordered by their latest completed appointment or performed treatment.

        Each item is ``(patient, last_visit)``, the date the ranking used, so
        the home widget can show it instead of the record's creation date (an
        imported clinic has every ``created_at`` on the same day).
        ``last_visit`` is ``None`` only on the fallback path, when no patient
        has a visit yet and the list falls back to newest first.
        """
        visits = last_visits(clinic_id)
        last_visit_rows = (
            await db.execute(
                select(visits.c.patient_id, visits.c.last_visit)
                .order_by(visits.c.last_visit.desc())
                .limit(limit)
            )
        ).all()

        ordered_ids: list[UUID] = [row.patient_id for row in last_visit_rows]
        visited_at = {row.patient_id: row.last_visit for row in last_visit_rows}

        if not ordered_ids:
            result = await db.execute(
                select(Patient)
                .where(
                    Patient.clinic_id == clinic_id,
                    Patient.status != "archived",
                )
                .order_by(Patient.created_at.desc())
                .limit(limit)
            )
            return [(p, None) for p in result.scalars().all()]

        result = await db.execute(
            select(Patient).where(
                Patient.clinic_id == clinic_id,
                Patient.id.in_(ordered_ids),
                Patient.status != "archived",
            )
        )
        by_id = {p.id: p for p in result.scalars().all()}
        # Preserve the visit-ordered ranking from the raw query.
        return [(by_id[i], visited_at[i]) for i in ordered_ids if i in by_id]

    @staticmethod
    async def list_patients(
        db: AsyncSession,
        clinic_id: UUID,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
        *,
        patient_ids: list[UUID] | None = None,
        city: str | None = None,
        do_not_contact: bool | None = None,
        include_archived: bool = False,
        statuses: list[str] | None = None,
        sort: str | None = None,
    ) -> tuple[list[Patient], int]:
        """List patients with optional search + filters + sort.

        ``patient_ids`` is used by cross-module intersections (e.g.
        "Patients with debt > 0" comes from the payments module). Empty
        list short-circuits to an empty result so callers can pass the
        payments-side result without extra branching.

        ``statuses`` selects exactly those statuses and wins over
        ``include_archived`` (#473). The boolean could only ever say
        "active" or "active and archived", so a caller asking for
        archived patients alone got active ones too. ``include_archived``
        stays for existing callers and for the no-``status`` case.
        """
        page_size = min(max(page_size, 1), 100)
        page = max(page, 1)
        offset = (page - 1) * page_size

        # Empty intersection set → no rows. Don't query.
        if patient_ids is not None and not patient_ids:
            return [], 0

        conditions = [Patient.clinic_id == clinic_id]
        wanted = [value for value in (statuses or []) if value]
        if wanted:
            conditions.append(Patient.status.in_(wanted))
        elif not include_archived:
            conditions.append(Patient.status != "archived")

        if patient_ids:
            conditions.append(Patient.id.in_(patient_ids))

        if city:
            # JSONB ->> 'city' ilike. address may be null.
            conditions.append(Patient.address["city"].astext.icontains(city, autoescape=True))

        if do_not_contact is not None:
            conditions.append(Patient.do_not_contact.is_(do_not_contact))

        search_clause = _search_condition(search)
        if search_clause is not None:
            conditions.append(search_clause)

        total = (await db.execute(select(func.count(Patient.id)).where(*conditions))).scalar() or 0

        sort_raw = (sort or _SORT_DEFAULT).strip()
        sort_field, _, sort_dir = sort_raw.partition(":")
        sort_field = sort_field.strip()
        sort_dir = (sort_dir or "asc").strip().lower()

        if sort_field == _SORT_LAST_VISIT:
            if sort_dir not in ("asc", "desc"):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Invalid sort direction {sort_dir!r}. Use 'asc' or 'desc'.",
                )
            # MAX over the combined eligible events ignores missing sources;
            # an outer join makes patients with neither source NULLS LAST.
            last_visit_sq = last_visits(clinic_id)
            last_visit_col = last_visit_sq.c.last_visit
            order_clause = (
                last_visit_col.desc().nulls_last()
                if sort_dir == "desc"
                else last_visit_col.asc().nulls_last()
            )
            query = (
                select(Patient)
                .outerjoin(last_visit_sq, last_visit_sq.c.patient_id == Patient.id)
                .where(*conditions)
                .order_by(order_clause, Patient.last_name, Patient.first_name, Patient.id)
                .offset(offset)
                .limit(page_size)
            )
        else:
            query = (
                select(Patient)
                .where(*conditions)
                .order_by(
                    parse_sort(sort, _SORT_ALLOW, _SORT_DEFAULT), Patient.first_name, Patient.id
                )
                .offset(offset)
                .limit(page_size)
            )

        result = await db.execute(query)
        return list(result.scalars().all()), total

    @staticmethod
    async def get_patient(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> Patient | None:
        result = await db.execute(
            select(Patient).where(
                Patient.id == patient_id,
                Patient.clinic_id == clinic_id,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create_patient(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict,
        *,
        send_welcome: bool = True,
        created_by: UUID | None = None,
    ) -> Patient:
        """``created_by`` is the acting staff user (None from imports and
        patient-driven paths); the activity journal reads it as the actor."""
        # Every creation path (form, CSV, intake, online booking, lead
        # conversion, agent tools, importers) ends here, so names typed in
        # capitals are tidied once, in one place.
        data = {
            **data,
            **{
                key: normalize_person_name(data[key])
                for key in _NAME_FIELDS
                if isinstance(data.get(key), str)
            },
        }
        patient = Patient(clinic_id=clinic_id, **data)
        db.add(patient)
        await db.flush()

        event_data: dict[str, str | bool | None] = {
            "patient_id": str(patient.id),
            "clinic_id": str(clinic_id),
            "created_by": str(created_by) if created_by else None,
        }
        if not send_welcome:
            event_data["send_welcome"] = False
        await event_bus.publish(EventType.PATIENT_CREATED, event_data, db=db)
        return patient

    @staticmethod
    async def update_patient(
        db: AsyncSession, patient: Patient, data: dict, *, user_id: UUID | None = None
    ) -> Patient:
        """Update an existing patient.

        ``data`` should come from ``model_dump(exclude_unset=True)`` so
        unspecified fields are preserved and explicit ``None`` clears.

        A ``status`` goes through ``archive_patient`` / ``restore_patient``,
        whose events drive the media and imaging cascades. The column is NOT
        NULL, so ``None`` leaves it unchanged.
        """
        fields = {key: value for key, value in data.items() if key != "status"}
        for key in _NAME_FIELDS:
            value = fields.get(key)
            # A change that only alters the case ("Garcia" -> "GARCIA") is a
            # deliberate choice (an acronym, a foreign surname): keep it.
            if isinstance(value, str) and value.casefold() != getattr(patient, key).casefold():
                fields[key] = normalize_person_name(value)
        for key, value in fields.items():
            setattr(patient, key, value)

        await db.flush()

        if fields:
            await event_bus.publish(
                EventType.PATIENT_UPDATED,
                {
                    "patient_id": str(patient.id),
                    "clinic_id": str(patient.clinic_id),
                    "changes": list(fields.keys()),
                },
                db=db,
            )

        new_status = data.get("status")
        if new_status == "archived" and patient.status != "archived":
            await PatientService.archive_patient(db, patient, user_id=user_id)
        elif new_status == "active" and patient.status == "archived":
            await PatientService.restore_patient(db, patient)
        elif new_status == "active" and patient.status != "active":
            # A value stored before the schema enforced the vocabulary.
            patient.status = "active"
            await db.flush()
        return patient

    @staticmethod
    async def archive_patient(
        db: AsyncSession, patient: Patient, *, user_id: UUID | None = None
    ) -> Patient:
        patient.status = "archived"
        await db.flush()

        await event_bus.publish(
            EventType.PATIENT_ARCHIVED,
            {
                "patient_id": str(patient.id),
                "clinic_id": str(patient.clinic_id),
                "user_id": str(user_id) if user_id else None,
            },
            db=db,
        )
        return patient

    @staticmethod
    async def restore_patient(db: AsyncSession, patient: Patient) -> Patient:
        """Restore a soft-archived patient. No-op when already active.

        Publishes ``patient.restored`` (transactional) so the media
        cascade reverses and consumers refresh off a dedicated contract.
        """
        if patient.status != "archived":
            return patient
        patient.status = "active"
        await db.flush()

        await event_bus.publish(
            EventType.PATIENT_RESTORED,
            {
                "patient_id": str(patient.id),
                "clinic_id": str(patient.clinic_id),
            },
            db=db,
        )
        return patient
