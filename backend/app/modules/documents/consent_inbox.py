"""The consents inbox: what is missing, pending, signed and revoked.

One definition for the list, the four counters and the menu badge. This is the
only file that reads other modules' data (``agenda`` appointments and the
``catalog``), so it can be moved to another module or turned into an optional
integration without touching the rest of ``documents`` (issue #1851).

States
------
``signed``   a ``sign`` evidence row and no ``revoke`` row.
``revoked``  a ``revoke`` evidence row.
``pending``  an unsigned, non-archived consent (any purpose).
``missing``  a non-cancelled appointment of a patient whose treatment calls for
             an active template that the patient has neither signed (and not
             revoked) nor has as a pending draft. One row per (appointment,
             template).

Which treatment an appointment is for
-------------------------------------
Two sources, both inside the clinic: the catalog items attached to the
appointment (``appointment_treatments.catalog_item_id``, the table is created by
``agenda``) and the free text ``Appointment.treatment_type`` (a legacy
``String(100)``), matched against catalog names and codes after normalising case,
accents and spaces. An appointment with no recognised treatment yields no row.
"""

from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import User
from app.core.text_search import fold_contains
from app.core.utils.dates import clinic_day_range, clinic_today, clinic_zone
from app.modules.agenda.models import Appointment
from app.modules.catalog.models import TreatmentCatalogItem
from app.modules.patients.models import Patient
from app.modules.treatment_plan.models import AppointmentTreatment

from .consent_links import catalog_item_name
from .consent_variables import age_and_minor
from .exceptions import ConsentValidationError
from .models import (
    ConsentEvidence,
    ConsentSigningLink,
    ConsentTemplate,
    ConsentTemplateTreatment,
    DocumentStatus,
    GeneratedDocument,
)

InboxStatus = Literal["missing", "pending", "signed", "revoked"]
STATUSES: tuple[InboxStatus, ...] = ("missing", "pending", "signed", "revoked")

MISSING_DEFAULT_DAYS = 7
DONE_DEFAULT_DAYS = 30
MAX_RANGE_DAYS = 366


