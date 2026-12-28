"""Public booking endpoints and authenticated reception actions.

Routes only parse input, apply the per-IP and per-contact abuse limits and
delegate to ``BookingService``; domain errors map to HTTP in ``BookingRoute``.

``POST /integration/{clinic_id}/requests`` has no staff session either: a
trusted integration signs the raw body with the clinic's secret
(``X-DentalPin-Signature``, the scheme of ``app.core.webhooks`` that
telephony also uses).
"""

import hashlib
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.router import limiter
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.core.webhooks.signing import SIGNATURE_HEADER, verify
from app.database import get_db

from .captcha import challenge, consume
from .exceptions import BookingRoute
from .rate_limit import consume_rate
from .schemas import (
    AcceptInput,
    AcceptOut,
    Availability,
    BookingRequestOut,
    ConfirmInput,
    ConfirmOut,
    IntegrationRequestInput,
    IntegrationRequestOut,
    IntegrationState,
    LogoInput,
    LogoState,
    ManageChangeInput,
    ManageMeta,
    ManageMetaInput,
    ManageTokenInput,
    PatientSuggestion,
    PublicConfig,
    RejectInput,
    RequestCreated,
    RequestInput,
    SettingsInput,
    SettingsOut,
    StaffSlots,
    StatusOut,
)
from .service import PAGE_SIZE, BookingService, effective_status

router = APIRouter(route_class=BookingRoute)
DB = Annotated[AsyncSession, Depends(get_db)]
CTX = Annotated[ClinicContext, Depends(get_clinic_context)]
# Signed requests one clinic may receive per hour, whatever address they come
# from: one integration can serve several clinics of an installation.
INTEGRATION_HOURLY_LIMIT = 300
INTEGRATION_MAX_BODY = 4096


def _integration_state(clinic_id: UUID, has_secret: bool, secret: str | None = None):
    return IntegrationState(
        has_secret=has_secret,
        endpoint_path=f"/api/v1/online_booking/integration/{clinic_id}/requests",
        secret=secret,
    )


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/settings", response_model=ApiResponse[SettingsOut])
async def get_settings(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.settings"))]
) -> ApiResponse[SettingsOut]:
    return ApiResponse(data=await BookingService.get_settings(db, ctx.clinic_id))


@router.put("/settings", response_model=ApiResponse[SettingsOut])
async def update_settings(
    data: SettingsInput,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.settings"))],
) -> ApiResponse[SettingsOut]:
    return ApiResponse(data=await BookingService.update_settings(db, ctx.clinic_id, data))


