"""Treatment-level reads of the earned ledger."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership, User
from app.core.i18n_names import catalog_name
from app.core.utils.dates import clinic_day_range, clinic_zone_for
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.budget.models import BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem
from app.modules.odontogram.models import Treatment, TreatmentTooth
from app.modules.patients.models import Patient
from app.modules.payments.models import PatientEarnedEntry

from ..schemas import (
    ProductionEntry,
    ProductionReport,
    ProductionTreatmentSubtotal,
    ProfessionalProduction,
)


class ProductionReportService:
    @staticmethod
    async def by_professional(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
        professional_id: UUID | Literal["unassigned"] | None = None,
        locale: str | None = None,
    ) -> ProductionReport:
        entry = PatientEarnedEntry
        zone = await clinic_zone_for(db, clinic_id)
        start, end = clinic_day_range(zone, date_from, date_to)

        # Aggregate before joining so teeth or split invoices cannot duplicate earned rows.
        teeth = (
            select(func.array_agg(TreatmentTooth.tooth_number))
            .select_from(Treatment)
            .join(TreatmentTooth, TreatmentTooth.treatment_id == Treatment.id)
            .where(
                Treatment.id == entry.treatment_id,
                Treatment.clinic_id == clinic_id,
                Treatment.patient_id == entry.patient_id,
            )
            .correlate(entry)
            .scalar_subquery()
        )
        # Status belongs to the linked invoices as a whole. A session has no
        # direct invoice/payment allocation and cannot be marked individually paid.
        invoices_paid = (
            select(func.bool_and(Invoice.status == "paid"))
            .select_from(BudgetItem)
            .join(InvoiceItem, InvoiceItem.budget_item_id == BudgetItem.id)
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .where(
                BudgetItem.treatment_id == entry.treatment_id,
                BudgetItem.clinic_id == clinic_id,
                InvoiceItem.clinic_id == clinic_id,
                Invoice.clinic_id == clinic_id,
                Invoice.patient_id == entry.patient_id,
                Invoice.status.in_(("issued", "partial", "paid")),
                Invoice.credit_note_for_id.is_(None),
            )
            .correlate(entry)
            .scalar_subquery()
        )
        query = (
            select(
                entry,
                Patient.id.label("patient_reference"),
                Patient.first_name.label("patient_first_name"),
                Patient.last_name.label("patient_last_name"),
                TreatmentCatalogItem.names,
                TreatmentCatalogItem.internal_code,
                User.first_name.label("professional_first_name"),
                User.last_name.label("professional_last_name"),
                teeth.label("teeth"),
                invoices_paid.label("invoices_paid"),
            )
            .outerjoin(
                Patient, and_(Patient.id == entry.patient_id, Patient.clinic_id == clinic_id)
            )
            .outerjoin(
                TreatmentCatalogItem,
                and_(
                    TreatmentCatalogItem.id == entry.catalog_item_id,
                    TreatmentCatalogItem.clinic_id == clinic_id,
                ),
            )
            .outerjoin(
                ClinicMembership,
                and_(
                    ClinicMembership.user_id == entry.professional_id,
                    ClinicMembership.clinic_id == clinic_id,
                ),
            )
            .outerjoin(User, User.id == ClinicMembership.user_id)
            .where(
                entry.clinic_id == clinic_id, entry.performed_at >= start, entry.performed_at < end
            )
            .order_by(
                case((entry.professional_id.is_(None), 1), else_=0),
                User.last_name,
                User.first_name,
                entry.professional_id,
                entry.performed_at,
                entry.id,
            )
        )
        if professional_id == "unassigned":
            query = query.where(entry.professional_id.is_(None))
        elif professional_id is not None:
            query = query.where(entry.professional_id == professional_id)

        groups: dict[UUID | None, ProfessionalProduction] = {}
        subtotals: dict[
            UUID | None, dict[tuple[UUID | None, str | None], ProductionTreatmentSubtotal]
        ] = defaultdict(dict)
        for row in await db.execute(query):
            earned = row[0]
            key = earned.professional_id
            if key not in groups:
                name = row.professional_first_name
                groups[key] = ProfessionalProduction(
                    professional_id=key,
                    professional_name=f"{name} {row.professional_last_name}".strip()
                    if name
                    else None,
                    total=Decimal("0"),
                    treatments=[],
                    entries=[],
                )
            group = groups[key]
            treatment_name = catalog_name(row.names, locale) or row.internal_code
            # Group sessions under the parent catalog treatment when available.
            subtotal_name = treatment_name or earned.description
            subtotal_key = (earned.catalog_item_id, treatment_name or subtotal_name)
            if subtotal_key not in subtotals[key]:
                subtotal = ProductionTreatmentSubtotal(
                    catalog_item_id=earned.catalog_item_id, treatment_name=subtotal_name
                )
                subtotals[key][subtotal_key] = subtotal
                group.treatments.append(subtotal)
            subtotals[key][subtotal_key].total += earned.amount
            group.total += earned.amount
            invoice_status = None
            if row.invoices_paid is not None:
                invoice_status = "paid" if row.invoices_paid else "invoiced"
            group.entries.append(
                ProductionEntry(
                    id=earned.id,
                    performed_date=earned.performed_at.astimezone(zone).date(),
                    patient_reference=row.patient_reference,
                    patient_name=(
                        f"{row.patient_first_name} {row.patient_last_name}".strip()
                        if row.patient_reference is not None
                        else None
                    ),
                    treatment_name=treatment_name,
                    session_description=earned.description,
                    teeth=sorted(row.teeth or []),
                    amount=earned.amount,
                    invoice_status=invoice_status,
                )
            )
        return ProductionReport(
            date_from=date_from,
            date_to=date_to,
            professionals=list(groups.values()),
            total=sum((group.total for group in groups.values()), Decimal("0")),
        )
