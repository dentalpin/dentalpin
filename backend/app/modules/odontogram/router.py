"""FastAPI router for odontogram module."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.rbac import has_permission_for
from app.core.patient_access import RecordPatientAccess
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.database import get_db
from app.modules.patients.models import Patient

from .constants import CONDITION_COLORS, SURFACES, ToothCondition, is_valid_tooth_number
from .schemas import (
    BulkReassignPerformerRequest,
    BulkReassignPerformerResponse,
    BulkUpdateRequest,
    HistoricalOdontogramResponse,
    HistoricalToothRecordResponse,
    HistoricalTreatmentResponse,
    HistoryEntryWithUser,
    OdontogramResponse,
    PerformedTreatmentRow,
    TimelineDateEntry,
    TimelineResponse,
    ToothRecordResponse,
    ToothRecordUpdate,
    ToothRecordWithTreatmentsResponse,
    TreatmentCreate,
    TreatmentPerform,
    TreatmentPerformerUpdate,
    TreatmentPricePreview,
    TreatmentResponse,
    TreatmentUpdate,
)
from .service import (
    EarnedEntryNotFoundError,
    InvalidPerformerError,
    OdontogramService,
    TreatmentAlreadyPerformedError,
    TreatmentNotPerformedError,
    TreatmentService,
    build_treatment_response,
)

router = APIRouter()


async def validate_patient_access(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID, *, lock: bool = False
) -> Patient:
    from sqlalchemy import select

    query = select(Patient).where(
        Patient.id == patient_id,
        Patient.clinic_id == clinic_id,
        Patient.status != "archived",
    )
    # Serialize retries for the same patient without blocking timeline handlers
    # that insert an activity row using a foreign key to that patient.
    result = await db.execute(query.with_for_update(key_share=True) if lock else query)
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")
    return patient


# ============================================================================
# Tooth record endpoints
# ============================================================================


@router.get(
    "/patients/{patient_id}/odontogram",
    response_model=ApiResponse[OdontogramResponse],
)
async def get_odontogram(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
) -> ApiResponse[OdontogramResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    teeth = await OdontogramService.get_patient_odontogram(db, ctx.clinic_id, patient_id)
    treatments, _total = await TreatmentService.list_patient_treatments(
        db=db, clinic_id=ctx.clinic_id, patient_id=patient_id, page=1, page_size=500
    )
    response = OdontogramResponse(
        patient_id=patient_id,
        teeth=[ToothRecordResponse.model_validate(t) for t in teeth],
        treatments=[
            TreatmentResponse.model_validate(build_treatment_response(t)) for t in treatments
        ],
        condition_colors=CONDITION_COLORS,
        available_conditions=[c.value for c in ToothCondition],
        surfaces=SURFACES,
    )
    await record_access(patient_id, "odontogram")
    return ApiResponse(data=response)


@router.get(
    "/patients/{patient_id}/teeth/{tooth_number}",
    response_model=ApiResponse[ToothRecordResponse],
)
async def get_tooth(
    patient_id: UUID,
    tooth_number: int,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
) -> ApiResponse[ToothRecordResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    if not is_valid_tooth_number(tooth_number):
        raise HTTPException(status_code=400, detail=f"Invalid tooth number: {tooth_number}")
    tooth = await OdontogramService.get_tooth_record(db, ctx.clinic_id, patient_id, tooth_number)
    if not tooth:
        raise HTTPException(
            status_code=404, detail=f"Tooth {tooth_number} not found for this patient"
        )
    await record_access(patient_id, "odontogram")
    return ApiResponse(data=ToothRecordResponse.model_validate(tooth))


@router.put(
    "/patients/{patient_id}/teeth/{tooth_number}",
    response_model=ApiResponse[ToothRecordResponse],
)
async def create_or_update_tooth(
    patient_id: UUID,
    tooth_number: int,
    data: ToothRecordUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ToothRecordResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    if not is_valid_tooth_number(tooth_number):
        raise HTTPException(status_code=400, detail=f"Invalid tooth number: {tooth_number}")
    surface_updates = None
    if data.surface_updates:
        surface_updates = [u.model_dump() for u in data.surface_updates]
    tooth = await OdontogramService.create_or_update_tooth(
        db=db,
        clinic_id=ctx.clinic_id,
        patient_id=patient_id,
        tooth_number=tooth_number,
        user_id=ctx.user_id,
        general_condition=data.general_condition,
        surface_updates=surface_updates,
        notes=data.notes,
        is_displaced=data.is_displaced,
        is_rotated=data.is_rotated,
        displacement_notes=data.displacement_notes,
    )
    return ApiResponse(data=ToothRecordResponse.model_validate(tooth))


@router.patch(
    "/patients/{patient_id}/teeth/bulk",
    response_model=ApiResponse[list[ToothRecordResponse]],
)
async def bulk_update_teeth(
    patient_id: UUID,
    data: BulkUpdateRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[ToothRecordResponse]]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    for u in data.updates:
        if not is_valid_tooth_number(u.tooth_number):
            raise HTTPException(status_code=400, detail=f"Invalid tooth number: {u.tooth_number}")
    updates = []
    for u in data.updates:
        d = {
            "tooth_number": u.tooth_number,
            "general_condition": u.general_condition,
            "notes": u.notes,
        }
        if u.surface_updates:
            d["surface_updates"] = [s.model_dump() for s in u.surface_updates]
        updates.append(d)
    teeth = await OdontogramService.bulk_update_teeth(
        db=db,
        clinic_id=ctx.clinic_id,
        patient_id=patient_id,
        user_id=ctx.user_id,
        updates=updates,
    )
    return ApiResponse(data=[ToothRecordResponse.model_validate(t) for t in teeth])


@router.patch(
    "/patients/{patient_id}/teeth/{tooth_number}",
    response_model=ApiResponse[ToothRecordResponse],
)
async def partial_update_tooth(
    patient_id: UUID,
    tooth_number: int,
    data: ToothRecordUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ToothRecordResponse]:
    return await create_or_update_tooth(patient_id, tooth_number, data, ctx, _, db)


@router.get(
    "/patients/{patient_id}/teeth/{tooth_number}/history",
    response_model=PaginatedApiResponse[HistoryEntryWithUser],
)
async def get_tooth_history(
    patient_id: UUID,
    tooth_number: int,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> PaginatedApiResponse[HistoryEntryWithUser]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    if not is_valid_tooth_number(tooth_number):
        raise HTTPException(status_code=400, detail=f"Invalid tooth number: {tooth_number}")
    history, total = await OdontogramService.get_tooth_history(
        db, ctx.clinic_id, patient_id, tooth_number, page, page_size
    )
    items = []
    for h in history:
        item = HistoryEntryWithUser.model_validate(h)
        if h.user:
            item.changed_by_name = f"{h.user.first_name} {h.user.last_name}"
        items.append(item)
    await record_access(patient_id, "odontogram")
    return PaginatedApiResponse(data=items, total=total, page=page, page_size=page_size)


@router.get(
    "/patients/{patient_id}/history",
    response_model=PaginatedApiResponse[HistoryEntryWithUser],
)
async def get_patient_odontogram_history(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> PaginatedApiResponse[HistoryEntryWithUser]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    history, total = await OdontogramService.get_patient_history(
        db, ctx.clinic_id, patient_id, page, page_size
    )
    items = []
    for h in history:
        item = HistoryEntryWithUser.model_validate(h)
        if h.user:
            item.changed_by_name = f"{h.user.first_name} {h.user.last_name}"
        items.append(item)
    await record_access(patient_id, "odontogram")
    return PaginatedApiResponse(data=items, total=total, page=page, page_size=page_size)


@router.get(
    "/patients/{patient_id}/odontogram/timeline",
    response_model=ApiResponse[TimelineResponse],
)
async def get_odontogram_timeline(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
) -> ApiResponse[TimelineResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    dates = await OdontogramService.get_timeline_dates(db, ctx.clinic_id, patient_id)
    await record_access(patient_id, "odontogram")
    return ApiResponse(
        data=TimelineResponse(dates=[TimelineDateEntry(**d) for d in dates], total=len(dates))
    )


@router.get(
    "/patients/{patient_id}/odontogram/at",
    response_model=ApiResponse[HistoricalOdontogramResponse],
)
async def get_odontogram_at_date(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    target_date: date = Query(..., alias="date"),
) -> ApiResponse[HistoricalOdontogramResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    historical = await OdontogramService.get_odontogram_at_date(
        db, ctx.clinic_id, patient_id, target_date
    )
    await record_access(patient_id, "odontogram")
    return ApiResponse(
        data=HistoricalOdontogramResponse(
            patient_id=str(patient_id),
            teeth=[HistoricalToothRecordResponse.model_validate(t) for t in historical["teeth"]],
            treatments=[
                HistoricalTreatmentResponse.model_validate(t) for t in historical["treatments"]
            ],
            condition_colors=CONDITION_COLORS,
            available_conditions=[c.value for c in ToothCondition],
            surfaces=SURFACES,
        )
    )


# ============================================================================
# Treatment endpoints (single or multi-tooth, unified)
# ============================================================================


@router.post(
    "/patients/{patient_id}/treatments",
    response_model=ApiResponse[TreatmentResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_treatment(
    patient_id: UUID,
    data: TreatmentCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TreatmentResponse]:
    """Create a Treatment.

    Tooth, multi-tooth (uniform and bridge), global_mouth and global_arch flows all
    go through this endpoint. `scope` is derived from tooth count when omitted for
    non-global treatments; globals must pass `scope` explicitly.
    """
    request_id = data.performed_request_id
    await validate_patient_access(db, ctx.clinic_id, patient_id, lock=request_id is not None)
    if data.price is not None and not await has_permission_for(
        db, ctx.clinic_id, ctx.role, "odontogram.treatments.price_override"
    ):
        raise HTTPException(
            status_code=403, detail="Permission denied: odontogram.treatments.price_override"
        )
    if request_id is not None:
        recorded = await TreatmentService.get_treatment(db, ctx.clinic_id, request_id)
        if recorded is not None:
            if recorded.patient_id != patient_id or recorded.status != "performed":
                raise HTTPException(
                    status_code=409, detail="Performed treatment request already used"
                )
            return ApiResponse(
                data=TreatmentResponse.model_validate(build_treatment_response(recorded))
            )
    # Schema `validate_shape` always resolves `scope` (raising if ambiguous).
    assert data.scope is not None
    try:
        treatment = await TreatmentService.create(
            db=db,
            clinic_id=ctx.clinic_id,
            patient_id=patient_id,
            user_id=ctx.user_id,
            catalog_item_id=data.catalog_item_id,
            clinical_type=data.clinical_type,
            tooth_numbers=data.tooth_numbers,
            teeth=data.teeth,
            common_surfaces=data.surfaces,
            status=data.status,
            notes=data.notes,
            budget_item_id=data.budget_item_id,
            source_module=data.source_module,
            scope=data.scope,
            arch=data.arch,
            performed_by=data.performed_by,
            treatment_id=request_id,
        )
        if request_id is not None:
            if (
                data.price is None
                and "quoted_price" in data.model_fields_set
                and treatment.price_snapshot != data.quoted_price
            ):
                raise HTTPException(
                    status_code=409, detail="Catalog price changed after confirmation"
                )
            performed = await TreatmentService.perform(
                db,
                ctx.clinic_id,
                treatment.id,
                ctx.user_id,
                performed_by=data.performed_by,
                price=data.price,
            )
            assert performed is not None
            treatment = performed
    except IntegrityError as exc:
        if request_id is None:
            raise
        raise HTTPException(
            status_code=409, detail="Performed treatment request could not be recorded"
        ) from exc
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=TreatmentResponse.model_validate(build_treatment_response(treatment)))


@router.post(
    "/patients/{patient_id}/treatments/price-preview",
    response_model=ApiResponse[TreatmentPricePreview],
)
async def preview_treatment_price(
    patient_id: UUID,
    data: TreatmentCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TreatmentPricePreview]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    assert data.scope is not None
    try:
        price, catalog_names = await TreatmentService.preview_price(
            db,
            ctx.clinic_id,
            data.catalog_item_id,
            data.clinical_type,
            data.scope,
            data.tooth_numbers,
            data.teeth,
            data.surfaces,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=TreatmentPricePreview(price=price, catalog_names=catalog_names))


@router.get(
    "/patients/{patient_id}/treatments",
    response_model=PaginatedApiResponse[TreatmentResponse],
)
async def list_patient_treatments(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
    status_filter: str | None = Query(default=None, alias="status"),
    clinical_type: str | None = Query(default=None),
    tooth_number: int | None = Query(default=None),
    catalog_item_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> PaginatedApiResponse[TreatmentResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    treatments, total = await TreatmentService.list_patient_treatments(
        db=db,
        clinic_id=ctx.clinic_id,
        patient_id=patient_id,
        status=status_filter,
        clinical_type=clinical_type,
        tooth_number=tooth_number,
        catalog_item_id=catalog_item_id,
        page=page,
        page_size=page_size,
    )
    await record_access(patient_id, "odontogram")
    return PaginatedApiResponse(
        data=[TreatmentResponse.model_validate(build_treatment_response(t)) for t in treatments],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/treatments/{treatment_id}",
    response_model=ApiResponse[TreatmentResponse],
)
async def get_treatment(
    treatment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
) -> ApiResponse[TreatmentResponse]:
    treatment = await TreatmentService.get_treatment(db, ctx.clinic_id, treatment_id)
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment not found")
    await record_access(treatment.patient_id, "odontogram")
    return ApiResponse(data=TreatmentResponse.model_validate(build_treatment_response(treatment)))


@router.put(
    "/treatments/{treatment_id}",
    response_model=ApiResponse[TreatmentResponse],
)
async def update_treatment(
    treatment_id: UUID,
    data: TreatmentUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TreatmentResponse]:
    try:
        treatment = await TreatmentService.update(
            db=db,
            clinic_id=ctx.clinic_id,
            treatment_id=treatment_id,
            user_id=ctx.user_id,
            status=data.status,
            notes=data.notes,
            surfaces=data.surfaces,
            performed_by=data.performed_by,
        )
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment not found")
    return ApiResponse(data=TreatmentResponse.model_validate(build_treatment_response(treatment)))


@router.delete("/treatments/{treatment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_treatment(
    treatment_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    deleted = await TreatmentService.delete(db, ctx.clinic_id, treatment_id, ctx.user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Treatment not found")


@router.patch(
    "/treatments/{treatment_id}/perform",
    response_model=ApiResponse[TreatmentResponse],
)
async def perform_treatment(
    treatment_id: UUID,
    data: TreatmentPerform,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.treatments.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TreatmentResponse]:
    if data.price is not None and not await has_permission_for(
        db, ctx.clinic_id, ctx.role, "odontogram.treatments.price_override"
    ):
        raise HTTPException(
            status_code=403, detail="Permission denied: odontogram.treatments.price_override"
        )
    try:
        treatment = await TreatmentService.perform(
            db=db,
            clinic_id=ctx.clinic_id,
            treatment_id=treatment_id,
            user_id=ctx.user_id,
            notes=data.notes,
            performed_by=data.performed_by,
            price=data.price,
        )
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TreatmentAlreadyPerformedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment not found")
    return ApiResponse(data=TreatmentResponse.model_validate(build_treatment_response(treatment)))


@router.patch(
    "/treatments/{treatment_id}/performer",
    response_model=ApiResponse[TreatmentResponse],
)
async def reassign_treatment_performer(
    treatment_id: UUID,
    data: TreatmentPerformerUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("clinical.performer.reassign"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TreatmentResponse]:
    """Reassign the professional on a performed treatment or a single session."""
    try:
        treatment, _changed = await TreatmentService.reassign_performer(
            db=db,
            clinic_id=ctx.clinic_id,
            treatment_id=treatment_id,
            new_performed_by=data.performed_by,
            changed_by=ctx.user_id,
            source_session_id=data.source_session_id,
        )
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TreatmentNotPerformedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EarnedEntryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment not found")
    return ApiResponse(data=TreatmentResponse.model_validate(build_treatment_response(treatment)))


@router.get(
    "/performed-treatments",
    response_model=PaginatedApiResponse[PerformedTreatmentRow],
)
async def list_performed_treatments(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("clinical.performer.reassign"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    performed_by: str | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    patient_id: UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> PaginatedApiResponse[PerformedTreatmentRow]:
    """List performed production rows (one per session) with appointment suggestions."""
    try:
        items, total = await TreatmentService.list_performed_treatments(
            db=db,
            clinic_id=ctx.clinic_id,
            performed_by=performed_by,
            date_from=date_from,
            date_to=date_to,
            patient_id=patient_id,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PaginatedApiResponse(
        data=[PerformedTreatmentRow.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/treatments/reassign-performer",
    response_model=ApiResponse[BulkReassignPerformerResponse],
)
async def bulk_reassign_treatment_performer(
    data: BulkReassignPerformerRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("clinical.performer.reassign"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[BulkReassignPerformerResponse]:
    """Atomically reassign the performer for a batch of performed rows (max 200)."""
    pairs = [(item.treatment_id, item.source_session_id) for item in data.items]
    try:
        batch_id, updated_count, skipped_count = await TreatmentService.bulk_reassign_performer(
            db=db,
            clinic_id=ctx.clinic_id,
            items=pairs,
            new_performed_by=data.performed_by,
            changed_by=ctx.user_id,
        )
    except InvalidPerformerError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TreatmentNotPerformedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EarnedEntryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(
        data=BulkReassignPerformerResponse(
            batch_id=batch_id,
            updated_count=updated_count,
            skipped_count=skipped_count,
            total=len(pairs),
        )
    )


@router.get(
    "/patients/{patient_id}/teeth/{tooth_number}/full",
    response_model=ApiResponse[ToothRecordWithTreatmentsResponse],
)
async def get_tooth_with_treatments(
    patient_id: UUID,
    tooth_number: int,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("odontogram.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_access: RecordPatientAccess,
) -> ApiResponse[ToothRecordWithTreatmentsResponse]:
    await validate_patient_access(db, ctx.clinic_id, patient_id)
    if not is_valid_tooth_number(tooth_number):
        raise HTTPException(status_code=400, detail=f"Invalid tooth number: {tooth_number}")
    tooth, treatments = await OdontogramService.get_tooth_with_treatments(
        db, ctx.clinic_id, patient_id, tooth_number
    )
    if not tooth:
        raise HTTPException(status_code=404, detail=f"Tooth {tooth_number} not found")
    response = ToothRecordWithTreatmentsResponse.model_validate(tooth)
    response.treatments = [
        TreatmentResponse.model_validate(build_treatment_response(t)) for t in treatments
    ]
    await record_access(patient_id, "odontogram")
    return ApiResponse(data=response)
