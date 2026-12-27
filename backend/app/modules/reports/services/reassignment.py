"""Review and correct production attribution within one clinic."""

import logging
from collections import defaultdict
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership, User
from app.core.i18n_names import catalog_name
from app.core.utils.dates import clinic_day_range, clinic_zone_for
from app.modules.agenda.models import Appointment
from app.modules.catalog.models import TreatmentCatalogItem
from app.modules.odontogram.models import Treatment
from app.modules.odontogram.service import TreatmentService, resolve_performer
from app.modules.patients.models import Patient
from app.modules.payments.models import PatientEarnedEntry
from app.modules.payments.service import LedgerService

from ..schemas import BulkReassignPerformerRequest, PerformedTreatmentRow

logger = logging.getLogger(__name__)


class ReassignmentTargetNotFoundError(ValueError):
    """The selected treatment or session is no longer available."""


class PerformerReassignmentService:
    @staticmethod
    async def bulk_reassign_performer(
        db: AsyncSession,
        clinic_id: UUID,
        data: BulkReassignPerformerRequest,
        changed_by: UUID,
    ) -> tuple[UUID, int, int]:
        batch_id = uuid4()
        updated = 0
        # A consistent lock order prevents two overlapping batches from deadlocking.
        items = sorted(
            data.items, key=lambda item: (item.treatment_id, item.source_session_id or UUID(int=0))
        )
        async with db.begin_nested():
            for item in items:
                target = item.performed_by or data.performed_by
                assert target is not None
                if item.source_session_id is None:
                    treatment, changed = await TreatmentService.reassign_performer(
                        db, clinic_id, item.treatment_id, target, changed_by, batch_id=batch_id
                    )
                    if treatment is None:
                        raise ReassignmentTargetNotFoundError("Treatment not found")
                else:
                    await resolve_performer(db, clinic_id, changed_by, target)
                    treatment = await TreatmentService.get_treatment(
                        db, clinic_id, item.treatment_id
                    )
                    if treatment is None:
                        raise ReassignmentTargetNotFoundError("Treatment not found")
                    changed = await LedgerService.reassign_session_performer(
                        db,
                        clinic_id,
                        treatment.patient_id,
                        item.treatment_id,
                        item.source_session_id,
                        target,
                        changed_by,
                        batch_id,
                    )
                    if changed is None:
                        raise ReassignmentTargetNotFoundError("Session not found")
                updated += int(changed)
        logger.info(
            "reports.bulk_reassign_performer batch_id=%s clinic_id=%s changed_by=%s updated=%d skipped=%d",
            batch_id,
            clinic_id,
            changed_by,
            updated,
            len(items) - updated,
        )
        return batch_id, updated, len(items) - updated

    @staticmethod
    async def list_performed_treatments(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        performed_by: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        patient_id: UUID | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[PerformedTreatmentRow], int]:
        zone = await clinic_zone_for(db, clinic_id)
        entry = PatientEarnedEntry
        professional = and_(ClinicMembership.is_professional.is_(True), User.is_active.is_(True))
        query = (
            select(
                entry,
                Patient,
                Treatment.clinical_type,
                TreatmentCatalogItem.names,
                User,
                professional,
            )
            .join(
                Treatment,
                and_(
                    Treatment.id == entry.treatment_id,
                    Treatment.clinic_id == clinic_id,
                    Treatment.patient_id == entry.patient_id,
                    Treatment.deleted_at.is_(None),
                ),
            )
            .join(Patient, and_(Patient.id == entry.patient_id, Patient.clinic_id == clinic_id))
            .outerjoin(
                TreatmentCatalogItem,
                and_(
                    TreatmentCatalogItem.id
                    == func.coalesce(entry.catalog_item_id, Treatment.catalog_item_id),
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
            .where(entry.clinic_id == clinic_id)
        )
        if performed_by in ("non_professional", "non-professional"):
            query = query.where(~professional)
        elif performed_by in ("unassigned", "none"):
            query = query.where(entry.professional_id.is_(None))
        elif performed_by:
            query = query.where(entry.professional_id == UUID(performed_by))
        if date_from:
            start, _ = clinic_day_range(zone, date_from, date_from)
            query = query.where(entry.performed_at >= start)
        if date_to:
            _, end = clinic_day_range(zone, date_to, date_to)
            query = query.where(entry.performed_at < end)
        if patient_id:
            query = query.where(entry.patient_id == patient_id)
        total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = (
            await db.execute(
                query.order_by(entry.performed_at.desc(), entry.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        if not rows:
            return [], total
        days = [row[0].performed_at.astimezone(zone).date() for row in rows]
        start, end = clinic_day_range(zone, min(days), max(days))
        appointments = await db.execute(
            select(Appointment.patient_id, Appointment.start_time, User, professional)
            .outerjoin(
                ClinicMembership,
                and_(
                    ClinicMembership.user_id == Appointment.professional_id,
                    ClinicMembership.clinic_id == clinic_id,
                ),
            )
            .outerjoin(User, User.id == ClinicMembership.user_id)
            .where(
                Appointment.clinic_id == clinic_id,
                Appointment.patient_id.in_({row[0].patient_id for row in rows}),
                Appointment.status != "cancelled",
                Appointment.start_time >= start,
                Appointment.start_time < end,
            )
        )
        suggestions = defaultdict(list)
        for patient, when, user, active in appointments:
            suggestions[patient, when.astimezone(zone).date()].append(user if active else None)
        result = []
        for (earned, patient, clinical_type, names, user, active), day in zip(
            rows, days, strict=True
        ):
            matches = suggestions[earned.patient_id, day]
            suggestion = matches[0] if len(matches) == 1 else None
            result.append(
                PerformedTreatmentRow(
                    earned_entry_id=earned.id,
                    treatment_id=earned.treatment_id,
                    source_session_id=earned.source_session_id,
                    patient_id=earned.patient_id,
                    patient_name=patient.full_name,
                    treatment_name=catalog_name(names) or clinical_type,
                    clinical_type=clinical_type,
                    session_description=earned.description,
                    performed_at=earned.performed_at,
                    performed_by=earned.professional_id,
                    performed_by_name=user.full_name.strip() if user else None,
                    performed_by_is_professional=active,
                    suggested_professional_id=suggestion.id if suggestion else None,
                    suggested_professional_name=suggestion.full_name.strip()
                    if suggestion
                    else None,
                )
            )
        return result, total
