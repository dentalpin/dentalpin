"""Global search provider for appointments (#1875).

Finds appointments through the patient's name. Only who, when and with whom:
no treatment type, no notes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.search import SearchHit, SearchProvider
from app.core.utils.dates import clinic_zone_for
from app.modules.patients.models import Patient
from app.modules.patients.search import name_match, patient_label

from .models import Appointment


async def _search(db: AsyncSession, clinic_id: UUID, query: str, limit: int) -> list[SearchHit]:
    base = (
        select(Appointment)
        .join(Patient, Patient.id == Appointment.patient_id)
        .where(
            Appointment.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
            Appointment.status != "cancelled",
            name_match(query),
        )
        .options(joinedload(Appointment.patient), joinedload(Appointment.professional))
    )
    now = datetime.now(UTC)
    # The next appointments first, then the most recent past ones.
    upcoming = (
        (
            await db.scalars(
                base.where(Appointment.start_time >= now)
                .order_by(Appointment.start_time)
                .limit(limit)
            )
        )
        .unique()
        .all()
    )
    rows = list(upcoming)
    if len(rows) < limit:
        past = (
            (
                await db.scalars(
                    base.where(Appointment.start_time < now)
                    .order_by(Appointment.start_time.desc())
                    .limit(limit - len(rows))
                )
            )
            .unique()
            .all()
        )
        rows.extend(past)
    zone = await clinic_zone_for(db, clinic_id)
    hits: list[SearchHit] = []
    for appointment in rows:
        if appointment.patient is None:
            continue
        local_day = appointment.start_time.astimezone(zone).date().isoformat()
        professional = appointment.professional
        hits.append(
            SearchHit(
                id=appointment.id,
                title=patient_label(appointment.patient),
                subtitle=(
                    f"{professional.first_name} {professional.last_name}".strip()
                    if professional
                    else None
                ),
                date=appointment.start_time,
                to=f"/appointments?date={local_day}&highlight={appointment.id}",
            )
        )
    return hits


def get_search_providers() -> list[SearchProvider]:
    return [
        SearchProvider(
            key="appointments",
            label="Appointments",
            permission="agenda.appointments.read",
            handler=_search,
            order=20,
        )
    ]
