"""Global search provider for patients (#1875)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.search import SearchHit, SearchProvider
from app.core.text_search import fold_contains

from .models import Patient
from .service import _search_condition


def name_match(query: str):
    """Every term of ``query`` is part of the first name, last name or both.

    Accent- and case-insensitive. Other modules use it to find their records
    through the patient's name; it deliberately ignores phone, e-mail and
    national id, which only the patient search itself matches.
    """
    full_name = func.concat(Patient.first_name, " ", Patient.last_name)
    return and_(
        *(
            or_(
                fold_contains(Patient.first_name, term),
                fold_contains(Patient.last_name, term),
                fold_contains(full_name, term),
            )
            for term in query.split()
        )
    )


def patient_label(patient: Patient) -> str:
    return f"{patient.first_name} {patient.last_name}".strip()


async def _search(db: AsyncSession, clinic_id: UUID, query: str, limit: int) -> list[SearchHit]:
    condition = _search_condition(query)
    if condition is None:
        return []
    rows = (
        await db.scalars(
            select(Patient)
            .where(Patient.clinic_id == clinic_id, Patient.status != "archived", condition)
            .order_by(Patient.last_name, Patient.first_name, Patient.id)
            .limit(limit)
        )
    ).all()
    hits: list[SearchHit] = []
    for patient in rows:
        parts = [
            patient.phone or "",
            str(patient.date_of_birth.year) if patient.date_of_birth else "",
        ]
        hits.append(
            SearchHit(
                id=patient.id,
                title=patient_label(patient),
                subtitle=" · ".join(part for part in parts if part) or None,
                to=f"/patients/{patient.id}",
            )
        )
    return hits


def get_search_providers() -> list[SearchProvider]:
    return [
        SearchProvider(
            key="patients",
            label="Patients",
            permission="patients.read",
            handler=_search,
            order=10,
        )
    ]