@router.get("/settings/logo")
async def settings_logo(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.settings"))]
) -> Response:
    return Response(
        await BookingService.settings_logo(db, ctx.clinic_id),
        media_type="image/png",
        headers={
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.put("/settings/logo", response_model=ApiResponse[LogoState])
async def upload_logo(
    data: LogoInput,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.settings"))],
) -> ApiResponse[LogoState]:
    await BookingService.upload_logo(db, ctx.clinic_id, data)
    return ApiResponse(data=LogoState(uploaded=True))


@router.delete("/settings/logo", response_model=ApiResponse[LogoState])
async def delete_logo(
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.settings"))],
) -> ApiResponse[LogoState]:
    await BookingService.delete_logo(db, ctx.clinic_id)
    return ApiResponse(data=LogoState(uploaded=False))


@router.get("/settings/integration", response_model=ApiResponse[IntegrationState])
async def integration_settings(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.settings"))]
) -> ApiResponse[IntegrationState]:
    has_secret = await BookingService.has_integration_secret(db, ctx.clinic_id)
    return ApiResponse(data=_integration_state(ctx.clinic_id, has_secret))


@router.post("/settings/integration/secret", response_model=ApiResponse[IntegrationState])
async def rotate_integration_secret(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.settings"))]
) -> ApiResponse[IntegrationState]:
    """Generate or replace the signing secret. The clear value is returned
    only here; the previous secret stops working at once."""
    secret = await BookingService.rotate_integration_secret(db, ctx.clinic_id)
    return ApiResponse(data=_integration_state(ctx.clinic_id, True, secret))


@router.delete("/settings/integration/secret", response_model=ApiResponse[IntegrationState])
async def revoke_integration_secret(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.settings"))]
) -> ApiResponse[IntegrationState]:
    await BookingService.revoke_integration_secret(db, ctx.clinic_id)
    return ApiResponse(data=_integration_state(ctx.clinic_id, False))


@router.get("/public/{clinic_id}/logo")
@limiter.limit("60/minute")
async def public_logo(request: Request, clinic_id: UUID, db: DB) -> Response:
    content = await BookingService.public_logo(db, clinic_id)
    etag = f'"{hashlib.sha256(content).hexdigest()}"'
    headers = {
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "public, max-age=0, must-revalidate",
        "ETag": etag,
    }
    validators = [value.strip() for value in request.headers.get("if-none-match", "").split(",")]
    if "*" in validators or etag in validators or f"W/{etag}" in validators:
        return Response(status_code=304, headers=headers)
    return Response(content, media_type="image/png", headers=headers)


@router.get("/public/{clinic_id}/config", response_model=ApiResponse[PublicConfig])
@limiter.limit("60/minute")
async def public_config(request: Request, clinic_id: UUID, db: DB) -> ApiResponse[PublicConfig]:
    await consume_rate("availability-ip", _client(request), 240)
    return ApiResponse(data=PublicConfig(**await BookingService.public_config(db, clinic_id)))


@router.get(
    "/public/{clinic_id}/availability",
    response_model=ApiResponse[Availability],
    response_model_exclude_none=True,
)
@limiter.limit("60/minute")
async def availability(
    request: Request,
    clinic_id: UUID,
    db: DB,
    day: date | None = None,
    from_day: date | None = None,
    days: int = Query(default=7, ge=1, le=31),
    reason: str | None = Query(default=None, max_length=30),
) -> ApiResponse[Availability]:
    await consume_rate("availability-ip", _client(request), 240)
    result = await BookingService.availability(db, clinic_id, day, from_day, days, reason)
    return ApiResponse(data=Availability(**result))


@router.get("/public/{clinic_id}/challenge")
@limiter.limit("30/minute")
async def public_challenge(request: Request, clinic_id: UUID, db: DB):
    await consume_rate("challenge-ip", _client(request), 240)
    await BookingService.public_settings(db, clinic_id)
    return JSONResponse(challenge(clinic_id), headers={"Cache-Control": "no-store"})


@router.post(
    "/public/{clinic_id}/requests", status_code=201, response_model=ApiResponse[RequestCreated]
)
@limiter.limit("10/hour")
async def create_request(
    request: Request, clinic_id: UUID, data: RequestInput, db: DB
) -> ApiResponse[RequestCreated]:
    await consume_rate("request-ip", _client(request), 10)
    if data.website:
        # Honeypot: answer like any other malformed request.
        raise HTTPException(400, "Unable to process request")
    await consume_rate("request-contact", f"{clinic_id}:{str(data.contact_email).lower()}", 3)
    await BookingService.public_settings(db, clinic_id)
    await consume(db, clinic_id, data.altcha)
    result = await BookingService.create_request(db, clinic_id, data)
    return ApiResponse(data=RequestCreated(**result))


@router.post("/public/{clinic_id}/confirm", response_model=ApiResponse[ConfirmOut])
@limiter.limit("10/minute")
async def confirm(
    request: Request, clinic_id: UUID, data: ConfirmInput, db: DB
) -> ApiResponse[ConfirmOut]:
    await consume_rate("confirm-ip", _client(request), 120)
    return ApiResponse(data=ConfirmOut(**await BookingService.confirm(db, clinic_id, data.token)))


# --------------------------------------------------------------------------- #
# Integration entry: no staff session. Verified by the clinic's HMAC signature.
# --------------------------------------------------------------------------- #
@router.post(
    "/integration/{clinic_id}/requests",
    status_code=201,
    response_model=ApiResponse[IntegrationRequestOut],
)
@limiter.limit("240/minute")
async def create_integration_request(request: Request, clinic_id: UUID, db: DB):
    """Request taken by a trusted integration (phone assistant, chat, call centre).

    The clinic id is in the path; authenticity is the HMAC over the raw body
    with that clinic's secret, so a guessed id without the secret is a 401.
    201 creates the request; a retry with the same ``external_ref`` answers 200
    with the stored request and creates nothing.
    """
    secret = await BookingService.integration_secret(db, clinic_id)
    if not secret:
        raise HTTPException(404, "Integration not configured")
    raw = await request.body()
    if len(raw) > INTEGRATION_MAX_BODY:
        raise HTTPException(413, "Request body too large")
    if not verify(secret, raw, request.headers.get(SIGNATURE_HEADER, "")):
        raise HTTPException(401, "Invalid signature")
    # Counted only once authenticated: unsigned traffic cannot use up the clinic's quota.
    await consume_rate("integration-clinic", str(clinic_id), INTEGRATION_HOURLY_LIMIT)
    try:
        data = IntegrationRequestInput.model_validate_json(raw)
    except ValidationError as exc:
        # Field paths and messages only: the submitted values are never echoed.
        raise HTTPException(
            422,
            [
                {"loc": ["body", *error["loc"]], "msg": error["msg"], "type": error["type"]}
                for error in exc.errors(include_url=False, include_context=False)
            ],
        ) from exc
    item, created = await BookingService.create_integration_request(db, clinic_id, data)
    body = ApiResponse(
        data=IntegrationRequestOut(id=item.id, status=effective_status(item, datetime.now(UTC)))
    )
    if created:
        return body
    return JSONResponse(body.model_dump(mode="json"), status_code=200)


@router.post("/public/{clinic_id}/appointment/meta", response_model=ApiResponse[ManageMeta])
@limiter.limit("30/minute")
async def manage_meta(
    request: Request, clinic_id: UUID, data: ManageMetaInput, db: DB
) -> ApiResponse[ManageMeta]:
    await consume_rate("manage-ip", _client(request), 120)
    return ApiResponse(
        data=ManageMeta(
            **await BookingService.manage_meta(db, clinic_id, data.token, data.language)
        )
    )


@router.post("/public/{clinic_id}/appointment/cancel", response_model=ApiResponse[StatusOut])
@limiter.limit("10/minute")
async def manage_cancel(
    request: Request, clinic_id: UUID, data: ManageTokenInput, db: DB
) -> ApiResponse[StatusOut]:
    await consume_rate("manage-ip", _client(request), 120)
    await consume_rate("manage-token", f"{clinic_id}:{data.token[-24:]}", 5)
    return ApiResponse(
        data=StatusOut(**await BookingService.manage_cancel(db, clinic_id, data.token))
    )


@router.post("/public/{clinic_id}/appointment/change", response_model=ApiResponse[ConfirmOut])
@limiter.limit("10/minute")
async def manage_change(
    request: Request, clinic_id: UUID, data: ManageChangeInput, db: DB
) -> ApiResponse[ConfirmOut]:
    await consume_rate("manage-ip", _client(request), 120)
    await consume_rate("manage-token", f"{clinic_id}:{data.token[-24:]}", 5)
    return ApiResponse(data=ConfirmOut(**await BookingService.manage_change(db, clinic_id, data)))


@router.get("/requests/count", response_model=ApiResponse[int])
async def count_requests(
    ctx: CTX, db: DB, _: Annotated[None, Depends(require_permission("online_booking.read"))]
) -> ApiResponse[int]:
    return ApiResponse(data=await BookingService.count_confirmed(db, ctx.clinic_id))


@router.get("/requests", response_model=PaginatedApiResponse[BookingRequestOut])
async def list_requests(
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.read"))],
    page: int = Query(default=1, ge=1, le=100000),
    status: Literal["pending", "accepted", "rejected", "expired"] = "pending",
) -> PaginatedApiResponse[BookingRequestOut]:
    items, total = await BookingService.list_requests(db, ctx.clinic_id, page, status)
    return PaginatedApiResponse(
        data=[BookingRequestOut(**item) for item in items],
        total=total,
        page=page,
        page_size=PAGE_SIZE,
    )


@router.get(
    "/requests/{request_id}/patient-suggestions",
    response_model=ApiResponse[list[PatientSuggestion]],
)
async def patient_suggestions(
    request_id: UUID,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.read"))],
    __: Annotated[None, Depends(require_permission("patients.read"))],
) -> ApiResponse[list[PatientSuggestion]]:
    patients = await BookingService.patient_suggestions(db, ctx.clinic_id, request_id)
    return ApiResponse(
        data=[
            PatientSuggestion.model_validate(p).model_copy(update={"match_reason": reason})
            for p, reason in patients
        ]
    )


@router.get("/requests/{request_id}/free-slots", response_model=ApiResponse[StaffSlots])
async def free_slots(
    request_id: UUID,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.write"))],
    professional_id: UUID,
    from_day: date,
    duration_minutes: Annotated[int, Query(ge=5, le=480)] = 30,
    days: Annotated[int, Query(ge=1, le=42)] = 31,
    cabinet_id: UUID | None = None,
) -> ApiResponse[StaffSlots]:
    slots = await BookingService.staff_slots(
        db,
        ctx.clinic_id,
        request_id,
        professional_id=professional_id,
        cabinet_id=cabinet_id,
        duration_minutes=duration_minutes,
        from_day=from_day,
        days=days,
    )
    return ApiResponse(data=StaffSlots(slots=slots))


@router.post("/requests/{request_id}/accept", response_model=ApiResponse[AcceptOut])
async def accept(
    request_id: UUID,
    data: AcceptInput,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.write"))],
) -> ApiResponse[AcceptOut]:
    return ApiResponse(data=AcceptOut(**await BookingService.accept(db, ctx, request_id, data)))


@router.post("/requests/{request_id}/reject", response_model=ApiResponse[StatusOut])
async def reject(
    request_id: UUID,
    data: RejectInput,
    ctx: CTX,
    db: DB,
    _: Annotated[None, Depends(require_permission("online_booking.write"))],
) -> ApiResponse[StatusOut]:
    return ApiResponse(
        data=StatusOut(status=await BookingService.reject(db, ctx, request_id, data))
    )
