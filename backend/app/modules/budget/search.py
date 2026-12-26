"""Global search provider for quotes (#1875)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.search import SearchHit, SearchProvider
from app.core.text_search import fold_contains
from app.modules.patients.models import Patient
from app.modules.patients.search import name_match, patient_label

from .models import Budget


async def _search(db: AsyncSession, clinic_id: UUID, query: str, limit: int) -> list[SearchHit]:
    rows = (
        await db.scalars(
            select(Budget)
            .join(Patient, Patient.id == Budget.patient_id)
            .where(
                Budget.clinic_id == clinic_id,
                Patient.clinic_id == clinic_id,
                or_(fold_contains(Budget.budget_number, query), name_match(query)),
            )
            .options(joinedload(Budget.patient))
            .order_by(Budget.created_at.desc(), Budget.id)
            .limit(limit)
        )
    ).all()
    return [
        SearchHit(
            id=budget.id,
            title=patient_label(budget.patient),
            subtitle=budget.budget_number,
            date=budget.created_at,
            amount=budget.total,
            to=f"/budgets/{budget.id}",
        )
        for budget in rows
    ]


def get_search_providers() -> list[SearchProvider]:
    return [
        SearchProvider(
            key="budgets",
            label="Quotes",
            permission="budget.read",
            handler=_search,
            order=30,
        )
    ]
