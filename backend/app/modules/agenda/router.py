"""Agenda HTTP surface: appointments + cabinets.

Mounts at ``/api/v1/agenda/*``. Appointments use the
``agenda.appointments.*`` namespace and cabinets ``agenda.cabinets.*``
(Etapa B.2 chunk 3 gave them their own table and namespace; they no
longer gate on ``admin.clinic.write``).

One route gates outside this module's namespace on purpose: the
visit-note PATCH on ``/appointment-treatments/{id}`` requires
``clinical_notes.notes.write`` — see its docstring and issue #60.
"""

from datetime import date as date_type
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.router import limiter
from app.core.patient_access import Action, RecordPatientAccess
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.database import get_db
from app.modules.odontogram.models import Treatment
from app.modules.patients.models import Patient
from app.modules.patients.service import visit_events

from .checkin import (
    CheckinSource,
    CheckinTokenError,
    build_checkin_url,
    mint_checkin_token,
    render_checkin_qr,
    verify_checkin_token,
)
from .day_sheet import (
    DaySheet,
    DaySheetFieldError,
    DaySheetFieldInfo,
    DaySheetPermissionError,
    DaySheetService,
)
from .day_sheet_pdf import DaySheetPDFService
from .kanban_service import KanbanDayService
from .models import Appointment
from .schemas import (
    AppointmentCabinetAssignment,
    AppointmentCabinetEventResponse,
    AppointmentCreate,
    AppointmentResponse,
    AppointmentStatusEventResponse,
    AppointmentStatusTransition,
    AppointmentTreatmentNoteUpdate,
    AppointmentTreatmentResponse,
    AppointmentUpdate,
    CabinetCreate,
    CabinetResponse,
    CabinetUpdate,
    CheckinResultResponse,
    CheckinTokenResponse,
    KanbanDaySnapshot,
    ProfessionalAppointmentDay,
    ProfessionalVisitBatchUpdate,
    ProfessionalVisitResponse,
)
from .service import (
    AlreadyInStateError,
    AppointmentService,
    CabinetRequiredError,
    CabinetService,
    CheckinWindowError,
    InvalidTransitionError,
    PatientNotFoundError,
)
from .tz import safe_zone
from .visit_service import (
    InvalidVisitRangeError,
    ProfessionalNotFoundError,
    ProfessionalVisitService,
)

router = APIRouter()


def _localize(response: AppointmentResponse, ctx: ClinicContext) -> AppointmentResponse:
    """Serialize start/end in the clinic timezone (issue #161).

    Wall-clock consumers (the calendar grid slices the ISO string) and
    instant consumers (``new Date()`` on the dashboard) then both render
    the hour the receptionist picked. Audit timestamps stay UTC.
    """
    tz = safe_zone(ctx.clinic.timezone)
    response.start_time = response.start_time.astimezone(tz)
    response.end_time = response.end_time.astimezone(tz)
    return response


# --- Daily sheet --------------------------------------------------------


