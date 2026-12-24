"""ProfessionalVisitService — informative visit-day marks for specialists."""

from __future__ import annotations

from datetime import date, time
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership, User

from .models import ProfessionalVisit


class ProfessionalNotFoundError(Exception):
    """Raised when the target user is not an active professional in the clinic."""


class InvalidVisitRangeError(ValueError):
    """Raised when a date or time range is invalid."""


class ProfessionalVisitService:
    """Clinic-scoped CRUD for informative professional visit days."""

    @staticmethod
    async def _assert_clinic_professional(
        db: AsyncSession,
        clinic_id: UUID,
        user_id: UUID,
    ) -> None:
        result = await db.execute(
            select(User.id)
            .join(ClinicMembership, ClinicMembership.user_id == User.id)
            .where(
                ClinicMembership.clinic_id == clinic_id,
                ClinicMembership.user_id == user_id,
                ClinicMembership.is_professional.is_(True),
                User.is_active.is_(True),
            )
            .limit(1)
        )
        if result.scalar_one_or_none() is None:
            raise ProfessionalNotFoundError("Professional not found in this clinic")

    @staticmethod
    async def list_visits(
        db: AsyncSession,
        clinic_id: UUID,
        start: date,
        end: date,
        professional_id: UUID | None = None,
    ) -> list[ProfessionalVisit]:
        if end < start:
            raise InvalidVisitRangeError("end must be on or after start")

        stmt = select(ProfessionalVisit).where(
            ProfessionalVisit.clinic_id == clinic_id,
            ProfessionalVisit.visit_date >= start,
            ProfessionalVisit.visit_date <= end,
        )
        if professional_id is not None:
            stmt = stmt.where(ProfessionalVisit.user_id == professional_id)

        stmt = stmt.order_by(
            ProfessionalVisit.visit_date.asc(),
            ProfessionalVisit.start_time.asc().nulls_first(),
            ProfessionalVisit.created_at.asc(),
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    async def batch_update(
        db: AsyncSession,
        clinic_id: UUID,
        user_id: UUID,
        add_dates: list[date],
        remove_dates: list[date],
        start_time: time | None = None,
        end_time: time | None = None,
        note: str | None = None,
    ) -> list[ProfessionalVisit]:
        await ProfessionalVisitService._assert_clinic_professional(db, clinic_id, user_id)

        unique_remove = sorted(set(remove_dates))
        unique_add = sorted(set(add_dates))

        if unique_remove:
            await db.execute(
                delete(ProfessionalVisit).where(
                    ProfessionalVisit.clinic_id == clinic_id,
                    ProfessionalVisit.user_id == user_id,
                    ProfessionalVisit.visit_date.in_(unique_remove),
                )
            )

        if unique_add:
            values = [
                {
                    "id": uuid4(),
                    "clinic_id": clinic_id,
                    "user_id": user_id,
                    "visit_date": visit_date,
                    "start_time": start_time,
                    "end_time": end_time,
                    "note": note,
                }
                for visit_date in unique_add
            ]
            insert_stmt = pg_insert(ProfessionalVisit).values(values)
            upsert_stmt = insert_stmt.on_conflict_do_update(
                constraint="uq_agenda_professional_visits_clinic_user_date",
                set_={
                    "start_time": insert_stmt.excluded.start_time,
                    "end_time": insert_stmt.excluded.end_time,
                    "note": insert_stmt.excluded.note,
                    "updated_at": func.now(),
                },
            )
            await db.execute(upsert_stmt)

            result = await db.execute(
                select(ProfessionalVisit)
                .where(
                    ProfessionalVisit.clinic_id == clinic_id,
                    ProfessionalVisit.user_id == user_id,
                    ProfessionalVisit.visit_date.in_(unique_add),
                )
                .order_by(ProfessionalVisit.visit_date.asc())
            )
            return list(result.scalars().all())

        return []

    @staticmethod
    async def delete_visit(
        db: AsyncSession,
        clinic_id: UUID,
        visit_id: UUID,
    ) -> bool:
        result = await db.execute(
            select(ProfessionalVisit).where(
                ProfessionalVisit.clinic_id == clinic_id,
                ProfessionalVisit.id == visit_id,
            )
        )
        visit = result.scalar_one_or_none()
        if visit is None:
            return False
        await db.delete(visit)
        return True
