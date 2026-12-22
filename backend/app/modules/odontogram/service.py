"""Business logic service for odontogram module."""

import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.models import ClinicMembership, User
from app.core.events import event_bus
from app.core.events.types import EventType
from app.core.i18n_names import catalog_name
from app.core.utils.dates import clinic_day_range, clinic_zone_for
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentOdontogramMapping
from app.modules.catalog.pricing import (
    PricingTooth,
    compute_duration_snapshot,
    compute_price_snapshot,
)

from .constants import (
    ATOMIC_MULTI_TOOTH_TYPES,
    ToothCondition,
    TreatmentStatus,
    get_tooth_type,
)
from .models import OdontogramHistory, ToothRecord, Treatment, TreatmentTooth

logger = logging.getLogger(__name__)


def build_treatment_response(treatment: Treatment) -> dict:
    """Produce a dict matching TreatmentResponse from a loaded Treatment.

    Requires `treatment.performer`, `treatment.teeth`, `treatment.catalog_item` to be
    eager-loaded. The dict is passed through Pydantic in the router.
    """
    performer_name = None
    if treatment.performed_by is not None and treatment.performer is not None:
        performer_name = f"{treatment.performer.first_name} {treatment.performer.last_name}"

    recorder_name = None
    if (
        treatment.performed_recorded_by is not None
        and treatment.performed_recorded_by != treatment.performed_by
        and treatment.recorder is not None
    ):
        recorder_name = f"{treatment.recorder.first_name} {treatment.recorder.last_name}"

    catalog_brief = None
    if treatment.catalog_item is not None:
        catalog_brief = {
            "id": treatment.catalog_item.id,
            "internal_code": treatment.catalog_item.internal_code,
            "names": treatment.catalog_item.names,
            "default_price": treatment.catalog_item.default_price,
        }

    return {
        "id": treatment.id,
        "patient_id": treatment.patient_id,
        "clinical_type": treatment.clinical_type,
        "scope": treatment.scope,
        "arch": treatment.arch,
        "status": treatment.status,
        "catalog_item_id": treatment.catalog_item_id,
        "catalog_item": catalog_brief,
        "teeth": [
            {
                "id": t.id,
                "tooth_record_id": t.tooth_record_id,
                "tooth_number": t.tooth_number,
                "role": t.role,
                "surfaces": t.surfaces,
            }
            for t in treatment.teeth
        ],
        "recorded_at": treatment.recorded_at,
        "performed_at": treatment.performed_at,
        "performed_by": treatment.performed_by,
        "performed_by_name": performer_name,
        "recorded_by": treatment.performed_recorded_by,
        "recorded_by_name": recorder_name,
        "price_snapshot": treatment.price_snapshot,
        "duration_snapshot": treatment.duration_snapshot,
        "vat_rate_snapshot": treatment.vat_rate_snapshot,
        "budget_item_id": treatment.budget_item_id,
        "notes": treatment.notes,
        "source_module": treatment.source_module,
        "created_at": treatment.created_at,
        "updated_at": treatment.updated_at,
    }


class OdontogramEventType:
    """Legacy event types kept for surface/tooth updates."""

    SURFACE_UPDATED = "odontogram.surface.updated"
    TOOTH_UPDATED = "odontogram.tooth.updated"
    CONDITION_CHANGED = "odontogram.condition.changed"