def normalize(text: str | None) -> str:
    """Lower case, no accents, single spaces: how treatment names are compared."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime  # exclusive
    date_from: date
    date_to: date


def resolve_period(
    zone,
    today: date,
    date_from: date | None,
    date_to: date | None,
    *,
    default_back: int = 0,
    default_forward: int = 0,
) -> Period:
    """Calendar days on the clinic's clock; defaults apply per status.

    When only one bound is supplied and the default other bound would invert
    the range (e.g. ``to`` in the past or ``from`` in the future), anchor the
    default window on the supplied date instead of failing with 422.
    """
    start_day = date_from if date_from is not None else today - timedelta(days=default_back)
    end_day = date_to if date_to is not None else today + timedelta(days=default_forward)
    if date_from is None and date_to is not None and end_day < start_day:
        start_day = date_to - timedelta(days=default_back)
    elif date_to is None and date_from is not None and end_day < start_day:
        end_day = date_from + timedelta(days=default_forward)
    if end_day < start_day:
        raise ConsentValidationError("The end of the period is before its start")
    if (end_day - start_day).days > MAX_RANGE_DAYS:
        raise ConsentValidationError("The period is too long")
    start, end = clinic_day_range(zone, start_day, end_day)
    return Period(start, end, start_day, end_day)


def match_catalog_items(
    appointment_item_ids: Iterable[uuid.UUID],
    treatment_type: str | None,
    names_index: dict[str, set[uuid.UUID]],
) -> set[uuid.UUID]:
    """Catalog items an appointment is for: attached ones plus the text match."""
    found = set(appointment_item_ids)
    key = normalize(treatment_type)
    if key and key in names_index:
        found |= names_index[key]
    return found


@dataclass
class _Link:
    template_id: uuid.UUID
    title: str
    item_id: uuid.UUID


@dataclass
class _Catalog:
    links: list[_Link] = field(default_factory=list)
    names_index: dict[str, set[uuid.UUID]] = field(default_factory=dict)
    item_names: dict[uuid.UUID, str] = field(default_factory=dict)
    by_item: dict[uuid.UUID, list[_Link]] = field(default_factory=dict)


async def _load_catalog(db: AsyncSession, clinic_id: uuid.UUID) -> _Catalog:
    """Active treatment templates with their linked, live catalog items."""
    rows = (
        await db.execute(
            select(ConsentTemplate.id, ConsentTemplate.title, TreatmentCatalogItem)
            .join(
                ConsentTemplateTreatment, ConsentTemplateTreatment.template_id == ConsentTemplate.id
            )
            .join(
                TreatmentCatalogItem,
                TreatmentCatalogItem.id == ConsentTemplateTreatment.catalog_item_id,
            )
            .where(
                ConsentTemplate.clinic_id == clinic_id,
                ConsentTemplate.is_active.is_(True),
                ConsentTemplate.purpose == "treatment",
                ConsentTemplateTreatment.clinic_id == clinic_id,
                TreatmentCatalogItem.clinic_id == clinic_id,
                TreatmentCatalogItem.deleted_at.is_(None),
            )
        )
    ).all()
    catalog = _Catalog()
    for template_id, title, item in rows:
        link = _Link(template_id, title, item.id)
        catalog.links.append(link)
        catalog.by_item.setdefault(item.id, []).append(link)
        catalog.item_names[item.id] = catalog_item_name(item)
        keys = {normalize(item.internal_code)}
        if isinstance(item.names, dict):
            keys |= {normalize(v) for v in item.names.values() if isinstance(v, str)}
        for key in keys - {""}:
            catalog.names_index.setdefault(key, set()).add(item.id)
    return catalog


def _signed_exists(clinic_id: uuid.UUID, purpose: str):
    return exists().where(
        ConsentEvidence.clinic_id == clinic_id,
        ConsentEvidence.document_id == GeneratedDocument.id,
        ConsentEvidence.purpose == purpose,
    )


def _name_clauses(q: str | None):
    return [
        or_(fold_contains(Patient.first_name, word), fold_contains(Patient.last_name, word))
        for word in (q or "").split()
    ]


# --------------------------------------------------------------------------- #
# missing


async def _missing_rows(
    db: AsyncSession,
    clinic_id: uuid.UUID,
    period: Period,
    *,
    q: str | None,
    professional_id: uuid.UUID | None,
    today: date,
) -> list[dict]:
    catalog = await _load_catalog(db, clinic_id)
    if not catalog.links:
        return []

    stmt = (
        select(Appointment, Patient, User)
        .join(Patient, Patient.id == Appointment.patient_id)
        .join(User, User.id == Appointment.professional_id)
        .where(
            Appointment.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
            Appointment.status != "cancelled",
            Appointment.patient_id.is_not(None),
            Appointment.start_time >= period.start,
            Appointment.start_time < period.end,
        )
        .order_by(Appointment.start_time, Appointment.id)
    )
    if professional_id is not None:
        stmt = stmt.where(Appointment.professional_id == professional_id)
    for clause in _name_clauses(q):
        stmt = stmt.where(clause)
    appointments = (await db.execute(stmt)).all()
    if not appointments:
        return []

    appointment_ids = [a.id for a, _, _ in appointments]
    attached: dict[uuid.UUID, set[uuid.UUID]] = {}
    for appointment_id, item_id in (
        await db.execute(
            select(AppointmentTreatment.appointment_id, AppointmentTreatment.catalog_item_id).where(
                AppointmentTreatment.appointment_id.in_(appointment_ids),
                AppointmentTreatment.catalog_item_id.is_not(None),
            )
        )
    ).all():
        attached.setdefault(appointment_id, set()).add(item_id)

    # (appointment, template) candidates.
    candidates: list[tuple[Appointment, Patient, User, _Link, uuid.UUID]] = []
    for appointment, patient, professional in appointments:
        items = match_catalog_items(
            attached.get(appointment.id, ()), appointment.treatment_type, catalog.names_index
        )
        seen: set[uuid.UUID] = set()
        for item_id in sorted(items, key=str):
            for link in catalog.by_item.get(item_id, ()):
                if link.template_id in seen:
                    continue
                seen.add(link.template_id)
                candidates.append((appointment, patient, professional, link, item_id))
    if not candidates:
        return []

    patient_ids = {p.id for _, p, _, _, _ in candidates}
    template_ids = {link.template_id for _, _, _, link, _ in candidates}
    covered = await _covered_pairs(db, clinic_id, patient_ids, template_ids)

    rows: list[dict] = []
    for appointment, patient, professional, link, item_id in candidates:
        if (patient.id, link.template_id) in covered:
            continue
        age, minor = age_and_minor(patient.date_of_birth, today)
        rows.append(
            {
                "key": f"missing:{appointment.id}:{link.template_id}",
                "status": "missing",
                "patient": {
                    "id": str(patient.id),
                    "name": f"{patient.first_name} {patient.last_name}",
                    "age": age,
                    "is_minor": minor,
                },
                "treatment": {
                    "id": str(item_id),
                    "name": catalog.item_names.get(item_id) or appointment.treatment_type,
                },
                "appointment": {"id": str(appointment.id), "start": appointment.start_time},
                "template": {"id": str(link.template_id), "title": link.title},
                "professional": {
                    "id": str(professional.id),
                    "name": f"{professional.first_name} {professional.last_name}",
                },
                "document": None,
            }
        )
    return rows


async def _covered_pairs(
    db: AsyncSession,
    clinic_id: uuid.UUID,
    patient_ids: set[uuid.UUID],
    template_ids: set[uuid.UUID],
) -> set[tuple[uuid.UUID, uuid.UUID]]:
    """(patient, template) pairs that already have a valid signature or a pending draft."""
    signed = _signed_exists(clinic_id, "sign")
    revoked = _signed_exists(clinic_id, "revoke")
    rows = (
        await db.execute(
            select(
                GeneratedDocument.patient_id,
                GeneratedDocument.template_id,
                GeneratedDocument.status,
                signed.label("signed"),
                revoked.label("revoked"),
            ).where(
                GeneratedDocument.clinic_id == clinic_id,
                GeneratedDocument.document_type == "informed_consent",
                GeneratedDocument.status != DocumentStatus.DELETED,
                GeneratedDocument.patient_id.in_(patient_ids),
                GeneratedDocument.template_id.in_(template_ids),
            )
        )
    ).all()
    covered: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for patient_id, template_id, status, is_signed, is_revoked in rows:
        if is_signed and not is_revoked:
            covered.add((patient_id, template_id))
        elif not is_signed and not is_revoked and status != DocumentStatus.ARCHIVED:
            covered.add((patient_id, template_id))  # a pending draft: shown under Pending
    return covered


# --------------------------------------------------------------------------- #
# pending / signed / revoked (SQL)


def _document_filters(
    clinic_id: uuid.UUID,
    status: InboxStatus,
    period: Period | None,
    *,
    q: str | None,
    professional_id: uuid.UUID | None,
):
    """Statement over consents for ``pending``, ``signed`` or ``revoked``."""
    signed = _signed_exists(clinic_id, "sign")
    revoked = _signed_exists(clinic_id, "revoke")
    stmt = (
        select(GeneratedDocument, Patient)
        .join(Patient, Patient.id == GeneratedDocument.patient_id)
        .where(
            GeneratedDocument.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
            GeneratedDocument.document_type == "informed_consent",
            GeneratedDocument.status != DocumentStatus.DELETED,
        )
    )
    if status == "pending":
        stmt = stmt.where(
            ~signed,
            ~revoked,
            GeneratedDocument.status != DocumentStatus.ARCHIVED,
        )
        if period is not None:
            stmt = stmt.where(
                GeneratedDocument.created_at >= period.start,
                GeneratedDocument.created_at < period.end,
            )
    else:
        purpose = "sign" if status == "signed" else "revoke"
        evidence_time = (
            select(ConsentEvidence.signed_at)
            .where(
                ConsentEvidence.clinic_id == clinic_id,
                ConsentEvidence.document_id == GeneratedDocument.id,
                ConsentEvidence.purpose == purpose,
            )
            .scalar_subquery()
        )
        stmt = stmt.where(signed if status == "signed" else revoked)
        if status == "signed":
            stmt = stmt.where(~revoked)
        if period is not None:
            stmt = stmt.where(evidence_time >= period.start, evidence_time < period.end)
        stmt = stmt.add_columns(evidence_time.label("evidence_at"))
    if professional_id is not None:
        stmt = stmt.where(GeneratedDocument.professional_id == professional_id)
    for clause in _name_clauses(q):
        stmt = stmt.where(clause)
    return stmt


async def _document_rows(
    db: AsyncSession,
    clinic_id: uuid.UUID,
    status: InboxStatus,
    period: Period | None,
    *,
    q: str | None,
    professional_id: uuid.UUID | None,
    page: int,
    page_size: int,
    today: date,
) -> tuple[list[dict], int]:
    base = _document_filters(clinic_id, status, period, q=q, professional_id=professional_id)
    total = await db.scalar(select(func.count()).select_from(base.order_by(None).subquery()))
    order = (
        GeneratedDocument.created_at.desc()
        if status == "pending"
        else base.selected_columns.evidence_at.desc()
    )
    page_rows = (
        await db.execute(
            base.order_by(order, GeneratedDocument.id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
    ).all()
    if not page_rows:
        return [], total or 0

    documents = [row[0] for row in page_rows]
    professionals = {
        user.id: user
        for user in (
            await db.execute(
                select(User).where(
                    User.id.in_({d.professional_id for d in documents if d.professional_id})
                )
            )
        ).scalars()
    }
    template_titles = {
        template_id: title
        for template_id, title in (
            await db.execute(
                select(ConsentTemplate.id, ConsentTemplate.title).where(
                    ConsentTemplate.clinic_id == clinic_id,
                    ConsentTemplate.id.in_({d.template_id for d in documents if d.template_id}),
                )
            )
        ).all()
    }
    link_state = (
        await _link_states(db, clinic_id, [d.id for d in documents]) if status == "pending" else {}
    )

    rows: list[dict] = []
    for row in page_rows:
        document, patient = row[0], row[1]
        evidence_at = row[2] if len(row) > 2 else None
        age, minor = age_and_minor(patient.date_of_birth, today)
        professional = professionals.get(document.professional_id)
        rows.append(
            {
                "key": f"{status}:{document.id}",
                "status": status,
                "patient": {
                    "id": str(patient.id),
                    "name": f"{patient.first_name} {patient.last_name}",
                    "age": age,
                    "is_minor": minor,
                },
                "treatment": None,
                "appointment": None,
                "template": (
                    {
                        "id": str(document.template_id),
                        "title": template_titles.get(document.template_id),
                    }
                    if document.template_id
                    else None
                ),
                "professional": (
                    {
                        "id": str(professional.id),
                        "name": f"{professional.first_name} {professional.last_name}",
                    }
                    if professional
                    else None
                ),
                "document": {
                    "id": str(document.id),
                    "title": document.title,
                    "purpose": document.purpose,
                    "created_at": document.created_at,
                    "evidence_at": evidence_at,
                    "link_state": link_state.get(document.id, "none")
                    if status == "pending"
                    else None,
                },
            }
        )
    return rows, total or 0


async def _link_states(
    db: AsyncSession, clinic_id: uuid.UUID, document_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """``valid`` when a signing link can still be used, ``expired`` when only old ones exist."""
    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(
                ConsentSigningLink.document_id,
                func.bool_or(
                    and_(ConsentSigningLink.used_at.is_(None), ConsentSigningLink.expires_at > now)
                ),
            )
            .where(
                ConsentSigningLink.clinic_id == clinic_id,
                ConsentSigningLink.purpose == "sign",
                ConsentSigningLink.document_id.in_(document_ids),
            )
            .group_by(ConsentSigningLink.document_id)
        )
    ).all()
    return {doc_id: ("valid" if valid else "expired") for doc_id, valid in rows}


# --------------------------------------------------------------------------- #
# public API


async def inbox(
    db: AsyncSession,
    clinic,
    status: InboxStatus,
    *,
    q: str | None = None,
    professional_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    zone = clinic_zone(clinic.timezone)
    today = clinic_today(clinic.timezone)
    if status == "missing":
        period = resolve_period(
            zone, today, date_from, date_to, default_forward=MISSING_DEFAULT_DAYS
        )
        rows = await _missing_rows(
            db, clinic.id, period, q=q, professional_id=professional_id, today=today
        )
        total = len(rows)
        rows = rows[(page - 1) * page_size : page * page_size]
    else:
        if status == "pending":
            # Everything awaiting a signature is shown unless the period is narrowed.
            period = (
                resolve_period(zone, today, date_from, date_to) if date_from or date_to else None
            )
        else:
            period = resolve_period(zone, today, date_from, date_to, default_back=DONE_DEFAULT_DAYS)
        rows, total = await _document_rows(
            db,
            clinic.id,
            status,
            period,
            q=q,
            professional_id=professional_id,
            page=page,
            page_size=page_size,
            today=today,
        )
    return {"data": rows, "total": total, "page": page, "page_size": page_size}


async def summary(
    db: AsyncSession,
    clinic,
    *,
    q: str | None = None,
    professional_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, int]:
    """The four counters, with exactly the filters and periods of ``inbox``."""
    zone = clinic_zone(clinic.timezone)
    today = clinic_today(clinic.timezone)
    missing_period = resolve_period(
        zone, today, date_from, date_to, default_forward=MISSING_DEFAULT_DAYS
    )
    counts: dict[str, int] = {
        "missing": len(
            await _missing_rows(
                db, clinic.id, missing_period, q=q, professional_id=professional_id, today=today
            )
        )
    }
    pending_period = (
        resolve_period(zone, today, date_from, date_to) if date_from or date_to else None
    )
    done_period = resolve_period(zone, today, date_from, date_to, default_back=DONE_DEFAULT_DAYS)
    for status, period in (
        ("pending", pending_period),
        ("signed", done_period),
        ("revoked", done_period),
    ):
        base = _document_filters(clinic.id, status, period, q=q, professional_id=professional_id)
        counts[status] = (
            await db.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
        )
    return counts


__all__ = ["STATUSES", "age_and_minor", "inbox", "match_catalog_items", "normalize", "summary"]
