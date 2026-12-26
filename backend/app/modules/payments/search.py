"""Global search provider for payments (#1875).

A payment has no page of its own: the hit opens the patient it belongs to.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.search import SearchHit, SearchProvider
from app.core.text_search import fold_contains
from app.modules.patients.models import Patient
from app.modules.patients.search import name_match, patient_label

from .models import Payment


async def _search(db: AsyncSession, clinic_id: UUID, query: str, limit: int) -> list[SearchHit]:
    rows = (
        await db.scalars(
            select(Payment)
            .join(Patient, Patient.id == Payment.patient_id)
            .where(
                Payment.clinic_id == clinic_id,
                Patient.clinic_id == clinic_id,
                or_(fold_contains(Payment.reference, query), name_match(query)),
            )
            .options(joinedload(Payment.patient))
            .order_by(Payment.payment_date.desc(), Payment.id)
            .limit(limit)
        )
    ).all()
    return [
        SearchHit(
            id=payment.id,
            title=patient_label(payment.patient),
            subtitle=payment.reference,
            date=payment.payment_date,
            amount=payment.amount,
            to=f"/patients/{payment.patient_id}",
        )
        for payment in rows
    ]


def get_search_providers() -> list[SearchProvider]:
    return [
        SearchProvider(
            key="payments",
            label="Payments",
            permission="payments.record.read",
            handler=_search,
            order=50,
        )
    ]