def _parse_sheet_fields(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


async def _build_day_sheet(
    ctx: ClinicContext,
    db: AsyncSession,
    day: date_type,
    professional_id: UUID | None,
    fields: str | None,
    lang: str,
    show_treatment: bool = True,
    record_access: RecordPatientAccess | None = None,
    access_action: Action = "view",
) -> DaySheet:
    try:
        return await DaySheetService.build(
            db,
            ctx,
            day=day,
            professional_id=professional_id,
            fields=_parse_sheet_fields(fields),
            lang=lang,
            show_treatment=show_treatment,
            record_access=record_access,
            access_action=access_action,
        )
    except DaySheetPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except DaySheetFieldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/day-sheet/fields", response_model=ApiResponse[list[DaySheetFieldInfo]])
async def get_day_sheet_fields(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[DaySheetFieldInfo]]:
    """Optional blocks of the daily sheet and which of them the caller may print."""
    return ApiResponse(data=await DaySheetService.field_info(db, ctx))


@router.get("/day-sheet", response_model=ApiResponse[DaySheet])
async def get_day_sheet(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    day: date_type = Query(..., alias="date"),
    professional_id: UUID | None = None,
    fields: str | None = Query(default=None, description="Comma-separated optional blocks"),
    treatment: bool = Query(default=True, description="Include the scheduled treatment column"),
    lang: str = Query(default="es", max_length=10),
) -> ApiResponse[DaySheet]:
    """Appointments of one day (clinic calendar) per professional, for the screen preview."""
    return ApiResponse(
        data=await _build_day_sheet(
            ctx,
            db,
            day,
            professional_id,
            fields,
            lang,
            treatment,
            record_access=record_access,
            access_action="view",
        )
    )


@router.get("/day-sheet.pdf")
async def get_day_sheet_pdf(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    day: date_type = Query(..., alias="date"),
    professional_id: UUID | None = None,
    fields: str | None = Query(default=None, description="Comma-separated optional blocks"),
    treatment: bool = Query(default=True, description="Include the scheduled treatment column"),
    lang: str = Query(default="es", max_length=10),
) -> Response:
    """The same sheet as a PDF; printing it is recorded (who, day, blocks, count)."""
    from datetime import UTC, datetime

    from app.core.events import EventType, event_bus

    sheet = await _build_day_sheet(
        ctx,
        db,
        day,
        professional_id,
        fields,
        lang,
        treatment,
        record_access=record_access,
        access_action="download",
    )
    printed_at = datetime.now(safe_zone(ctx.clinic.timezone))
    try:
        pdf = DaySheetPDFService.generate_pdf(
            ctx.clinic,
            sheet,
            locale=lang,
            printed_by=f"{ctx.user.first_name} {ctx.user.last_name}".strip(),
            printed_at=printed_at,
        )
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="PDF generation unavailable"
        ) from exc
    await event_bus.publish(
        EventType.AGENDA_DAY_SHEET_PRINTED,
        {
            "clinic_id": str(ctx.clinic_id),
            "user_id": str(ctx.user_id),
            "date": day.isoformat(),
            "professional_ids": [str(p.professional_id) for p in sheet.professionals],
            "fields": sheet.fields,
            "show_treatment": sheet.show_treatment,
            "appointment_count": sum(p.appointment_count for p in sheet.professionals),
            "occurred_at": datetime.now(UTC).isoformat(),
        },
        db=db,
    )
    await db.commit()
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="day-sheet-{day.isoformat()}.pdf"',
            "Cache-Control": "no-store",
        },
    )


class LastVisitProfessional(BaseModel):
    first_name: str
    last_name: str


class LastVisitResponse(BaseModel):
    source: Literal["appointment", "treatment"]
    id: UUID
    visited_at: datetime
    professional: LastVisitProfessional | None
    treatment_type: str | None = None


