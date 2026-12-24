"""Global search provider for invoices (#1875)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.search import SearchHit, SearchProvider
from app.core.text_search import fold_contains
from app.modules.patients.models import Patient
from app.modules.patients.search import name_match, patient_label

from .models import Invoice


async def _search(db: AsyncSession, clinic_id: UUID, query: str, limit: int) -> list[SearchHit]:
    rows = (
        await db.scalars(
            select(Invoice)
            .join(Patient, Patient.id == Invoice.patient_id)
            .where(
                Invoice.clinic_id == clinic_id,
                Patient.clinic_id == clinic_id,
                or_(fold_contains(Invoice.invoice_number, query), name_match(query)),
            )
            .options(joinedload(Invoice.patient))
            .order_by(Invoice.created_at.desc(), Invoice.id)
            .limit(limit)
        )
    ).all()
    return [
        SearchHit(
            id=invoice.id,
            title=patient_label(invoice.patient),
            subtitle=invoice.invoice_number,
            date=invoice.issue_date or invoice.created_at,
            amount=invoice.total,
            to=f"/invoices/{invoice.id}",
        )
        for invoice in rows
    ]


def get_search_providers() -> list[SearchProvider]:
    return [
        SearchProvider(
            key="invoices",
            label="Invoices",
            permission="billing.read",
            handler=_search,
            order=40,
        )
    ]
