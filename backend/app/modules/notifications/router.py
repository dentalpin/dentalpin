"""Notifications module API router."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.database import get_db

from . import bulk_reminders
from .channels import Channel
from .gateway import NotificationGateway
from .message_detail import get_message_detail
from .message_logs import (
    MessageActionError,
    cancel_pending_message,
    count_recent_failed_messages,
    get_logs_summary,
    get_patient_consent_status,
    retry_failed_message,
)
from .models import NotificationPreference
from .open_days import CalendarStatus, clinic_calendar
from .schemas import (
    ChannelAvailabilityResponse,
    ClinicNotificationSettingsResponse,
    ClinicNotificationSettingsUpdate,
    ConversationMessageResponse,
    ConversationReplyRequest,
    EmailLogResponse,
    EmailTemplateCreate,
    EmailTemplateResponse,
    EmailTemplateUpdate,
    ManualSendRequest,
    ManualSendResponse,
    MessageDetailResponse,
    MessageLogsSummaryResponse,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    PatientConsentStatusResponse,
    PushSubscribeTokenCreate,
    PushSubscribeTokenResponse,
    PushSubscriptionCreate,
    PushSubscriptionResponse,
    SmtpSettingsResponse,
    SmtpSettingsUpdate,
    SmtpTestRequest,
    TestEmailRequest,
    TestEmailResponse,
)
from .service import (
    ManagedConsentError,
    NotificationService,
    SendContextError,
    build_manual_send_context,
)
from .template_editor_router import editor_router

router = APIRouter()
router.include_router(editor_router)


# ============================================================================
# Email Template Endpoints
# ============================================================================


@router.get("/templates", response_model=PaginatedApiResponse[EmailTemplateResponse])
async def list_templates(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.templates.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    locale: str | None = Query(default=None, max_length=5),
    include_system: bool = Query(default=True),
) -> PaginatedApiResponse[EmailTemplateResponse]:
    """List email templates for the clinic.

    Includes clinic-specific templates and optionally system templates.
    """
    templates, total = await NotificationService.list_templates(
        db,
        ctx.clinic_id,
        page=page,
        page_size=page_size,
        locale=locale,
        include_system=include_system,
    )
    return PaginatedApiResponse(
        data=[EmailTemplateResponse.model_validate(t) for t in templates],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/templates/{template_id}", response_model=ApiResponse[EmailTemplateResponse])
async def get_template(
    template_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.templates.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EmailTemplateResponse]:
    """Get an email template by ID."""
    template = await NotificationService.get_template_by_id(db, ctx.clinic_id, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return ApiResponse(data=EmailTemplateResponse.model_validate(template))


@router.post(
    "/templates",
    response_model=ApiResponse[EmailTemplateResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_template(
    data: EmailTemplateCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.templates.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EmailTemplateResponse]:
    """Create a custom email template for the clinic.

    Custom templates override system templates with the same key and locale.
    """

    def conflict() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Template '{data.template_key}' for locale '{data.locale}' "
                f"and channel '{data.channel}' already exists"
            ),
        )

    existing = await NotificationService.get_clinic_template(
        db, ctx.clinic_id, data.template_key, data.locale, data.channel
    )
    if existing:
        raise conflict()
    try:
        template = await NotificationService.create_template(db, ctx.clinic_id, data.model_dump())
    except IntegrityError as exc:
        await db.rollback()
        if exc.orig is not None and exc.orig.sqlstate == "23505":
            raise conflict() from exc
        raise
    return ApiResponse(data=EmailTemplateResponse.model_validate(template))


@router.put("/templates/{template_id}", response_model=ApiResponse[EmailTemplateResponse])
async def update_template(
    template_id: UUID,
    data: EmailTemplateUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.templates.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EmailTemplateResponse]:
    """Update an email template."""
    template = await NotificationService.get_template_by_id(db, ctx.clinic_id, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if template.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify system templates",
        )

    if template.clinic_id != ctx.clinic_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot modify templates from other clinics",
        )

    try:
        updated = await NotificationService.update_template(
            db, template, data.model_dump(exclude_unset=True)
        )
        return ApiResponse(data=EmailTemplateResponse.model_validate(updated))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.templates.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Delete a custom email template.

    Deleting a custom template will cause the system template to be used instead.
    """
    template = await NotificationService.get_template_by_id(db, ctx.clinic_id, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if template.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete system templates",
        )

    if template.clinic_id != ctx.clinic_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete templates from other clinics",
        )

    try:
        await NotificationService.delete_template(db, template)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