@router.get(
    "/patients/{patient_id}/last-visit", response_model=ApiResponse[LastVisitResponse | None]
)
async def get_last_visit(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[LastVisitResponse | None]:
    """Most recent eligible visit, preferring appointments on a timestamp tie."""
    patient_exists = await db.scalar(
        select(Patient.id).where(Patient.id == patient_id, Patient.clinic_id == ctx.clinic_id)
    )
    if patient_exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")
    events = visit_events(ctx.clinic_id)
    event = (
        await db.execute(
            select(events)
            .where(events.c.patient_id == patient_id)
            .order_by(events.c.visited_at.desc(), events.c.source.asc(), events.c.event_id.asc())
            .limit(1)
        )
    ).first()
    if event is None:
        return ApiResponse(data=None)
    if event.source == "appointment":
        item = (
            await db.execute(
                select(Appointment)
                .options(selectinload(Appointment.professional))
                .where(Appointment.id == event.event_id, Appointment.clinic_id == ctx.clinic_id)
            )
        ).scalar_one()
        professional = item.professional
        treatment_type = item.treatment_type
    else:
        item = (
            await db.execute(
                select(Treatment)
                .options(selectinload(Treatment.performer))
                .where(Treatment.id == event.event_id, Treatment.clinic_id == ctx.clinic_id)
            )
        ).scalar_one()
        professional = item.performer
        treatment_type = None
    return ApiResponse(
        data=LastVisitResponse(
            source=event.source,
            id=event.event_id,
            visited_at=event.visited_at.astimezone(safe_zone(ctx.clinic.timezone)),
            professional=LastVisitProfessional(
                first_name=professional.first_name, last_name=professional.last_name
            )
            if professional
            else None,
            treatment_type=treatment_type,
        )
    )


# --- Appointments -------------------------------------------------------


@router.get("/appointments", response_model=PaginatedApiResponse[AppointmentResponse])
async def list_appointments(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    cabinet: str | None = None,
    professional_id: UUID | None = None,
    patient_id: UUID | None = None,
    appointment_status: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
) -> PaginatedApiResponse[AppointmentResponse]:
    """List appointments with filters.

    ``order`` sorts by ``start_time`` — ``desc`` lets "most recent
    first" consumers (e.g. the patient last-visit card) fetch one page
    of one instead of paging to the tail.
    """
    appointments, total = await AppointmentService.list_appointments(
        db,
        ctx.clinic_id,
        start_date,
        end_date,
        cabinet,
        professional_id,
        appointment_status,
        page,
        page_size,
        patient_id=patient_id,
        order=order,
    )
    return PaginatedApiResponse(
        data=[_localize(AppointmentResponse.model_validate(a), ctx) for a in appointments],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/appointments",
    response_model=ApiResponse[AppointmentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_appointment(
    data: AppointmentCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentResponse]:
    """Create a new appointment."""
    try:
        appointment = await AppointmentService.create_appointment(
            db,
            ctx.clinic_id,
            data.model_dump(exclude_unset=True),
            created_by=ctx.user_id,
        )
    except PatientNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except IntegrityError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Time slot is already occupied",
        ) from e

    return ApiResponse(data=_localize(AppointmentResponse.model_validate(appointment), ctx))


@router.get("/appointments/{appointment_id}.ics")
async def export_appointment_ics(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Export one appointment as an RFC 5545 ``.ics`` file (#129).

    Lets a patient or professional drop the appointment into Google
    Calendar / Apple Calendar / Outlook. Timestamps go out in UTC.
    Registered before the plain ``/{appointment_id}`` route: starlette
    matches routes in order and ``{appointment_id}`` (``[^/]+``) would
    swallow the ``.ics`` suffix into the UUID and 422.
    """
    from .ics import build_appointment_ics

    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    return Response(
        content=build_appointment_ics(appointment, ctx.clinic),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="appointment-{appointment.id}.ics"'},
    )


@router.get("/appointments/{appointment_id}", response_model=ApiResponse[AppointmentResponse])
async def get_appointment(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentResponse]:
    """Get an appointment by ID, including the status audit trail."""
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    events = await AppointmentService.list_status_events(db, ctx.clinic_id, appointment.id)
    response = _localize(AppointmentResponse.model_validate(appointment), ctx)
    response.history = [AppointmentStatusEventResponse.model_validate(e) for e in events]
    return ApiResponse(data=response)


@router.put("/appointments/{appointment_id}", response_model=ApiResponse[AppointmentResponse])
async def update_appointment(
    appointment_id: UUID,
    data: AppointmentUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentResponse]:
    """Update an appointment."""
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )

    try:
        appointment = await AppointmentService.update_appointment(
            db,
            appointment,
            data.model_dump(exclude_unset=True),
            changed_by=ctx.user_id,
        )
    except PatientNotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except IntegrityError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Time slot is already occupied",
        ) from e

    return ApiResponse(data=_localize(AppointmentResponse.model_validate(appointment), ctx))


@router.delete("/appointments/{appointment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_appointment(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Cancel an appointment."""
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    try:
        await AppointmentService.cancel_appointment(db, appointment, changed_by=ctx.user_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e


@router.post(
    "/appointments/{appointment_id}/transitions",
    response_model=ApiResponse[AppointmentResponse],
)
async def transition_appointment(
    appointment_id: UUID,
    data: AppointmentStatusTransition,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentResponse]:
    """Advance (or cancel) an appointment's status.

    Returns the full appointment with its ``history`` populated so the
    frontend can update the detail view in one round-trip.
    """
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    try:
        await AppointmentService.transition(
            db, appointment, data.to_status, changed_by=ctx.user_id, note=data.note
        )
    except AlreadyInStateError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        ) from e
    except CabinetRequiredError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except InvalidTransitionError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e

    events = await AppointmentService.list_status_events(db, ctx.clinic_id, appointment.id)
    response = _localize(AppointmentResponse.model_validate(appointment), ctx)
    response.history = [AppointmentStatusEventResponse.model_validate(e) for e in events]
    return ApiResponse(data=response)


@router.get(
    "/appointments/{appointment_id}/transitions",
    response_model=ApiResponse[list[AppointmentStatusEventResponse]],
)
async def list_appointment_transitions(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[AppointmentStatusEventResponse]]:
    """Return the full status audit trail for an appointment (asc)."""
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    events = await AppointmentService.list_status_events(db, ctx.clinic_id, appointment.id)
    return ApiResponse(data=[AppointmentStatusEventResponse.model_validate(e) for e in events])


@router.patch(
    "/appointments/{appointment_id}/cabinet",
    response_model=ApiResponse[AppointmentResponse],
)
async def assign_appointment_cabinet(
    appointment_id: UUID,
    data: AppointmentCabinetAssignment,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentResponse]:
    """Assign, reassign, or (with ``cabinet_id=null``) unassign a cabinet.

    Returns the updated appointment with its cabinet history populated so
    the frontend can update the detail view in one round-trip.
    """
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    try:
        await AppointmentService.assign_cabinet(
            db,
            appointment,
            data.cabinet_id,
            changed_by=ctx.user_id,
            note=data.note,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    except IntegrityError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Time slot is already occupied in that cabinet",
        ) from e

    events = await AppointmentService.list_cabinet_events(db, ctx.clinic_id, appointment.id)
    response = _localize(AppointmentResponse.model_validate(appointment), ctx)
    response.cabinet_history = [AppointmentCabinetEventResponse.model_validate(e) for e in events]
    return ApiResponse(data=response)


@router.get(
    "/appointments/{appointment_id}/cabinet-history",
    response_model=ApiResponse[list[AppointmentCabinetEventResponse]],
)
async def list_appointment_cabinet_history(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[AppointmentCabinetEventResponse]]:
    """Return the cabinet assignment audit trail (asc)."""
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    events = await AppointmentService.list_cabinet_events(db, ctx.clinic_id, appointment.id)
    return ApiResponse(data=[AppointmentCabinetEventResponse.model_validate(e) for e in events])


# --- Kanban day snapshot (issue #51) -----------------------------------


@router.get(
    "/kanban/day",
    response_model=ApiResponse[KanbanDaySnapshot],
)
async def get_kanban_day(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    target: date_type | None = Query(
        default=None,
        alias="date",
        description="Day to snapshot (defaults to today in the clinic timezone)",
    ),
) -> ApiResponse[KanbanDaySnapshot]:
    """Return the professionals strip state for the kanban board."""
    target_date = target or datetime.now(safe_zone(ctx.clinic.timezone)).date()
    data = await KanbanDayService.snapshot(db, ctx.clinic_id, target_date)
    return ApiResponse(data=KanbanDaySnapshot(**data))


# --- Cabinets (real table) ----------------------------------------------


@router.get("/cabinets", response_model=ApiResponse[list[CabinetResponse]])
async def list_cabinets(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.cabinets.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[CabinetResponse]]:
    """List cabinets in the current clinic."""
    cabinets = await CabinetService.list_cabinets(db, ctx.clinic_id)
    return ApiResponse(data=[CabinetResponse.model_validate(c) for c in cabinets])


@router.post(
    "/cabinets",
    response_model=ApiResponse[CabinetResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_cabinet(
    data: CabinetCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.cabinets.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[CabinetResponse]:
    """Create a new cabinet in the clinic."""
    existing = await CabinetService.get_by_name(db, ctx.clinic_id, data.name)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cabinet name already exists",
        )

    cabinet = await CabinetService.create_cabinet(
        db, ctx.clinic_id, data.model_dump(exclude_unset=True)
    )
    await db.commit()
    await db.refresh(cabinet)
    return ApiResponse(data=CabinetResponse.model_validate(cabinet))


@router.put("/cabinets/{cabinet_id}", response_model=ApiResponse[CabinetResponse])
async def update_cabinet(
    cabinet_id: UUID,
    data: CabinetUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.cabinets.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[CabinetResponse]:
    """Update a cabinet."""
    cabinet = await CabinetService.get_cabinet(db, ctx.clinic_id, cabinet_id)
    if cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cabinet not found",
        )

    if data.name and data.name != cabinet.name:
        clash = await CabinetService.get_by_name(db, ctx.clinic_id, data.name)
        if clash is not None and clash.id != cabinet.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cabinet name already exists",
            )

    cabinet = await CabinetService.update_cabinet(db, cabinet, data.model_dump(exclude_unset=True))
    await db.commit()
    await db.refresh(cabinet)
    return ApiResponse(data=CabinetResponse.model_validate(cabinet))


@router.delete("/cabinets/{cabinet_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cabinet(
    cabinet_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.cabinets.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Delete a cabinet. Blocks when any non-cancelled appointment still uses it."""
    cabinet = await CabinetService.get_cabinet(db, ctx.clinic_id, cabinet_id)
    if cabinet is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cabinet not found",
        )

    from sqlalchemy import func as sql_func

    in_use = (
        await db.execute(
            select(sql_func.count())
            .select_from(Appointment)
            .where(
                Appointment.cabinet_id == cabinet.id,
                Appointment.status != "cancelled",
            )
        )
    ).scalar() or 0
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cabinet has {in_use} active appointments",
        )
    # Cancelled appointments and the cabinet audit trail still reference the
    # row (FKs without ondelete), so the DELETE would fail with a 500 (#750).
    if await CabinetService.has_history(db, cabinet):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cabinet has appointment history; deactivate it instead",
        )

    await CabinetService.delete_cabinet(db, cabinet)
    await db.commit()


# --- Visit-level clinical note ------------------------------------------


@router.patch(
    "/appointment-treatments/{appointment_treatment_id}",
    response_model=ApiResponse[AppointmentTreatmentResponse],
)
async def update_appointment_treatment_note(
    appointment_treatment_id: UUID,
    data: AppointmentTreatmentNoteUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("clinical_notes.notes.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[AppointmentTreatmentResponse]:
    """Update visit-level clinical note + completion flag on an AppointmentTreatment.

    Permission lives under ``clinical_notes.notes`` because conceptually this
    is the visit-level anchor of the four-level clinical-notes model even
    though the row is owned by the agenda module (issue #60).
    """
    row = await AppointmentService.update_appointment_treatment_note(
        db,
        ctx.clinic_id,
        appointment_treatment_id,
        ctx.user_id,
        notes=data.notes,
        completed_in_appointment=data.completed_in_appointment,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Appointment treatment not found")
    return ApiResponse(data=AppointmentTreatmentResponse.model_validate(row))


# --- QR check-in ---------------------------------------------------------
# Signed short-lived tokens let patients check themselves in by scanning
# a QR code — no account, no login. Minting/QR render stay behind
# appointments.write; only the single-purpose consume endpoint is public
# (rate-limited, minimal-PII response). The ``source`` claim (ADR 0037)
# tells the public page whether the token was scanned at the counter
# (auto-submit) or mailed in a reminder (press to confirm).


@router.post(
    "/appointments/{appointment_id}/check-in-token",
    response_model=ApiResponse[CheckinTokenResponse],
)
async def mint_appointment_checkin_token(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    source: CheckinSource = Query(default="counter"),
) -> ApiResponse[CheckinTokenResponse]:
    """Mint a check-in token for an appointment.

    Returns the token plus the patient-facing URL, built server-side
    with the same origin logic as the QR — the frontend builds no
    check-in URLs at all, so link and QR cannot diverge. ``source``
    records how the token reaches the patient: counter QRs auto-submit
    on scan, mailed reminder links require a press (ADR 0037).
    """
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if appointment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    token, expires_at = mint_checkin_token(appointment.id, ctx.clinic_id, source=source)
    url = build_checkin_url(token)
    return ApiResponse(data=CheckinTokenResponse(token=token, expires_at=expires_at, url=url))


@router.get("/appointments/{appointment_id}/check-in-qr")
async def appointment_checkin_qr(
    appointment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """Render the check-in QR as PNG.

    The URL is built server-side from the first configured
    ``ALLOWED_ORIGINS`` entry with the token as a path segment (never a
    query string — proxies and Referer headers must not see it). The
    mint endpoint returns the identical URL, so QR and copied link
    always match.
    """
    appointment = await AppointmentService.get_appointment(db, ctx.clinic_id, appointment_id)
    if appointment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    token, _ = mint_checkin_token(appointment.id, ctx.clinic_id, source="counter")
    png = render_checkin_qr(build_checkin_url(token))
    return Response(content=png, media_type="image/png")


@router.post(
    "/public/check-in/{token}",
    response_model=ApiResponse[CheckinResultResponse],
)
@limiter.limit("20/minute")
@limiter.limit(
    "5/15minute",
    key_func=lambda request: str(request.path_params.get("token")),
)
async def public_appointment_checkin(
    token: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[CheckinResultResponse]:
    """Consume a check-in token (unauthenticated, rate-limited).

    The token rides the path (never a query string) so proxies and
    Referer headers cannot pick it up. Per-IP and per-token limits apply.
    Transitions scheduled/confirmed → checked_in through the canonical
    status machine so events fire. Re-scanning an already checked-in
    appointment returns 200 with the current status (never an error) —
    the token stays replayable until it expires (fifteen minutes for
    counter QRs, end of the clinic-local day for reminder links), which
    is defensible for an idempotent ``checked_in`` write and stated here
    rather than left implicit; wrong-state tokens answer 422, bad/expired
    tokens 401, unknown appointments 404 (no oracle beyond what the
    token already encodes). Outside the start_time window (two hours
    before start until one hour after end) answers 422
    ``too_early:<HH:MM>`` / ``window_closed``, so the page can message
    precisely (ADR 0037).
    """
    try:
        appointment_id, clinic_id, _source = verify_checkin_token(token)
    except CheckinTokenError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
        ) from e
    try:
        appointment = await AppointmentService.public_checkin(db, appointment_id, clinic_id)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        ) from None
    except CheckinWindowError as e:
        # The global HTTP handler stringifies details, so the code and
        # the local start travel in one machine-stable string the page
        # splits on the first colon (ADR 0037: the page messages
        # precisely instead of failing silently).
        detail = e.code if e.code == "window_closed" else f"{e.code}:{e.local_start}"
        raise HTTPException(
            status_code=422,
            detail=detail,
        ) from e
    except (InvalidTransitionError, CabinetRequiredError) as e:
        raise HTTPException(
            status_code=422,
            detail=str(e),
        ) from e
    await db.commit()
    return ApiResponse(
        data=CheckinResultResponse(appointment_id=appointment.id, status=appointment.status)
    )


# --- Professional visit days -------------------------------------------


@router.get(
    "/professional-appointment-days",
    response_model=ApiResponse[list[ProfessionalAppointmentDay]],
)
async def list_professional_appointment_days(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    start: date_type = Query(...),
    end: date_type = Query(...),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[list[ProfessionalAppointmentDay]]:
    """List clinic-local appointment counts for up to 62 inclusive dates."""
    if not 0 <= (end - start).days < 62:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Expected start <= end and at most 62 dates",
        )

    rows = await AppointmentService.list_professional_appointment_days(
        db,
        ctx.clinic_id,
        start=start,
        end=end,
        clinic_tz=safe_zone(ctx.clinic.timezone),
        professional_id=professional_id,
    )
    return ApiResponse(
        data=[
            ProfessionalAppointmentDay(professional_id=professional, date=day, count=count)
            for professional, day, count in rows
        ]
    )


@router.get(
    "/professional-visits",
    response_model=ApiResponse[list[ProfessionalVisitResponse]],
)
async def list_professional_visits(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    start: date_type = Query(...),
    end: date_type = Query(...),
    professional_id: UUID | None = Query(default=None),
) -> ApiResponse[list[ProfessionalVisitResponse]]:
    """List informative professional visit-day marks in ``[start, end]``."""
    try:
        visits = await ProfessionalVisitService.list_visits(
            db,
            ctx.clinic_id,
            start=start,
            end=end,
            professional_id=professional_id,
        )
    except InvalidVisitRangeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e
    return ApiResponse(data=[ProfessionalVisitResponse.model_validate(v) for v in visits])


@router.put(
    "/professional-visits",
    response_model=ApiResponse[list[ProfessionalVisitResponse]],
)
async def batch_update_professional_visits(
    data: ProfessionalVisitBatchUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[ProfessionalVisitResponse]]:
    """Idempotently add/update and remove visit-day marks for one professional."""
    try:
        visits = await ProfessionalVisitService.batch_update(
            db,
            ctx.clinic_id,
            user_id=data.user_id,
            add_dates=data.add_dates,
            remove_dates=data.remove_dates,
            start_time=data.start_time,
            end_time=data.end_time,
            note=data.note,
        )
    except ProfessionalNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    await db.commit()
    return ApiResponse(data=[ProfessionalVisitResponse.model_validate(v) for v in visits])


@router.delete(
    "/professional-visits/{visit_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_professional_visit(
    visit_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Remove a single professional visit-day mark."""
    deleted = await ProfessionalVisitService.delete_visit(db, ctx.clinic_id, visit_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional visit not found",
        )
    await db.commit()
