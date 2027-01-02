"""Printable daily sheet of one professional's appointments.

The sheet always carries time and patient, plus the scheduled
treatment (switchable). Three optional blocks add data for the consultation:

* ``notes``: appointment notes (clinical_notes),
* ``last_treatment``: the patient's latest performed treatment (odontogram),
* ``ortho``: orthodontic instalments done / total (orthodontics).

``agenda`` cannot import clinical_notes or orthodontics (they depend on
it), so those two blocks come from providers that register at boot, the
same inversion as ``planned_work``. Every block is gated by the permission
its own screen uses: the sheet never prints more than the user can see on
screen, and a block the caller may not read is refused (403) even when the
request is forged.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.rbac import has_permission_for
from app.core.patient_access import Action
from app.core.plugins import module_registry
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.odontogram.constants import TREATMENTS_BY_CATEGORY, TreatmentClinicalCategory
from app.modules.odontogram.models import Treatment

from .models import Appointment
from .schemas import AppointmentResponse
from .service import AppointmentService
from .tz import get_clinic_tz

if TYPE_CHECKING:
    from app.core.auth.dependencies import ClinicContext

OPTIONAL_FIELDS: tuple[str, ...] = ("notes", "last_treatment", "ortho")
MIN_GAP_MINUTES = 15
MAX_LAST_TREATMENTS = 3
_DIAGNOSTIC_CATEGORY = TreatmentClinicalCategory.DIAGNOSTICO.value
_DIAGNOSTIC_TYPES: tuple[str, ...] = tuple(TREATMENTS_BY_CATEGORY[_DIAGNOSTIC_CATEGORY])


@dataclass(frozen=True)
class DaySheetLine:
    """One printed line of an optional block."""

    text: str
    approximate: bool = False


@runtime_checkable
class DaySheetProvider(Protocol):
    key: str
    permission: str

    async def collect(
        self,
        db: AsyncSession,
        clinic_id: UUID,
        appointments: Sequence[Appointment],
        *,
        lang: str,
        day_start: datetime,
    ) -> dict[UUID, list[DaySheetLine]]:
        """Lines per appointment id. Must be clinic-scoped."""
        ...


class DaySheetRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, DaySheetProvider] = {}

    def register(self, provider: DaySheetProvider) -> None:
        self._providers[provider.key] = provider  # idempotent per key

    def get(self, key: str) -> DaySheetProvider | None:
        return self._providers.get(key)


day_sheet_registry = DaySheetRegistry()


class LastTreatmentProvider:
    """Latest performed treatment per patient, from the odontogram."""

    key = "last_treatment"
    permission = "odontogram.read"
    access_resource = "odontogram"

    async def collect(
        self,
        db: AsyncSession,
        clinic_id: UUID,
        appointments: Sequence[Appointment],
        *,
        lang: str,
        day_start: datetime,
    ) -> dict[UUID, list[DaySheetLine]]:
        patient_ids = {a.patient_id for a in appointments if a.patient_id}
        if not patient_ids:
            return {}
        tz = day_start.tzinfo
        is_diagnostic_catalog = exists().where(
            TreatmentCatalogItem.id == Treatment.catalog_item_id,
            TreatmentCategory.id == TreatmentCatalogItem.category_id,
            TreatmentCategory.key == _DIAGNOSTIC_CATEGORY,
        )
        base = (
            Treatment.clinic_id == clinic_id,
            Treatment.patient_id.in_(patient_ids),
            Treatment.status == "performed",
            Treatment.deleted_at.is_(None),
            Treatment.performed_at.is_not(None),
            Treatment.performed_at < day_start,
            Treatment.clinical_type.not_in(_DIAGNOSTIC_TYPES),
            ~is_diagnostic_catalog,
        )
        latest = dict(
            (
                await db.execute(
                    select(Treatment.patient_id, func.max(Treatment.performed_at))
                    .where(*base)
                    .group_by(Treatment.patient_id)
                )
            ).all()
        )
        if not latest:
            return {}
        windows = []
        for patient_id, moment in latest.items():
            local = moment.astimezone(tz)
            start = datetime.combine(local.date(), time.min, tz)
            windows.append(
                and_(
                    Treatment.patient_id == patient_id,
                    Treatment.performed_at >= start,
                    Treatment.performed_at < start + timedelta(days=1),
                )
            )
        rows = (
            (
                await db.execute(
                    select(Treatment)
                    .options(selectinload(Treatment.catalog_item), selectinload(Treatment.teeth))
                    .where(*base, or_(*windows))
                    .order_by(Treatment.performed_at.desc())
                )
            )
            .scalars()
            .all()
        )
        per_patient: dict[UUID, list[Treatment]] = {}
        for row in rows:
            per_patient.setdefault(row.patient_id, []).append(row)
        out: dict[UUID, list[DaySheetLine]] = {}
        for appointment in appointments:
            treatments = per_patient.get(appointment.patient_id or UUID(int=0))
            if not treatments:
                continue
            when = latest[appointment.patient_id].astimezone(tz)
            names = [
                label
                for item in treatments[:MAX_LAST_TREATMENTS]
                if (label := _treatment_label(item, lang))
            ]
            extra = len(treatments) - MAX_LAST_TREATMENTS
            if extra > 0:
                names.append(f"+{extra}")
            text = " · ".join([when.strftime("%d/%m/%Y"), *([", ".join(names)] if names else [])])
            out[appointment.id] = [
                DaySheetLine(
                    text=text,
                    approximate=any(t.source_module == "migration_import" for t in treatments),
                )
            ]
        return out


def _label(names: dict[str, str] | None, code: str | None, lang: str) -> str:
    names = names or {}
    short = lang.split("-")[0]
    return (
        names.get(lang)
        or names.get(short)
        or names.get("es")
        or names.get("en")
        or next(iter(names.values()), None)
        or code
        or ""
    )


def _treatment_label(treatment: Treatment, lang: str) -> str:
    item = treatment.catalog_item
    label = _label(item.names if item else None, item.internal_code if item else None, lang)
    if not label and treatment.clinical_type:
        label = treatment.clinical_type.replace("_", " ").capitalize()
    teeth = ", ".join(str(t.tooth_number) for t in treatment.teeth)
    return f"{label} {teeth}".strip() if teeth else label


day_sheet_registry.register(LastTreatmentProvider())


class DaySheetRow(BaseModel):
    kind: str  # "appointment" | "gap"
    start: datetime
    end: datetime
    duration_minutes: int
    appointment_id: UUID | None = None
    patient_name: str | None = None
    age: int | None = None
    status: str | None = None
    treatments: list[str] = []
    extras: dict[str, list[dict[str, Any]]] = {}


class DaySheetProfessional(BaseModel):
    professional_id: UUID
    name: str
    rows: list[DaySheetRow]
    appointment_count: int


class DaySheetFieldInfo(BaseModel):
    key: str
    available: bool  # the module that supplies it is installed
    allowed: bool  # the caller's role may read it
    permission: str


class DaySheet(BaseModel):
    date: date
    fields: list[str]
    # False when the caller left the scheduled-treatment column out of the sheet.
    show_treatment: bool = True
    # True when the activity journal is installed, i.e. who printed is stored.
    print_recorded: bool = False
    professionals: list[DaySheetProfessional]


class DaySheetPermissionError(Exception):
    def __init__(self, permission: str):
        super().__init__(f"Permission denied: {permission}")
        self.permission = permission


class DaySheetFieldError(Exception):
    pass


def _age(born: date | None, on: date) -> int | None:
    if born is None:
        return None
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


class DaySheetService:
    @staticmethod
    async def field_info(db: AsyncSession, ctx: ClinicContext) -> list[DaySheetFieldInfo]:
        info = []
        for key in OPTIONAL_FIELDS:
            provider = day_sheet_registry.get(key)
            permission = provider.permission if provider else ""
            allowed = bool(provider) and await has_permission_for(
                db, ctx.clinic_id, ctx.role, permission
            )
            info.append(
                DaySheetFieldInfo(
                    key=key, available=provider is not None, allowed=allowed, permission=permission
                )
            )
        return info

    @staticmethod
    async def build(
        db: AsyncSession,
        ctx: ClinicContext,
        *,
        day: date,
        professional_id: UUID | None,
        fields: Sequence[str],
        lang: str,
        show_treatment: bool = True,
        record_access=None,
        access_action: Action = "view",
    ) -> DaySheet:
        wanted = [k for k in OPTIONAL_FIELDS if k in set(fields)]
        unknown = set(fields) - set(OPTIONAL_FIELDS)
        if unknown:
            raise DaySheetFieldError(f"Unknown field: {sorted(unknown)[0]}")
        providers: dict[str, DaySheetProvider] = {}
        for key in wanted:
            provider = day_sheet_registry.get(key)
            if provider is None:
                raise DaySheetFieldError(f"Field not available: {key}")
            if not await has_permission_for(db, ctx.clinic_id, ctx.role, provider.permission):
                raise DaySheetPermissionError(provider.permission)
            providers[key] = provider

        tz = await get_clinic_tz(db, ctx.clinic_id)
        day_start = datetime.combine(day, time.min, tz)
        day_end = day_start + timedelta(days=1)
        appointments, _ = await AppointmentService.list_appointments(
            db,
            ctx.clinic_id,
            day_start,
            day_end - timedelta(microseconds=1),
            professional_id=professional_id,
            page_size=500,
        )
        appointments = [a for a in appointments if a.status != "cancelled"]
        extras: dict[str, dict[UUID, list[DaySheetLine]]] = {}
        for key, provider in providers.items():
            collected = await provider.collect(
                db, ctx.clinic_id, appointments, lang=lang, day_start=day_start
            )
            extras[key] = collected
            resource = getattr(provider, "access_resource", None)
            if record_access is not None and resource:
                audited_patients = sorted(
                    {
                        a.patient_id
                        for a in appointments
                        if a.patient_id is not None and collected.get(a.id)
                    },
                    key=str,
                )
                for patient_id in audited_patients:
                    await record_access(patient_id, resource, action=access_action)

        by_professional: dict[UUID, list[Appointment]] = {}
        for appointment in appointments:
            by_professional.setdefault(appointment.professional_id, []).append(appointment)

        sheets = []
        for pid, items in by_professional.items():
            professional = items[0].professional
            name = f"{professional.first_name} {professional.last_name}".strip()
            items.sort(key=lambda a: a.start_time)
            rows: list[DaySheetRow] = []
            previous_end: datetime | None = None
            for appointment in items:
                start = appointment.start_time.astimezone(tz)
                end = appointment.end_time.astimezone(tz)
                if previous_end is not None:
                    gap = int((start - previous_end).total_seconds() // 60)
                    if gap >= MIN_GAP_MINUTES:
                        rows.append(
                            DaySheetRow(
                                kind="gap",
                                start=previous_end,
                                end=start,
                                duration_minutes=gap,
                            )
                        )
                previous_end = max(previous_end, end) if previous_end else end
                patient = appointment.patient
                response = AppointmentResponse.model_validate(appointment)
                names = []
                for tr in response.treatments:
                    label = _label(tr.names, tr.internal_code, lang)
                    names.append(f"{label} ({tr.tooth_number})" if tr.tooth_number else label)
                if appointment.treatment_type and appointment.treatment_type not in names:
                    names.append(appointment.treatment_type)
                rows.append(
                    DaySheetRow(
                        kind="appointment",
                        start=start,
                        end=end,
                        duration_minutes=int((end - start).total_seconds() // 60),
                        appointment_id=appointment.id,
                        patient_name=(
                            f"{patient.first_name} {patient.last_name}".strip() if patient else None
                        ),
                        age=_age(patient.date_of_birth, day) if patient else None,
                        status=appointment.status,
                        treatments=names if show_treatment else [],
                        extras={
                            key: [
                                {"text": line.text, "approximate": line.approximate}
                                for line in extras[key].get(appointment.id, [])
                            ]
                            for key in wanted
                        },
                    )
                )
            sheets.append(
                DaySheetProfessional(
                    professional_id=pid,
                    name=name,
                    rows=rows,
                    appointment_count=len(items),
                )
            )
        sheets.sort(key=lambda s: s.name.lower())
        return DaySheet(
            date=day,
            fields=wanted,
            show_treatment=show_treatment,
            print_recorded=module_registry.is_active("activity_journal"),
            professionals=sheets,
        )