# ============================================================================
# Patient Notification Preferences Endpoints
# ============================================================================


async def _ensure_clinic_patient(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> None:
    """404 unless the patient is this clinic's.

    The preference endpoints create the row on first read and a reply writes a
    message row, so an unknown id hit the patients FK (500) and another
    clinic's patient got a row here.
    """
    from sqlalchemy import select

    from app.modules.patients.models import Patient

    found = await db.scalar(
        select(Patient.id).where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
    )
    if found is None:
        raise HTTPException(status_code=404, detail="Patient not found")


async def _patient_preferences_response(
    db: AsyncSession, prefs: NotificationPreference
) -> NotificationPreferenceResponse:
    whatsapp = await NotificationGateway._supporting_adapter(db, prefs.clinic_id, Channel.WHATSAPP)
    response = NotificationPreferenceResponse.model_validate(prefs)
    response.whatsapp_consent_required = getattr(whatsapp, "requires_whatsapp_opt_in", False)
    return response


@router.get(
    "/preferences/patient/{patient_id}",
    response_model=ApiResponse[NotificationPreferenceResponse],
)
async def get_patient_preferences(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.preferences.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[NotificationPreferenceResponse]:
    """Get notification preferences for a patient.

    Creates default preferences if they don't exist.
    """
    await _ensure_clinic_patient(db, ctx.clinic_id, patient_id)
    prefs = await NotificationService.get_or_create_patient_preferences(
        db, ctx.clinic_id, patient_id
    )
    return ApiResponse(data=await _patient_preferences_response(db, prefs))


@router.put(
    "/preferences/patient/{patient_id}",
    response_model=ApiResponse[NotificationPreferenceResponse],
)
async def update_patient_preferences(
    patient_id: UUID,
    data: NotificationPreferenceUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.preferences.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[NotificationPreferenceResponse]:
    """Update notification preferences for a patient."""
    await _ensure_clinic_patient(db, ctx.clinic_id, patient_id)
    try:
        prefs = await NotificationService.update_patient_preferences(
            db, ctx.clinic_id, patient_id, data.model_dump(exclude_unset=True)
        )
    except ManagedConsentError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return ApiResponse(data=await _patient_preferences_response(db, prefs))


# ============================================================================
# Clinic Settings Endpoints
# ============================================================================


def _settings_response(
    settings, available_channels: list[str], open_days_status: CalendarStatus
) -> ClinicNotificationSettingsResponse:
    """Serialize clinic settings + the computed available_channels list."""
    return ClinicNotificationSettingsResponse(
        id=settings.id,
        clinic_id=settings.clinic_id,
        preferred_channel=settings.preferred_channel,
        fallback_enabled=settings.fallback_enabled,
        sms_daily_limit=settings.sms_daily_limit,
        manual_channels=list(settings.manual_channels or []),
        care_without_consent=bool(settings.care_without_consent),
        settings=settings.settings,
        available_channels=available_channels,
        open_days_status=open_days_status,
        created_at=settings.created_at,
        updated_at=settings.updated_at,
    )


@router.get("/settings", response_model=ApiResponse[ClinicNotificationSettingsResponse])
async def get_clinic_settings(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ClinicNotificationSettingsResponse]:
    """Get notification settings for the clinic.

    Creates default settings if they don't exist. ``available_channels`` is
    computed from the channel registry + each adapter's per-clinic
    ``supports`` check (WhatsApp appears only when its vendor adapter is
    installed and connected for this clinic).
    """
    settings = await NotificationService.get_or_create_clinic_settings(db, ctx.clinic_id)
    available = await NotificationService.available_channels(db, ctx.clinic_id)
    calendar_status, _ = await clinic_calendar(db, ctx.clinic_id)
    return ApiResponse(data=_settings_response(settings, available, calendar_status))


@router.put("/settings", response_model=ApiResponse[ClinicNotificationSettingsResponse])
async def update_clinic_settings(
    data: ClinicNotificationSettingsUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ClinicNotificationSettingsResponse]:
    """Update notification settings for the clinic.

    Per-type ``settings`` control which notifications fire automatically vs
    manually; ``preferred_channel`` / ``fallback_enabled`` /
    ``manual_channels`` control which channel they use. Channel values must
    be available to this clinic (422 otherwise).
    """
    payload = data.model_dump(exclude_unset=True)
    calendar_status, _ = await clinic_calendar(db, ctx.clinic_id)
    reminder = (payload.get("settings") or {}).get("appointment_reminder", {})
    if reminder.get("reminder_mode") == "open_days" and calendar_status != "available":
        raise HTTPException(
            status_code=422,
            detail=(
                "Open-day reminders require the Schedules module to be installed and active."
                if calendar_status == "schedules_unavailable"
                else "Set weekly clinic opening hours before enabling open-day reminders."
            ),
        )
    current = await NotificationService.get_or_create_clinic_settings(db, ctx.clinic_id)
    available = await NotificationService.available_channels(db, ctx.clinic_id)

    if (
        payload.get("preferred_channel") is not None
        and payload["preferred_channel"] not in available
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"preferred_channel '{payload['preferred_channel']}' is not available "
                f"for this clinic (available: {available})"
            ),
        )

    manual = payload.get("manual_channels")
    if manual is not None:
        unavailable = [c for c in manual if c not in available]
        if unavailable:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"manual_channels {unavailable} are not available "
                    f"for this clinic (available: {available})"
                ),
            )

    # Invariant: the preferred channel is always a manual channel too, so
    # staff can resend on the same wire. Insert it if the client omitted it.
    preferred = payload.get("preferred_channel") or current.preferred_channel
    effective_manual = list(manual if manual is not None else (current.manual_channels or []))
    if preferred not in effective_manual:
        payload["manual_channels"] = [preferred, *effective_manual]

    settings = await NotificationService.update_clinic_settings(db, ctx.clinic_id, payload)
    return ApiResponse(data=_settings_response(settings, available, calendar_status))