class OdontogramService:
    """Service for tooth state (ToothRecord) operations."""

    @staticmethod
    def _default_surfaces() -> dict[str, str]:
        return {s: ToothCondition.HEALTHY.value for s in ("M", "D", "O", "V", "L")}

    @staticmethod
    async def get_patient_odontogram(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[ToothRecord]:
        result = await db.execute(
            select(ToothRecord)
            .where(ToothRecord.clinic_id == clinic_id, ToothRecord.patient_id == patient_id)
            .order_by(ToothRecord.tooth_number)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_tooth_record(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, tooth_number: int
    ) -> ToothRecord | None:
        result = await db.execute(
            select(ToothRecord).where(
                ToothRecord.clinic_id == clinic_id,
                ToothRecord.patient_id == patient_id,
                ToothRecord.tooth_number == tooth_number,
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_or_create_tooth_record(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        tooth_number: int,
        user_id: UUID,
    ) -> ToothRecord:
        existing = await OdontogramService.get_tooth_record(db, clinic_id, patient_id, tooth_number)
        if existing:
            return existing
        return await OdontogramService.create_or_update_tooth(
            db, clinic_id, patient_id, tooth_number, user_id
        )

    @staticmethod
    async def create_or_update_tooth(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        tooth_number: int,
        user_id: UUID,
        general_condition: str | None = None,
        surface_updates: list[dict] | None = None,
        notes: str | None = None,
        is_displaced: bool | None = None,
        is_rotated: bool | None = None,
        displacement_notes: str | None = None,
    ) -> ToothRecord:
        """Create or update a tooth record with history tracking."""
        existing = await OdontogramService.get_tooth_record(db, clinic_id, patient_id, tooth_number)
        tooth_type = get_tooth_type(tooth_number)
        now = datetime.now(UTC)

        if existing:
            record = existing
            if general_condition is not None and general_condition != record.general_condition:
                old = record.general_condition
                record.general_condition = general_condition
                db.add(
                    OdontogramHistory(
                        clinic_id=clinic_id,
                        patient_id=patient_id,
                        tooth_number=tooth_number,
                        change_type="general_condition",
                        surface=None,
                        old_condition=old,
                        new_condition=general_condition,
                        changed_by=user_id,
                        changed_at=now,
                    )
                )
                await event_bus.publish(
                    OdontogramEventType.CONDITION_CHANGED,
                    {
                        "clinic_id": str(clinic_id),
                        "patient_id": str(patient_id),
                        "tooth_number": tooth_number,
                        "surface": None,
                        "old_condition": old,
                        "new_condition": general_condition,
                        "changed_by": str(user_id),
                    },
                )

            if surface_updates:
                current = dict(record.surfaces)
                for upd in surface_updates:
                    surface = upd["surface"]
                    new_cond = upd["condition"]
                    old_cond = current.get(surface, ToothCondition.HEALTHY.value)
                    if new_cond != old_cond:
                        current[surface] = new_cond
                        db.add(
                            OdontogramHistory(
                                clinic_id=clinic_id,
                                patient_id=patient_id,
                                tooth_number=tooth_number,
                                change_type="surface_update",
                                surface=surface,
                                old_condition=old_cond,
                                new_condition=new_cond,
                                changed_by=user_id,
                                changed_at=now,
                            )
                        )
                        await event_bus.publish(
                            OdontogramEventType.SURFACE_UPDATED,
                            {
                                "clinic_id": str(clinic_id),
                                "patient_id": str(patient_id),
                                "tooth_number": tooth_number,
                                "surface": surface,
                                "old_condition": old_cond,
                                "new_condition": new_cond,
                                "changed_by": str(user_id),
                            },
                        )
                record.surfaces = current

            if notes is not None and notes != record.notes:
                record.notes = notes
                db.add(
                    OdontogramHistory(
                        clinic_id=clinic_id,
                        patient_id=patient_id,
                        tooth_number=tooth_number,
                        change_type="note",
                        surface=None,
                        old_condition=None,
                        new_condition=None,
                        notes=notes,
                        changed_by=user_id,
                        changed_at=now,
                    )
                )

            if is_displaced is not None:
                record.is_displaced = is_displaced
            if is_rotated is not None:
                record.is_rotated = is_rotated
            if displacement_notes is not None:
                record.displacement_notes = displacement_notes
        else:
            default = OdontogramService._default_surfaces()
            if surface_updates:
                for upd in surface_updates:
                    default[upd["surface"]] = upd["condition"]
            record = ToothRecord(
                clinic_id=clinic_id,
                patient_id=patient_id,
                tooth_number=tooth_number,
                tooth_type=tooth_type.value,
                general_condition=general_condition or ToothCondition.HEALTHY.value,
                surfaces=default,
                notes=notes,
                is_displaced=is_displaced or False,
                is_rotated=is_rotated or False,
                displacement_notes=displacement_notes,
            )
            db.add(record)
            db.add(
                OdontogramHistory(
                    clinic_id=clinic_id,
                    patient_id=patient_id,
                    tooth_number=tooth_number,
                    change_type="created",
                    surface=None,
                    old_condition=None,
                    new_condition=general_condition or ToothCondition.HEALTHY.value,
                    changed_by=user_id,
                    changed_at=now,
                )
            )
            await event_bus.publish(
                OdontogramEventType.TOOTH_UPDATED,
                {
                    "clinic_id": str(clinic_id),
                    "patient_id": str(patient_id),
                    "tooth_number": tooth_number,
                    "changed_by": str(user_id),
                },
            )

        await db.flush()
        await db.refresh(record)
        return record

    @staticmethod
    async def bulk_update_teeth(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        user_id: UUID,
        updates: list[dict],
    ) -> list[ToothRecord]:
        return [
            await OdontogramService.create_or_update_tooth(
                db=db,
                clinic_id=clinic_id,
                patient_id=patient_id,
                tooth_number=upd["tooth_number"],
                user_id=user_id,
                general_condition=upd.get("general_condition"),
                surface_updates=upd.get("surface_updates"),
                notes=upd.get("notes"),
            )
            for upd in updates
        ]

    @staticmethod
    async def get_tooth_history(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        tooth_number: int,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[OdontogramHistory], int]:
        offset = (page - 1) * page_size
        base = select(OdontogramHistory).where(
            OdontogramHistory.clinic_id == clinic_id,
            OdontogramHistory.patient_id == patient_id,
            OdontogramHistory.tooth_number == tooth_number,
        )
        count_result = await db.execute(base)
        total = len(count_result.scalars().all())
        result = await db.execute(
            base.options(selectinload(OdontogramHistory.user))
            .order_by(OdontogramHistory.changed_at.desc(), OdontogramHistory.id)
            .offset(offset)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    @staticmethod
    async def get_patient_history(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[OdontogramHistory], int]:
        offset = (page - 1) * page_size
        base = select(OdontogramHistory).where(
            OdontogramHistory.clinic_id == clinic_id,
            OdontogramHistory.patient_id == patient_id,
        )
        count_result = await db.execute(base)
        total = len(count_result.scalars().all())
        result = await db.execute(
            base.options(selectinload(OdontogramHistory.user))
            .order_by(OdontogramHistory.changed_at.desc(), OdontogramHistory.id)
            .offset(offset)
            .limit(page_size)
        )
        return list(result.scalars().all()), total

    @staticmethod
    async def get_tooth_with_treatments(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, tooth_number: int
    ) -> tuple[ToothRecord | None, list[Treatment]]:
        """Return tooth record + all treatments whose teeth include this tooth."""
        record = await OdontogramService.get_tooth_record(db, clinic_id, patient_id, tooth_number)
        if not record:
            return None, []
        result = await db.execute(
            select(Treatment)
            .join(TreatmentTooth, TreatmentTooth.treatment_id == Treatment.id)
            .where(
                Treatment.clinic_id == clinic_id,
                Treatment.patient_id == patient_id,
                TreatmentTooth.tooth_number == tooth_number,
                Treatment.deleted_at.is_(None),
            )
            .options(
                selectinload(Treatment.teeth),
                selectinload(Treatment.performer),
                selectinload(Treatment.recorder),
                selectinload(Treatment.catalog_item),
            )
        )
        treatments = list(result.scalars().unique().all())
        return record, treatments

    @staticmethod
    async def get_timeline_dates(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> list[dict]:
        # Group by the clinic's calendar day, not the UTC one (#910).
        zone = (await clinic_zone_for(db, clinic_id)).key
        change_day = func.date(func.timezone(zone, OdontogramHistory.changed_at))
        history_dates = await db.execute(
            select(change_day.label("change_date"), func.count().label("count"))
            .where(
                OdontogramHistory.clinic_id == clinic_id,
                OdontogramHistory.patient_id == patient_id,
            )
            .group_by(change_day)
        )
        history_results = {row.change_date: row.count for row in history_dates.all()}

        recorded_day = func.date(func.timezone(zone, Treatment.recorded_at))
        treatment_dates = await db.execute(
            select(recorded_day.label("recorded_date"), func.count().label("count"))
            .where(Treatment.clinic_id == clinic_id, Treatment.patient_id == patient_id)
            .group_by(recorded_day)
        )
        treatment_results = {row.recorded_date: row.count for row in treatment_dates.all()}

        all_dates: dict[date, int] = {}
        for d, c in history_results.items():
            all_dates[d] = all_dates.get(d, 0) + c
        for d, c in treatment_results.items():
            all_dates[d] = all_dates.get(d, 0) + c
        return [
            {"date": d.isoformat(), "change_count": c}
            for d, c in sorted(all_dates.items(), key=lambda x: x[0])
        ]

    @staticmethod
    async def get_odontogram_at_date(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, target_date: date
    ) -> dict:
        # The chart as it stood at the end of ``target_date`` on the clinic's clock.
        zone = await clinic_zone_for(db, clinic_id)
        day_end = datetime.combine(target_date + timedelta(days=1), time.min, tzinfo=zone)

        history_result = await db.execute(
            select(OdontogramHistory)
            .where(
                OdontogramHistory.clinic_id == clinic_id,
                OdontogramHistory.patient_id == patient_id,
                OdontogramHistory.changed_at < day_end,
            )
            .order_by(OdontogramHistory.changed_at.asc())
        )
        history_entries = list(history_result.scalars().all())

        treatment_result = await db.execute(
            select(Treatment)
            .options(
                selectinload(Treatment.teeth),
                selectinload(Treatment.performer),
                selectinload(Treatment.recorder),
                selectinload(Treatment.catalog_item),
            )
            .where(
                Treatment.clinic_id == clinic_id,
                Treatment.patient_id == patient_id,
                Treatment.recorded_at < day_end,
                or_(Treatment.deleted_at.is_(None), Treatment.deleted_at >= day_end),
            )
        )
        treatments = list(treatment_result.scalars().unique().all())

        teeth_state: dict[int, dict] = {}
        for entry in history_entries:
            n = entry.tooth_number
            if n not in teeth_state:
                teeth_state[n] = {
                    "tooth_number": n,
                    "tooth_type": "permanent" if n < 50 else "deciduous",
                    "general_condition": ToothCondition.HEALTHY.value,
                    "surfaces": OdontogramService._default_surfaces(),
                    "notes": None,
                    "is_displaced": False,
                    "is_rotated": False,
                }
            tooth = teeth_state[n]
            if entry.change_type == "created" and entry.new_condition:
                tooth["general_condition"] = entry.new_condition
            elif entry.change_type == "general_condition" and entry.new_condition:
                tooth["general_condition"] = entry.new_condition
            elif entry.change_type == "surface_update" and entry.surface and entry.new_condition:
                tooth["surfaces"][entry.surface] = entry.new_condition
            elif entry.change_type == "note" and entry.notes:
                tooth["notes"] = entry.notes

        return {
            "teeth": list(teeth_state.values()),
            "treatments": [build_treatment_response(t) for t in treatments],
        }


class TreatmentAlreadyPerformedError(ValueError):
    """``perform`` on a treatment that is already performed."""


class TreatmentNotPerformedError(ValueError):
    """Performer reassignment on a treatment that is not performed (409)."""


class EarnedEntryNotFoundError(ValueError):
    """Requested session earned entry does not exist (404)."""


class InvalidPerformerError(ValueError):
    """``performed_by`` is not an active professional of this clinic (422)."""


async def _is_active_professional(db: AsyncSession, clinic_id: UUID, user_id: UUID) -> bool:
    """True when the user is an active member flagged ``is_professional`` here.

    Same definition as ``GET /auth/professionals``: professional-ness is a
    membership flag, not a role.
    """
    found = await db.scalar(
        select(ClinicMembership.id)
        .join(User, User.id == ClinicMembership.user_id)
        .where(
            ClinicMembership.clinic_id == clinic_id,
            ClinicMembership.user_id == user_id,
            ClinicMembership.is_professional.is_(True),
            User.is_active.is_(True),
        )
    )
    return found is not None


async def resolve_performer(
    db: AsyncSession,
    clinic_id: UUID,
    user_id: UUID,
    performed_by: UUID | None = None,
    fallbacks: Sequence[UUID | None] = (),
) -> UUID:
    """Decide who is recorded as having performed a treatment.

    An explicit ``performed_by`` is validated strictly (``InvalidPerformerError``
    unless it is an active professional of ``clinic_id``). Without one, the
    first usable entry of ``fallbacks`` wins (callers pass the assigned
    professional of the plan line, then the appointment's professional; stale
    or non-professional ids are skipped), then the current user when they are a
    professional, and finally the current user (the historical behaviour).
    """
    if performed_by is not None:
        if not await _is_active_professional(db, clinic_id, performed_by):
            raise InvalidPerformerError(
                "performed_by must be an active professional of this clinic"
            )
        return performed_by
    for candidate in (*fallbacks, user_id):
        if candidate is not None and await _is_active_professional(db, clinic_id, candidate):
            return candidate
    return user_id


class TreatmentService:
    """Service for Treatment (clinical act) operations."""

    # ----- read helpers -----

    @staticmethod
    def _select_with_relations():
        return select(Treatment).options(
            selectinload(Treatment.teeth),
            selectinload(Treatment.performer),
            selectinload(Treatment.recorder),
            selectinload(Treatment.catalog_item),
        )

    @staticmethod
    async def get_treatment(
        db: AsyncSession, clinic_id: UUID, treatment_id: UUID, include_deleted: bool = False
    ) -> Treatment | None:
        conditions = [Treatment.clinic_id == clinic_id, Treatment.id == treatment_id]
        if not include_deleted:
            conditions.append(Treatment.deleted_at.is_(None))
        result = await db.execute(TreatmentService._select_with_relations().where(*conditions))
        return result.scalars().unique().one_or_none()

    @staticmethod
    async def list_patient_treatments(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        status: str | None = None,
        clinical_type: str | None = None,
        tooth_number: int | None = None,
        catalog_item_id: UUID | None = None,
        page: int = 1,
        page_size: int = 50,
        include_deleted: bool = False,
    ) -> tuple[list[Treatment], int]:
        offset = (page - 1) * page_size
        base = TreatmentService._select_with_relations()
        conditions = [Treatment.clinic_id == clinic_id, Treatment.patient_id == patient_id]
        if not include_deleted:
            conditions.append(Treatment.deleted_at.is_(None))
        if status:
            conditions.append(Treatment.status == status)
        if clinical_type:
            conditions.append(Treatment.clinical_type == clinical_type)
        if catalog_item_id:
            conditions.append(Treatment.catalog_item_id == catalog_item_id)
        if tooth_number is not None:
            base = base.join(TreatmentTooth, TreatmentTooth.treatment_id == Treatment.id)
            conditions.append(TreatmentTooth.tooth_number == tooth_number)

        count_q = select(func.count(func.distinct(Treatment.id)))
        if tooth_number is not None:
            count_q = count_q.join(TreatmentTooth, TreatmentTooth.treatment_id == Treatment.id)
        count_q = count_q.where(*conditions)
        total = (await db.execute(count_q)).scalar() or 0

        result = await db.execute(
            base.where(*conditions)
            .order_by(Treatment.recorded_at.desc(), Treatment.id)
            .offset(offset)
            .limit(page_size)
        )
        return list(result.scalars().unique().all()), total

    # ----- catalog resolution & role assignment -----

    @staticmethod
    async def _load_catalog_item(
        db: AsyncSession, clinic_id: UUID, catalog_item_id: UUID
    ) -> TreatmentCatalogItem:
        result = await db.execute(
            select(TreatmentCatalogItem)
            .options(
                selectinload(TreatmentCatalogItem.odontogram_mapping),
                selectinload(TreatmentCatalogItem.vat_type_rel),
            )
            .where(
                TreatmentCatalogItem.clinic_id == clinic_id,
                TreatmentCatalogItem.id == catalog_item_id,
                TreatmentCatalogItem.deleted_at.is_(None),
            )
        )
        item = result.scalar_one_or_none()
        if not item:
            raise ValueError("Catalog item not found")
        return item

    @staticmethod
    def _resolve_clinical_type(
        explicit: str | None, catalog_item: TreatmentCatalogItem | None, scope: str
    ) -> str:
        if catalog_item is not None and catalog_item.odontogram_mapping is not None:
            mapping: TreatmentOdontogramMapping = catalog_item.odontogram_mapping
            if explicit and explicit != mapping.odontogram_treatment_type:
                raise ValueError(
                    f"clinical_type={explicit!r} conflicts with catalog mapping "
                    f"{mapping.odontogram_treatment_type!r}"
                )
            return mapping.odontogram_treatment_type
        if explicit is None:
            if scope in ("global_mouth", "global_arch"):
                # Global treatments have no teeth to visualize, so no mapping is
                # required. Server-internal neutral type, mirroring 'migrated'
                # (migration_import) — not accepted as explicit API input.
                return "other"
            raise ValueError(
                "clinical_type is required when catalog item has no odontogram mapping"
            )
        return explicit

    @staticmethod
    def _build_teeth_inputs(
        tooth_numbers: list[int],
        teeth: list | None,
        common_surfaces: list[str] | None,
    ) -> list[dict]:
        """Normalize caller input into a list of dicts: [{tooth_number, role, surfaces}]."""
        if teeth:
            return [
                {
                    "tooth_number": t.tooth_number,
                    "role": t.role,
                    "surfaces": t.surfaces if t.surfaces is not None else common_surfaces,
                }
                for t in teeth
            ]
        return [
            {"tooth_number": n, "role": None, "surfaces": common_surfaces} for n in tooth_numbers
        ]

    @staticmethod
    def _assign_roles(teeth_inputs: list[dict], clinical_type: str) -> list[dict]:
        """For bridges, honor caller-supplied roles; auto-assign only when none set.

        Auto rule (fallback): sorted first+last = pillar, middle = pontic.
        Valid bridges allow cantilevers (1 pillar) and mid-span pillars —
        only enforce ≥1 pillar and reject all-pontic.
        """
        if clinical_type != "bridge":
            return teeth_inputs
        sorted_teeth = sorted(teeth_inputs, key=lambda x: x["tooth_number"])
        has_explicit = any(t.get("role") in ("pillar", "pontic") for t in sorted_teeth)
        if has_explicit:
            for t in sorted_teeth:
                if t.get("role") not in ("pillar", "pontic"):
                    t["role"] = "pontic"
        else:
            first_n = sorted_teeth[0]["tooth_number"]
            last_n = sorted_teeth[-1]["tooth_number"]
            for t in sorted_teeth:
                t["role"] = "pillar" if t["tooth_number"] in (first_n, last_n) else "pontic"
        if not any(t["role"] == "pillar" for t in sorted_teeth):
            raise ValueError("bridge requires at least one pillar tooth")
        return sorted_teeth

    @staticmethod
    async def _resolve_treatment_inputs(
        db: AsyncSession,
        clinic_id: UUID,
        catalog_item_id: UUID | None,
        clinical_type: str | None,
        scope: str,
        tooth_numbers: list[int],
        teeth: list | None,
        common_surfaces: list[str] | None,
    ) -> tuple[TreatmentCatalogItem | None, str, list[dict]]:
        catalog_item = (
            await TreatmentService._load_catalog_item(db, clinic_id, catalog_item_id)
            if catalog_item_id is not None
            else None
        )
        resolved_type = TreatmentService._resolve_clinical_type(clinical_type, catalog_item, scope)
        inputs = TreatmentService._assign_roles(
            TreatmentService._build_teeth_inputs(tooth_numbers, teeth, common_surfaces),
            resolved_type,
        )
        if (
            scope in ("tooth", "multi_tooth")
            and resolved_type in ATOMIC_MULTI_TOOTH_TYPES
            and len(inputs) < 2
        ):
            raise ValueError(f"clinical_type={resolved_type} requires at least 2 teeth")
        return catalog_item, resolved_type, inputs

    @staticmethod
    def _catalog_price(catalog_item: TreatmentCatalogItem, inputs: list[dict]) -> Decimal | None:
        return compute_price_snapshot(
            catalog_item, [PricingTooth(role=t["role"], surfaces=t["surfaces"]) for t in inputs]
        )

    @staticmethod
    async def preview_price(
        db: AsyncSession,
        clinic_id: UUID,
        catalog_item_id: UUID | None,
        clinical_type: str | None,
        scope: str,
        tooth_numbers: list[int],
        teeth: list | None,
        common_surfaces: list[str] | None,
    ) -> tuple[Decimal | None, dict[str, str] | None]:
        catalog_item, _, inputs = await TreatmentService._resolve_treatment_inputs(
            db,
            clinic_id,
            catalog_item_id,
            clinical_type,
            scope,
            tooth_numbers,
            teeth,
            common_surfaces,
        )
        if catalog_item is None:
            return None, None
        return TreatmentService._catalog_price(catalog_item, inputs), catalog_item.names

    # ----- write operations -----

    @staticmethod
    async def create(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        user_id: UUID,
        catalog_item_id: UUID | None,
        clinical_type: str | None,
        tooth_numbers: list[int],
        teeth: list | None,
        common_surfaces: list[str] | None,
        status: str,
        notes: str | None,
        budget_item_id: UUID | None,
        source_module: str,
        scope: str,
        arch: str | None = None,
        performed_by: UUID | None = None,
        treatment_id: UUID | None = None,
    ) -> Treatment:
        """Create a Treatment with its TreatmentTooth children.

        ``performed_by`` only applies to ``status="performed"``; ``user_id``
        stays the recorder.
        """
        now = datetime.now(UTC)

        (
            catalog_item,
            resolved_clinical_type,
            teeth_inputs,
        ) = await TreatmentService._resolve_treatment_inputs(
            db,
            clinic_id,
            catalog_item_id,
            clinical_type,
            scope,
            tooth_numbers,
            teeth,
            common_surfaces,
        )

        # 4. Compute snapshots.
        price_snapshot = None
        duration_snapshot = None
        vat_rate_snapshot = None
        if catalog_item is not None:
            price_snapshot = TreatmentService._catalog_price(catalog_item, teeth_inputs)
            duration_snapshot = compute_duration_snapshot(catalog_item, len(teeth_inputs))
            if catalog_item.vat_type_rel is not None:
                vat_rate_snapshot = catalog_item.vat_type_rel.rate

        # 5. Create Treatment header.
        is_performed = status == TreatmentStatus.PERFORMED.value
        performer_id = (
            await resolve_performer(db, clinic_id, user_id, performed_by) if is_performed else None
        )
        treatment = Treatment(
            id=treatment_id or uuid4(),
            clinic_id=clinic_id,
            patient_id=patient_id,
            clinical_type=resolved_clinical_type,
            scope=scope,
            arch=arch,
            catalog_item_id=catalog_item.id if catalog_item else None,
            status=status,
            recorded_at=now,
            performed_at=now if is_performed else None,
            performed_by=performer_id,
            performed_recorded_by=user_id if is_performed else None,
            price_snapshot=price_snapshot,
            duration_snapshot=duration_snapshot,
            vat_rate_snapshot=vat_rate_snapshot,
            budget_item_id=budget_item_id,
            notes=notes,
            source_module=source_module,
        )
        db.add(treatment)
        await db.flush()

        # 6. Create TreatmentTooth rows.
        for t in teeth_inputs:
            tooth_record = await OdontogramService.get_or_create_tooth_record(
                db, clinic_id, patient_id, t["tooth_number"], user_id
            )
            db.add(
                TreatmentTooth(
                    treatment_id=treatment.id,
                    tooth_record_id=tooth_record.id,
                    tooth_number=t["tooth_number"],
                    role=t["role"],
                    surfaces=t["surfaces"],
                )
            )
        await db.flush()

        # 7. Emit single event for the Treatment.
        await event_bus.publish(
            EventType.ODONTOGRAM_TREATMENT_ADDED,
            {
                "clinic_id": str(clinic_id),
                "patient_id": str(patient_id),
                "treatment_id": str(treatment.id),
                "clinical_type": treatment.clinical_type,
                "catalog_item_id": str(treatment.catalog_item_id)
                if treatment.catalog_item_id
                else None,
                "status": treatment.status,
                "tooth_numbers": [t["tooth_number"] for t in teeth_inputs],
                "budget_item_id": str(budget_item_id) if budget_item_id else None,
                "source_module": source_module,
                "created_by": str(user_id),
                "created_at": now.isoformat(),
            },
        )

        reloaded = await TreatmentService.get_treatment(db, clinic_id, treatment.id)
        assert reloaded is not None
        return reloaded

    @staticmethod
    async def update(
        db: AsyncSession,
        clinic_id: UUID,
        treatment_id: UUID,
        user_id: UUID,
        status: str | None = None,
        notes: str | None = None,
        surfaces: list[str] | None = None,
        performed_by: UUID | None = None,
    ) -> Treatment | None:
        treatment = await TreatmentService.get_treatment(db, clinic_id, treatment_id)
        if not treatment:
            return None
        old_status = treatment.status
        now = datetime.now(UTC)

        if status is not None and status != old_status:
            treatment.status = status
            if status == TreatmentStatus.PERFORMED.value:
                treatment.performed_at = now
                treatment.performed_by = await resolve_performer(
                    db, clinic_id, user_id, performed_by
                )
                treatment.performed_recorded_by = user_id
            await event_bus.publish(
                EventType.ODONTOGRAM_TREATMENT_STATUS_CHANGED,
                {
                    "clinic_id": str(clinic_id),
                    "patient_id": str(treatment.patient_id),
                    "treatment_id": str(treatment_id),
                    "clinical_type": treatment.clinical_type,
                    "old_status": old_status,
                    "new_status": status,
                    "budget_item_id": str(treatment.budget_item_id)
                    if treatment.budget_item_id
                    else None,
                    "changed_by": str(user_id),
                },
                db=db,
            )

        if notes is not None:
            treatment.notes = notes

        if surfaces is not None:
            for tooth in treatment.teeth:
                tooth.surfaces = list(surfaces)
            if treatment.catalog_item is not None:
                pricing_teeth = [
                    PricingTooth(role=t.role, surfaces=t.surfaces) for t in treatment.teeth
                ]
                treatment.price_snapshot = compute_price_snapshot(
                    treatment.catalog_item, pricing_teeth
                )
                treatment.duration_snapshot = compute_duration_snapshot(
                    treatment.catalog_item, len(treatment.teeth)
                )

        await db.flush()
        await db.refresh(treatment, ["performer", "recorder"])
        return treatment

    @staticmethod
    async def perform(
        db: AsyncSession,
        clinic_id: UUID,
        treatment_id: UUID,
        user_id: UUID,
        notes: str | None = None,
        publish_price: bool = True,
        refuse_if_performed: bool = True,
        performed_by: UUID | None = None,
        performer_fallbacks: Sequence[UUID | None] = (),
        price: Decimal | None = None,
    ) -> Treatment | None:
        """Mark a treatment performed.

        ``user_id`` is the recorder. The performer is ``performed_by`` when
        given (validated, see ``resolve_performer``), else the first usable
        ``performer_fallbacks`` entry, else the user.
        """
        # Lock the row and read the status as a column, not off a possibly
        # stale identity-map instance: two concurrent requests must not both
        # see ``planned``.
        current_status = (
            await db.execute(
                select(Treatment.status)
                .where(
                    Treatment.clinic_id == clinic_id,
                    Treatment.id == treatment_id,
                    Treatment.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if current_status is None:
            return None
        treatment = await TreatmentService.get_treatment(db, clinic_id, treatment_id)
        if not treatment:
            return None
        if refuse_if_performed and current_status == TreatmentStatus.PERFORMED.value:
            # A second ``performed`` event re-books revenue and stock, and the
            # write would overwrite who performed it and when (#891).
            raise TreatmentAlreadyPerformedError("Treatment is already performed")
        performer_id = await resolve_performer(
            db, clinic_id, user_id, performed_by, performer_fallbacks
        )
        old_status = treatment.status
        now = datetime.now(UTC)
        treatment.status = TreatmentStatus.PERFORMED.value
        treatment.performed_at = now
        treatment.performed_by = performer_id
        treatment.performed_recorded_by = user_id
        if price is not None:
            treatment.price_snapshot = price
        if notes:
            treatment.notes = notes
        await db.flush()
        # The relationships were loaded before the FKs changed.
        await db.refresh(treatment, ["performer", "recorder"])

        await event_bus.publish(
            EventType.ODONTOGRAM_TREATMENT_PERFORMED,
            {
                "clinic_id": str(clinic_id),
                "patient_id": str(treatment.patient_id),
                "treatment_id": str(treatment_id),
                "clinical_type": treatment.clinical_type,
                "treatment_name": (
                    (treatment.catalog_item.names or {}).get("es")
                    or (treatment.catalog_item.names or {}).get("en")
                    if treatment.catalog_item
                    else None
                ),
                "catalog_item_id": str(treatment.catalog_item_id)
                if treatment.catalog_item_id
                else None,
                "tooth_numbers": [t.tooth_number for t in treatment.teeth],
                "budget_item_id": str(treatment.budget_item_id)
                if treatment.budget_item_id
                else None,
                "performed_by": str(performer_id),
                "recorded_by": str(user_id),
                "performed_at": now.isoformat(),
                "previous_status": old_status,
                # Snapshot price so subscribers (e.g. payments earned
                # ledger) can attribute revenue without importing
                # odontogram models. `Treatment.price_snapshot` is the
                # frozen price of the whole treatment, every tooth included
                # (``compute_price_snapshot``): never multiply it again (#1014).
                # ``None`` means "revenue already attributed elsewhere"
                # (``publish_price=False``): treatment_plan finalizes a
                # sessioned item whose amounts were booked per-session.
                "unit_price": str(treatment.price_snapshot)
                if publish_price and treatment.price_snapshot is not None
                else None,
            },
            db=db,
        )
        return treatment

    @staticmethod
    async def delete(db: AsyncSession, clinic_id: UUID, treatment_id: UUID, user_id: UUID) -> bool:
        treatment = await TreatmentService.get_treatment(db, clinic_id, treatment_id)
        if not treatment:
            return False
        event_data = {
            "clinic_id": str(clinic_id),
            "patient_id": str(treatment.patient_id),
            "treatment_id": str(treatment_id),
            "clinical_type": treatment.clinical_type,
            "catalog_item_id": str(treatment.catalog_item_id)
            if treatment.catalog_item_id
            else None,
            "tooth_numbers": [t.tooth_number for t in treatment.teeth],
            "budget_item_id": str(treatment.budget_item_id) if treatment.budget_item_id else None,
            "deleted_by": str(user_id),
        }
        event_data["old_status"] = treatment.status
        treatment.deleted_at = datetime.now(UTC)
        await db.flush()
        # Transactional: payments un-books the treatment's earned row in this
        # same transaction (#896).
        await event_bus.publish(EventType.ODONTOGRAM_TREATMENT_DELETED, event_data, db=db)
        return True

    @staticmethod
    async def restore_planned(
        db: AsyncSession,
        clinic_id: UUID,
        treatment_ids: set[UUID],
        deleted_from: datetime,
        deleted_until: datetime,
    ) -> None:
        """Undo the soft delete of planned treatments removed in that interval (#1034).

        No event: a planned treatment booked nothing, so there is nothing to
        re-book when it comes back.
        """
        await db.execute(
            update(Treatment)
            .where(
                Treatment.id.in_(treatment_ids),
                Treatment.clinic_id == clinic_id,
                Treatment.status == TreatmentStatus.PLANNED.value,
                Treatment.deleted_at.between(deleted_from, deleted_until),
            )
            .values(deleted_at=None)
            .execution_options(synchronize_session="fetch")
        )

    # ----- performer reassignment (single + bulk + ledger listing) -----

    @staticmethod
    async def _user_display_names(db: AsyncSession, user_ids: set[UUID]) -> dict[UUID, str]:
        if not user_ids:
            return {}
        rows = await db.execute(
            select(User.id, User.first_name, User.last_name).where(User.id.in_(user_ids))
        )
        return {row[0]: f"{row[1]} {row[2]}".strip() for row in rows.all()}

    @staticmethod
    async def _lock_earned_entry(
        db: AsyncSession,
        clinic_id: UUID,
        treatment_id: UUID,
        source_session_id: UUID | None,
    ) -> dict | None:
        """Read and lock the exact ``patient_earned_entries`` row via SQL.

        Uses raw SQL ``text()`` so odontogram never imports payments models
        (preserving module isolation outside ``manifest.depends``).
        """
        if source_session_id is not None:
            result = await db.execute(
                text(
                    """
                    SELECT id, professional_id, description
                    FROM patient_earned_entries
                    WHERE clinic_id = :clinic_id
                      AND treatment_id = :treatment_id
                      AND source_session_id = :source_session_id
                    FOR UPDATE
                    """
                ),
                {
                    "clinic_id": str(clinic_id),
                    "treatment_id": str(treatment_id),
                    "source_session_id": str(source_session_id),
                },
            )
        else:
            result = await db.execute(
                text(
                    """
                    SELECT id, professional_id, description
                    FROM patient_earned_entries
                    WHERE clinic_id = :clinic_id
                      AND treatment_id = :treatment_id
                      AND source_session_id IS NULL
                    FOR UPDATE
                    """
                ),
                {
                    "clinic_id": str(clinic_id),
                    "treatment_id": str(treatment_id),
                },
            )
        row = result.mappings().first()
        return dict(row) if row is not None else None

    @staticmethod
    async def reassign_performer(
        db: AsyncSession,
        clinic_id: UUID,
        treatment_id: UUID,
        new_performed_by: UUID,
        changed_by: UUID,
        *,
        source_session_id: UUID | None = None,
        batch_id: UUID | None = None,
        _validated_performer: bool = False,
        _names_cache: dict[UUID, str] | None = None,
    ) -> tuple[Treatment | None, bool]:
        """Reassign the professional on a performed treatment or a single session.

        Returns ``(treatment, changed)``:
        - ``treatment is None`` when the treatment does not exist in ``clinic_id``.
        - ``changed is False`` when the target already has ``new_performed_by``
          (idempotent: no write, no event, no timeline entry).

        Rules:
        - ``source_session_id is None``: treatment must be ``performed``; updates
          ``Treatment.performed_by`` and publishes the event for the NULL-session
          earned row only (never touches sibling session rows or ``performed_recorded_by``).
        - ``source_session_id is not None``: updates ONLY that session's earned
          entry via the event; never touches ``Treatment.performed_by``, sibling
          sessions, ``performed_recorded_by``, or ``completed_by``.
        """
        if not _validated_performer:
            await resolve_performer(db, clinic_id, changed_by, new_performed_by)

        locked_status = (
            await db.execute(
                select(Treatment.status)
                .where(
                    Treatment.clinic_id == clinic_id,
                    Treatment.id == treatment_id,
                    Treatment.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if locked_status is None:
            return None, False

        treatment = await TreatmentService.get_treatment(db, clinic_id, treatment_id)
        if treatment is None:
            return None, False

        entry = await TreatmentService._lock_earned_entry(
            db, clinic_id, treatment_id, source_session_id
        )

        if source_session_id is not None:
            if entry is None:
                if locked_status != TreatmentStatus.PERFORMED.value:
                    raise TreatmentNotPerformedError("Treatment is not performed")
                raise EarnedEntryNotFoundError("Session earned entry not found")
            old_performed_by: UUID | None = entry["professional_id"]
            if old_performed_by == new_performed_by:
                return treatment, False
            session_description: str | None = entry.get("description")
        else:
            if locked_status != TreatmentStatus.PERFORMED.value:
                raise TreatmentNotPerformedError("Treatment is not performed")
            entry_prof: UUID | None = entry["professional_id"] if entry is not None else None
            if treatment.performed_by == new_performed_by and (
                entry is None or entry_prof == new_performed_by
            ):
                return treatment, False
            old_performed_by = (
                treatment.performed_by if treatment.performed_by != new_performed_by else entry_prof
            )
            treatment.performed_by = new_performed_by
            await db.flush()
            await db.refresh(treatment, ["performer", "recorder"])
            session_description = None

        needed_ids = {new_performed_by, changed_by}
        if old_performed_by is not None:
            needed_ids.add(old_performed_by)
        if _names_cache is not None:
            missing = needed_ids - _names_cache.keys()
            if missing:
                _names_cache.update(await TreatmentService._user_display_names(db, missing))
            names = _names_cache
        else:
            names = await TreatmentService._user_display_names(db, needed_ids)

        now = datetime.now(UTC)
        treatment_name = (
            catalog_name(treatment.catalog_item.names) if treatment.catalog_item else None
        )
        await event_bus.publish(
            EventType.ODONTOGRAM_TREATMENT_PERFORMER_CHANGED,
            {
                "clinic_id": str(clinic_id),
                "treatment_id": str(treatment.id),
                "source_session_id": str(source_session_id)
                if source_session_id is not None
                else None,
                "patient_id": str(treatment.patient_id),
                "old_performed_by": str(old_performed_by) if old_performed_by is not None else None,
                "new_performed_by": str(new_performed_by),
                "old_performed_by_name": names.get(old_performed_by)
                if old_performed_by is not None
                else None,
                "new_performed_by_name": names.get(new_performed_by),
                "changed_by": str(changed_by),
                "changed_by_name": names.get(changed_by),
                "treatment_name": treatment_name,
                "session_description": session_description,
                "batch_id": str(batch_id) if batch_id is not None else None,
                "occurred_at": now.isoformat(),
            },
            db=db,
        )
        return treatment, True

    @staticmethod
    async def bulk_reassign_performer(
        db: AsyncSession,
        clinic_id: UUID,
        items: Sequence[tuple[UUID, UUID | None]],
        new_performed_by: UUID,
        changed_by: UUID,
    ) -> tuple[UUID, int, int]:
        """Atomically reassign the performer for up to 200 ledger rows.

        Runs inside a savepoint (``db.begin_nested()``) so any invalid item
        (missing treatment, wrong clinic, non-performed treatment, missing
        session) rolls back every change and every event handler write.
        Returns ``(batch_id, updated_count, skipped_count)``.
        """
        await resolve_performer(db, clinic_id, changed_by, new_performed_by)
        batch_id = uuid4()
        names_cache: dict[UUID, str] = {}
        updated_count = 0
        skipped_count = 0

        async with db.begin_nested():
            for treatment_id, source_session_id in items:
                treatment, changed = await TreatmentService.reassign_performer(
                    db=db,
                    clinic_id=clinic_id,
                    treatment_id=treatment_id,
                    new_performed_by=new_performed_by,
                    changed_by=changed_by,
                    source_session_id=source_session_id,
                    batch_id=batch_id,
                    _validated_performer=True,
                    _names_cache=names_cache,
                )
                if treatment is None:
                    raise EarnedEntryNotFoundError(f"Treatment {treatment_id} not found")
                if changed:
                    updated_count += 1
                else:
                    skipped_count += 1

        logger.info(
            "odontogram.bulk_reassign_performer batch_id=%s clinic_id=%s "
            "changed_by=%s performed_by=%s updated=%d skipped=%d total=%d",
            batch_id,
            clinic_id,
            changed_by,
            new_performed_by,
            updated_count,
            skipped_count,
            len(items),
        )
        return batch_id, updated_count, skipped_count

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
    ) -> tuple[list[dict], int]:
        """List production ledger rows (one row per session) for bulk reassignment.

        Reads ``patient_earned_entries`` and ``appointments`` via SQL ``text()``
        to preserve module isolation outside ``odontogram.manifest.depends``.
        """
        zone = await clinic_zone_for(db, clinic_id)
        where_clauses = [
            "pe.clinic_id = :clinic_id",
            "t.clinic_id = :clinic_id",
            "t.deleted_at IS NULL",
            "p.clinic_id = :clinic_id",
        ]
        params: dict[str, object] = {"clinic_id": str(clinic_id)}

        if performed_by is not None:
            if performed_by in ("non_professional", "non-professional"):
                where_clauses.append(
                    "(pe.professional_id IS NULL OR cm.id IS NULL "
                    "OR cm.is_professional IS NOT TRUE OR u.is_active IS NOT TRUE)"
                )
            elif performed_by in ("unassigned", "none"):
                where_clauses.append("pe.professional_id IS NULL")
            else:
                try:
                    prof_uuid = UUID(performed_by)
                except ValueError as exc:
                    raise ValueError(f"Invalid performed_by filter: {performed_by}") from exc
                where_clauses.append("pe.professional_id = :performed_by_uuid")
                params["performed_by_uuid"] = str(prof_uuid)

        if date_from is not None:
            dt_from, _ = clinic_day_range(zone, date_from, date_from)
            where_clauses.append("pe.performed_at >= :dt_from")
            params["dt_from"] = dt_from

        if date_to is not None:
            _, dt_to = clinic_day_range(zone, date_to, date_to)
            where_clauses.append("pe.performed_at < :dt_to")
            params["dt_to"] = dt_to

        if patient_id is not None:
            where_clauses.append("pe.patient_id = :patient_id")
            params["patient_id"] = str(patient_id)

        where_sql = " AND ".join(where_clauses)
        from_sql = """
            FROM patient_earned_entries pe
            JOIN treatments t ON t.id = pe.treatment_id
            JOIN patients p ON p.id = pe.patient_id
            LEFT JOIN treatment_catalog_items ci
              ON ci.id = COALESCE(pe.catalog_item_id, t.catalog_item_id)
            LEFT JOIN users u ON u.id = pe.professional_id
            LEFT JOIN clinic_memberships cm
              ON cm.user_id = pe.professional_id AND cm.clinic_id = pe.clinic_id
        """

        total = (
            await db.execute(
                text(f"SELECT COUNT(*) {from_sql} WHERE {where_sql}"),
                params,
            )
        ).scalar() or 0

        if total == 0:
            return [], 0

        offset = (page - 1) * page_size
        page_params = {**params, "limit": page_size, "offset": offset}
        rows = (
            (
                await db.execute(
                    text(
                        f"""
                    SELECT
                        pe.id AS earned_entry_id,
                        pe.treatment_id,
                        pe.source_session_id,
                        pe.patient_id,
                        p.first_name AS patient_first_name,
                        p.last_name AS patient_last_name,
                        ci.names AS catalog_names,
                        t.clinical_type,
                        pe.description AS session_description,
                        pe.performed_at,
                        pe.professional_id,
                        u.first_name AS prof_first_name,
                        u.last_name AS prof_last_name,
                        (cm.is_professional IS TRUE AND u.is_active IS TRUE)
                            AS prof_is_professional
                    {from_sql}
                    WHERE {where_sql}
                    ORDER BY pe.performed_at DESC, pe.id DESC
                    LIMIT :limit OFFSET :offset
                    """
                    ),
                    page_params,
                )
            )
            .mappings()
            .all()
        )

        # Compute appointment-based suggestions for all (patient_id, clinic_day)
        # pairs on this page in a single batched query.
        row_days: list[date] = []
        patient_ids_set: set[str] = set()
        for r in rows:
            local_day = r["performed_at"].astimezone(zone).date()
            row_days.append(local_day)
            patient_ids_set.add(str(r["patient_id"]))

        suggestions: dict[tuple[UUID, date], tuple[UUID, str] | None] = {}
        if rows:
            min_day = min(row_days)
            max_day = max(row_days)
            appt_start, appt_end = clinic_day_range(zone, min_day, max_day)
            appt_rows = (
                (
                    await db.execute(
                        text(
                            """
                        SELECT
                            a.patient_id,
                            a.start_time,
                            a.professional_id,
                            au.first_name AS prof_first_name,
                            au.last_name AS prof_last_name,
                            (acm.is_professional IS TRUE AND au.is_active IS TRUE)
                                AS is_valid_prof
                        FROM appointments a
                        JOIN users au ON au.id = a.professional_id
                        LEFT JOIN clinic_memberships acm
                          ON acm.user_id = a.professional_id AND acm.clinic_id = a.clinic_id
                        WHERE a.clinic_id = :clinic_id
                          AND a.patient_id = ANY(CAST(:patient_ids AS uuid[]))
                          AND a.status != 'cancelled'
                          AND a.start_time >= :appt_start
                          AND a.start_time < :appt_end
                        """
                        ),
                        {
                            "clinic_id": str(clinic_id),
                            "patient_ids": list(patient_ids_set),
                            "appt_start": appt_start,
                            "appt_end": appt_end,
                        },
                    )
                )
                .mappings()
                .all()
            )

            grouped: dict[tuple[UUID, date], list[dict]] = defaultdict(list)
            for a in appt_rows:
                a_day = a["start_time"].astimezone(zone).date()
                grouped[(a["patient_id"], a_day)].append(dict(a))

            for key, appts in grouped.items():
                if len(appts) == 1 and appts[0]["is_valid_prof"]:
                    full_name = (
                        f"{appts[0]['prof_first_name'] or ''} {appts[0]['prof_last_name'] or ''}"
                    ).strip()
                    suggestions[key] = (appts[0]["professional_id"], full_name)
                else:
                    suggestions[key] = None

        items: list[dict] = []
        for r, local_day in zip(rows, row_days, strict=True):
            patient_name = (
                f"{r['patient_first_name'] or ''} {r['patient_last_name'] or ''}"
            ).strip()
            cat_names = r["catalog_names"] if isinstance(r["catalog_names"], dict) else None
            t_name = catalog_name(cat_names) or r["clinical_type"]
            prof_name = (
                f"{r['prof_first_name'] or ''} {r['prof_last_name'] or ''}".strip() or None
                if r["professional_id"] is not None
                else None
            )
            suggestion = suggestions.get((r["patient_id"], local_day))
            items.append(
                {
                    "earned_entry_id": r["earned_entry_id"],
                    "treatment_id": r["treatment_id"],
                    "source_session_id": r["source_session_id"],
                    "patient_id": r["patient_id"],
                    "patient_name": patient_name,
                    "treatment_name": t_name,
                    "clinical_type": r["clinical_type"],
                    "session_description": r["session_description"],
                    "performed_at": r["performed_at"],
                    "performed_by": r["professional_id"],
                    "performed_by_name": prof_name,
                    "performed_by_is_professional": bool(r["prof_is_professional"]),
                    "suggested_professional_id": suggestion[0] if suggestion else None,
                    "suggested_professional_name": suggestion[1] if suggestion else None,
                }
            )

        return items, int(total)
