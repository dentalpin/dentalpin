"""Invoice links for the plan deletion preview and its transactional recheck."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import and_, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.budget.models import BudgetItem
from app.modules.payments.models import PatientEarnedEntry

from .models import Invoice, InvoiceItem


class EarnedEntriesPreview(BaseModel):
    count: int
    total: Decimal
    protected_count: int
    removable_count: int
    removable_total: Decimal
    has_unlinked_invoices: bool


async def invoice_treatment_links(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID
) -> set[UUID | None]:
    """A partial invoice protects the whole treatment. A missing link only warns."""
    links = await db.scalars(
        select(BudgetItem.treatment_id)
        .select_from(Invoice)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .outerjoin(
            BudgetItem,
            and_(BudgetItem.id == InvoiceItem.budget_item_id, BudgetItem.clinic_id == clinic_id),
        )
        .where(
            Invoice.clinic_id == clinic_id,
            Invoice.patient_id == patient_id,
            Invoice.deleted_at.is_(None),
            Invoice.status.notin_(("cancelled", "voided")),
            InvoiceItem.clinic_id == clinic_id,
        )
        .distinct()
    )
    return set(links)


async def session_entries_preview(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID, sessions: list[tuple[UUID, UUID]]
) -> EarnedEntriesPreview:
    links = await invoice_treatment_links(db, clinic_id, patient_id)
    entry = PatientEarnedEntry
    rows = await db.execute(
        select(entry.treatment_id, func.count(), func.sum(entry.amount))
        .where(
            entry.clinic_id == clinic_id,
            entry.patient_id == patient_id,
            tuple_(entry.source_session_id, entry.treatment_id).in_(sessions),
        )
        .group_by(entry.treatment_id)
    )
    count = removable_count = 0
    total = removable_total = Decimal("0.00")
    for treatment_id, n, amount in rows:
        count += n
        total += amount
        if treatment_id not in links:
            removable_count += n
            removable_total += amount
    return EarnedEntriesPreview(
        count=count,
        total=total,
        protected_count=count - removable_count,
        removable_count=removable_count,
        removable_total=removable_total,
        has_unlinked_invoices=None in links,
    )