# ============================================================================
# Email Log Endpoints
# ============================================================================


@router.get("/logs", response_model=PaginatedApiResponse[EmailLogResponse])
async def list_email_logs(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    patient_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=100),
    template_key: str | None = Query(default=None, max_length=100),
    channel: str | None = Query(default=None, max_length=20),
    direction: Literal["outbound", "inbound", "all"] = Query(default="outbound"),
    # ``date`` first: pydantic's union would read "2026-11-27" as a naive
    # UTC-midnight datetime and skip the clinic-day bounds in _date_bounds.
    date_from: date | datetime | None = Query(default=None),
    date_to: date | datetime | None = Query(default=None),
    patient_search: str | None = Query(default=None, max_length=100),
    skip_category: Literal["consent"] | None = Query(default=None),
) -> PaginatedApiResponse[EmailLogResponse]:
    """List communication message logs for the clinic."""
    logs, total = await NotificationService.list_logs(
        db,
        ctx.clinic_id,
        page=page,
        page_size=page_size,
        patient_id=patient_id,
        status=status,
        template_key=template_key,
        channel=channel,
        direction=direction,
        date_from=date_from,
        date_to=date_to,
        patient_search=patient_search,
        skip_category=skip_category,
    )
    return PaginatedApiResponse(
        data=logs,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/logs/summary", response_model=ApiResponse[MessageLogsSummaryResponse])
async def get_email_logs_summary(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days: int = Query(default=30, ge=1, le=365),
    patient_id: UUID | None = Query(default=None),
    direction: Literal["outbound", "inbound", "all"] = Query(default="outbound"),
) -> ApiResponse[MessageLogsSummaryResponse]:
    """Return status counters for the messages header."""
    summary = await get_logs_summary(
        db,
        ctx.clinic_id,
        days=days,
        patient_id=patient_id,
        direction=direction,
    )
    return ApiResponse(data=summary)


@router.get("/logs/failed-count", response_model=ApiResponse[int])
async def get_recent_failed_count(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days: int = Query(default=7, ge=1, le=90),
) -> ApiResponse[int]:
    """Lightweight count of recent failed outbound messages for the nav badge."""
    count = await count_recent_failed_messages(db, ctx.clinic_id, days=days)
    return ApiResponse(data=count)


@router.get("/messages/{message_id}", response_model=ApiResponse[MessageDetailResponse])
async def get_message(
    message_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[MessageDetailResponse]:
    """One message with its delivery state and content (#1611).

    Template sends store no copy of what went out: the content is rendered
    again from the stored context and flagged ``rerendered``. Messages of
    another clinic are a 404.
    """
    detail = await get_message_detail(db, ctx.clinic_id, message_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    return ApiResponse(data=detail)


@router.post("/messages/{message_id}/retry", response_model=ApiResponse[EmailLogResponse])
async def retry_message(
    message_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EmailLogResponse]:
    """Re-queue a failed outbound message respecting current consent and gateway rules."""
    try:
        updated = await retry_failed_message(db, ctx.clinic_id, message_id, ctx.user)
    except MessageActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ApiResponse(data=updated)


@router.post("/messages/{message_id}/cancel", response_model=ApiResponse[EmailLogResponse])
async def cancel_message(
    message_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EmailLogResponse]:
    """Cancel a queued or awaiting_manual outbound message."""
    try:
        updated = await cancel_pending_message(db, ctx.clinic_id, message_id, ctx.user)
    except MessageActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ApiResponse(data=updated)


@router.get(
    "/patients/{patient_id}/consent-status",
    response_model=ApiResponse[PatientConsentStatusResponse],
)
async def get_patient_communication_consent_status(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.preferences.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[PatientConsentStatusResponse]:
    """Read-only per-channel communication consent status for a patient."""
    consent = await get_patient_consent_status(db, ctx.clinic_id, patient_id)
    if consent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")
    return ApiResponse(data=consent)


# ============================================================================
# Manual Send Endpoints
# ============================================================================


@router.post("/appointment-reminders/preview")
async def preview_reminders(
    data: bulk_reminders.ReminderSelection,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.send"))],
    _read: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[bulk_reminders.Preview]:
    return ApiResponse(data=await bulk_reminders.preview(db, ctx.clinic_id, data))


@router.post("/appointment-reminders")
async def send_reminders(
    data: bulk_reminders.ReminderRequest,
    background: BackgroundTasks,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.send"))],
    _read: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[bulk_reminders.ReminderResult]:
    result, ids = await bulk_reminders.prepare(db, ctx.clinic_id, ctx.user.id, data)
    if ids:
        await db.commit()
        background.add_task(bulk_reminders.deliver, ctx.clinic_id, ids)
    return ApiResponse(data=result)


@router.post("/send", response_model=ApiResponse[ManualSendResponse])
async def send_notification(
    data: ManualSendRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.send"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ManualSendResponse]:
    """Manually send a notification.

    Used for notifications that are not auto-sent, like welcome messages
    or budget messages when auto_send is disabled. Optional ``channels``
    picks the wire (e.g. ``["whatsapp"]``); the recipient is resolved per
    channel (phone for WhatsApp, email for email). Without ``channels`` the
    legacy email behaviour applies.
    """
    from sqlalchemy import select

    from app.modules.patients.models import Patient

    # Get patient if provided
    patient = None
    patient_email = None

    if data.patient_id:
        result = await db.execute(
            select(Patient).where(
                Patient.id == data.patient_id,
                Patient.clinic_id == ctx.clinic_id,
            )
        )
        patient = result.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient not found")
        # Legacy (no channels requested): email is the only wire, so a
        # missing email is a hard 400. With explicit channels the recipient
        # is validated per channel below — a phone-only patient can receive
        # a WhatsApp send.
        if not data.channels and not patient.email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Patient has no email address",
            )
        patient_email = patient.email

    try:
        built = await build_manual_send_context(
            db,
            ctx.clinic_id,
            data.notification_type,
            patient=patient,
            appointment_id=data.appointment_id,
            budget_id=data.budget_id,
            custom_context=data.custom_context,
        )
    except SendContextError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    context = built.context
    if built.patient is not patient:
        # Patient taken from the appointment or budget.
        patient = built.patient
        patient_email = patient.email if patient else None

    if data.channels:
        # Recipient per requested channel: phone for WhatsApp/SMS, email
        # for email, the patient itself for push (the gateway checks the
        # subscriptions). A phone-only patient must not 400 on a
        # WhatsApp/SMS send (issue #392 review).
        has_recipient = any(
            (channel in ("whatsapp", "sms") and patient is not None and patient.phone)
            or (channel == "email" and patient_email)
            or (channel == "push" and patient is not None)
            for channel in data.channels
        )
        if not has_recipient:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Patient has no contact address for the requested channels",
            )
    elif not patient_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not determine recipient email address",
        )

    # Enqueue the notification (force_send=True to bypass auto_send check).
    # Delivery happens asynchronously via the outbox dispatch job.
    msg = await NotificationGateway.enqueue(
        db=db,
        clinic_id=ctx.clinic_id,
        notification_type=data.notification_type,
        context=context,
        patient_id=patient.id if patient else None,
        to_address=patient_email,
        channels=data.channels,
        triggered_by_user_id=ctx.user.id,
        force_send=True,
    )

    if msg is not None and msg.status == "queued":
        return ApiResponse(
            data=ManualSendResponse(
                success=True,
                message="Notificación encolada para envío",
                log_id=msg.id,
            )
        )

    reason = msg.error_message if msg else "no se pudo encolar"
    return ApiResponse(
        data=ManualSendResponse(
            success=False,
            message=f"No se pudo enviar: {reason}",
            log_id=msg.id if msg else None,
        )
    )


# ============================================================================
# Conversation Endpoints (patient message thread + reply)
# ============================================================================


@router.get(
    "/channels",
    response_model=ApiResponse[ChannelAvailabilityResponse],
)
async def list_available_channels(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ChannelAvailabilityResponse]:
    """Channels with a registered adapter that is configured for this clinic.

    Same permission as the conversation thread — the card that gates on
    this renders for every role that can read the thread.
    """
    from .channels import Channel

    available: list[str] = []
    whatsapp_session_available = False
    for channel in Channel:
        adapter = await NotificationGateway._supporting_adapter(db, ctx.clinic_id, channel)
        if adapter is None:
            continue
        available.append(channel.value)
        if channel == Channel.WHATSAPP:
            whatsapp_session_available = getattr(adapter, "supports_session_replies", True)
    return ApiResponse(
        data=ChannelAvailabilityResponse(
            available=available, whatsapp_session_available=whatsapp_session_available
        )
    )


@router.get(
    "/conversations/{patient_id}",
    response_model=ApiResponse[list[ConversationMessageResponse]],
)
async def get_conversation(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.logs.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    channel: str | None = Query(default=None, max_length=20),
) -> ApiResponse[list[ConversationMessageResponse]]:
    """Return a patient's message thread (inbound + outbound), oldest first."""
    messages = await NotificationService.list_conversation(
        db, ctx.clinic_id, patient_id, channel=channel
    )
    return ApiResponse(data=[ConversationMessageResponse.model_validate(m) for m in messages])


@router.post(
    "/conversations/{patient_id}/reply",
    response_model=ApiResponse[ConversationMessageResponse],
    status_code=status.HTTP_201_CREATED,
)
async def reply_to_conversation(
    patient_id: UUID,
    data: ConversationReplyRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.send"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ConversationMessageResponse]:
    """Send a free-form reply to the patient (within the 24h session window)."""
    await _ensure_clinic_patient(db, ctx.clinic_id, patient_id)
    msg = await NotificationGateway.enqueue(
        db,
        ctx.clinic_id,
        "reply",
        context={},
        patient_id=patient_id,
        channels=[data.channel],
        message_kind="session",
        body_text=data.body,
        force_send=True,
        triggered_by_user_id=ctx.user.id,
    )
    if msg is None or msg.status == "skipped":
        reason = msg.error_message if msg else "no se pudo enviar"
        # Most common: the 24h free-form window is closed → needs a template.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "No se puede responder en texto libre: la ventana de 24h está "
                f"cerrada o el canal no está disponible ({reason})."
            ),
        )
    return ApiResponse(data=ConversationMessageResponse.model_validate(msg))


# ============================================================================
# SMTP Settings Endpoints
# ============================================================================


@router.get("/smtp-settings", response_model=ApiResponse[SmtpSettingsResponse])
async def get_smtp_settings(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[SmtpSettingsResponse]:
    """Get SMTP settings for the clinic.

    Returns the current SMTP configuration. Passwords are never returned,
    only a flag indicating if one is set.
    """
    settings = await NotificationService.get_or_create_smtp_settings(db, ctx.clinic_id)

    return ApiResponse(
        data=SmtpSettingsResponse(
            provider=settings.provider,
            host=settings.host,
            port=settings.port,
            username=settings.username,
            has_password=bool(settings.password_encrypted),
            use_tls=settings.use_tls,
            use_ssl=settings.use_ssl,
            from_email=settings.from_email,
            from_name=settings.from_name,
            is_active=settings.is_active,
            is_verified=settings.is_verified,
            last_verified_at=settings.last_verified_at,
        )
    )


@router.put("/smtp-settings", response_model=ApiResponse[SmtpSettingsResponse])
async def update_smtp_settings(
    data: SmtpSettingsUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[SmtpSettingsResponse]:
    """Update SMTP settings for the clinic.

    Passwords are encrypted before storage. If password is not provided
    in the update, the existing password is preserved.
    """
    settings = await NotificationService.update_smtp_settings(
        db, ctx.clinic_id, data.model_dump(exclude_unset=True)
    )

    return ApiResponse(
        data=SmtpSettingsResponse(
            provider=settings.provider,
            host=settings.host,
            port=settings.port,
            username=settings.username,
            has_password=bool(settings.password_encrypted),
            use_tls=settings.use_tls,
            use_ssl=settings.use_ssl,
            from_email=settings.from_email,
            from_name=settings.from_name,
            is_active=settings.is_active,
            is_verified=settings.is_verified,
            last_verified_at=settings.last_verified_at,
        )
    )


@router.post("/smtp-settings/test", response_model=ApiResponse[TestEmailResponse])
async def test_smtp_settings(
    data: SmtpTestRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[TestEmailResponse]:
    """Test SMTP connection with the provided settings.

    Sends a test email to verify the configuration before saving.
    On success, marks the SMTP settings as verified.
    """
    result = await NotificationService.test_smtp_settings(
        db=db,
        clinic_id=ctx.clinic_id,
        host=data.host,
        port=data.port,
        username=data.username,
        password=data.password,
        use_tls=data.use_tls,
        use_ssl=data.use_ssl,
        from_email=data.from_email,
        to_email=data.to_email,
    )

    return ApiResponse(
        data=TestEmailResponse(
            success=result.is_success,
            message="Conexión SMTP exitosa. Email de prueba enviado."
            if result.is_success
            else f"Error: {result.error_message}",
            provider="smtp",
        )
    )


# ============================================================================
# Test Email Endpoint
# ============================================================================


@router.post("/test", response_model=ApiResponse[TestEmailResponse])
async def test_email_connection(
    data: TestEmailRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.settings.write"))],
) -> ApiResponse[TestEmailResponse]:
    """Send a test email to verify email configuration.

    Requires admin permissions.
    """
    result = await NotificationService.test_email_connection(data.to_email)

    return ApiResponse(
        data=TestEmailResponse(
            success=result.is_success,
            message="Test email enviado correctamente"
            if result.is_success
            else f"Error: {result.error_message}",
            provider=result.provider,
        )
    )


# ============================================================================
# WebPush Subscriptions (T6)
# ============================================================================


@router.post(
    "/push/subscriptions",
    response_model=ApiResponse[PushSubscriptionResponse],
    status_code=status.HTTP_201_CREATED,
)
async def register_push_subscription(
    data: PushSubscriptionCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.push.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[PushSubscriptionResponse]:
    """Register (or refresh) a patient's browser subscription. Upserts on
    (clinic, endpoint): re-subscribing the same browser refreshes keys."""
    from .push import PushSubscriptionService

    try:
        row = await PushSubscriptionService.subscribe(
            db,
            ctx.clinic_id,
            data.patient_id,
            data.endpoint,
            data.keys.model_dump(),
            user_agent=data.user_agent,
        )
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return ApiResponse(data=PushSubscriptionResponse.model_validate(row))


@router.get(
    "/push/subscriptions",
    response_model=ApiResponse[list[PushSubscriptionResponse]],
)
async def list_push_subscriptions(
    patient_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.push.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[list[PushSubscriptionResponse]]:
    """List a patient's push subscriptions (keys never leave the server)."""
    from .push import PushSubscriptionService

    rows = await PushSubscriptionService.list_for_patient(db, ctx.clinic_id, patient_id)
    return ApiResponse(data=[PushSubscriptionResponse.model_validate(i) for i in rows])


@router.delete("/push/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_push_subscription(
    subscription_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.push.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    from .push import PushSubscriptionService

    if not await PushSubscriptionService.unsubscribe(db, ctx.clinic_id, subscription_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")


@router.get("/push/vapid-public-key", response_model=ApiResponse[dict])
async def get_vapid_public_key(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.push.read"))],
) -> ApiResponse[dict]:
    """Serve the deployment's VAPID public key for PushManager.subscribe."""
    from .channels.vapid import vapid_public_key

    public_key = vapid_public_key()
    if not public_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WebPush is not configured (DENTALPIN_VAPID_PRIVATE_KEY)",
        )
    return ApiResponse(data={"public_key": public_key})


# ============================================================================
# Patient subscribe flow (T6): staff mints a single-use token here; the
# patient's browser redeems it through the PUBLIC router
# (./public_router.py) — no staff auth, the token is the auth, same
# shape as budget public links (ADR 0006).
# ============================================================================


@router.post(
    "/push/subscribe-tokens",
    response_model=ApiResponse[PushSubscribeTokenResponse],
    status_code=status.HTTP_201_CREATED,
)
async def mint_push_subscribe_token(
    data: PushSubscribeTokenCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("notifications.push.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[PushSubscribeTokenResponse]:
    """Mint a single-use subscribe token for a patient (staff only)."""
    from .push import PushSubscribeTokenService

    try:
        row = await PushSubscribeTokenService.mint(db, ctx.clinic_id, data.patient_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")
    return ApiResponse(data=PushSubscribeTokenResponse.model_validate(row))
