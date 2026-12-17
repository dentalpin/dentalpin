"""whatsapp_evolution HTTP surface — mounted at ``/api/v1/whatsapp_evolution/``.

Settings endpoints need ``whatsapp_evolution.settings.*``. ``/webhook/{token}``
is PUBLIC (Evolution posts there); the random per-clinic token in the path is
the authentication.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.router import limiter
from app.core.schemas import ApiResponse
from app.database import get_db
from app.modules.notifications.gateway import NotificationGateway

from . import client
from .service import EvolutionService, br_variants, jid_to_phone

logger = logging.getLogger(__name__)
router = APIRouter()


class EvolutionSettingsResponse(BaseModel):
    server_configured: bool
    instance_name: str | None
    state: str | None
    is_active: bool
    connected_number: str | None
    profile_name: str | None
    last_delivery_at: datetime | None
    last_error: str | None


class EvolutionConnectResponse(BaseModel):
    state: str
    qr: str | None = None


class EvolutionTestRequest(BaseModel):
    to_number: str = Field(..., max_length=32)


def _response(settings, state: str | None) -> EvolutionSettingsResponse:
    return EvolutionSettingsResponse(
        server_configured=client.is_configured(),
        instance_name=settings.instance_name if settings else None,
        state=state,
        is_active=bool(settings and settings.is_active),
        connected_number=settings.connected_number if settings else None,
        profile_name=settings.profile_name if settings else None,
        last_delivery_at=settings.last_delivery_at if settings else None,
        last_error=settings.last_error if settings else None,
    )


@router.get("/settings", response_model=ApiResponse[EvolutionSettingsResponse])
async def get_settings(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("whatsapp_evolution.settings.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EvolutionSettingsResponse]:
    settings = await EvolutionService.get_settings(db, ctx.clinic_id)
    state = None
    if settings is not None and client.is_configured():
        state = await EvolutionService.refresh_status(db, settings)
    return ApiResponse(data=_response(settings, state))


@router.post("/connect", response_model=ApiResponse[EvolutionConnectResponse])
async def connect(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("whatsapp_evolution.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EvolutionConnectResponse]:
    if not client.is_configured():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="evolution_not_configured"
        )
    try:
        res = await EvolutionService.connect(db, ctx.clinic_id)
    except client.EvolutionError as exc:
        logger.warning("evolution connect failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)[:300])
    return ApiResponse(data=EvolutionConnectResponse(**res))


@router.post("/disconnect", response_model=ApiResponse[EvolutionSettingsResponse])
async def disconnect(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("whatsapp_evolution.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[EvolutionSettingsResponse]:
    await EvolutionService.disconnect(db, ctx.clinic_id)
    settings = await EvolutionService.get_settings(db, ctx.clinic_id)
    return ApiResponse(data=_response(settings, "close"))


@router.post("/test", response_model=ApiResponse[dict])
async def test_send(
    data: EvolutionTestRequest,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("whatsapp_evolution.settings.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[dict]:
    ok, error = await EvolutionService.send_test(db, ctx.clinic_id, data.to_number)
    return ApiResponse(data={"success": ok, "error": error})


def _text_of(message: dict) -> str:
    if not isinstance(message, dict):
        return ""
    if message.get("conversation"):
        return message["conversation"]
    ext = message.get("extendedTextMessage") or {}
    if ext.get("text"):
        return ext["text"]
    for kind, label in (
        ("imageMessage", "[image]"),
        ("videoMessage", "[video]"),
        ("documentMessage", "[document]"),
        ("audioMessage", "[audio]"),
        ("stickerMessage", "[sticker]"),
        ("locationMessage", "[location]"),
        ("contactMessage", "[contact]"),
    ):
        part = message.get(kind)
        if part is not None:
            caption = (part or {}).get("caption") or (part or {}).get("fileName") or ""
            return f"{label} {caption}".strip()
    return ""


_STATUS = {"DELIVERY_ACK": "delivered", "READ": "read", "PLAYED": "read", "ERROR": "failed"}


@router.post("/webhook/{token}")
@limiter.limit("300/minute")
async def webhook(
    token: str,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    settings = await EvolutionService.by_webhook_token(db, token)
    if settings is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    try:
        payload = json.loads(await request.body())
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid json")

    event = str(payload.get("event") or "").lower().replace("_", ".")
    data = payload.get("data") or {}

    if event == "connection.update":
        state = data.get("state")
        if state in ("open", "close"):
            settings.is_active = state == "open"
            if state == "open" and data.get("wuid"):
                settings.connected_number = jid_to_phone(data["wuid"]) or settings.connected_number
            await db.flush()
        return {"ok": True}

    if event == "messages.upsert":
        items = data if isinstance(data, list) else [data]
        for item in items:
            key = item.get("key") or {}
            if key.get("fromMe"):
                continue
            jid = key.get("remoteJid") or ""
            if jid.endswith("@g.us") or jid == "status@broadcast":
                continue
            if jid.endswith("@lid"):
                jid = key.get("remoteJidAlt") or key.get("senderPn") or ""
            phone = jid_to_phone(jid)
            body = _text_of(item.get("message") or {})
            if not phone or not body:
                continue
            ts = item.get("messageTimestamp")
            try:
                occurred = datetime.fromtimestamp(int(ts), tz=UTC) if ts else None
            except (TypeError, ValueError):
                occurred = None
            patient = None
            for candidate in br_variants(phone):
                patient = await NotificationGateway.resolve_patient_by_phone(
                    db, settings.clinic_id, candidate
                )
                if patient:
                    break
            await NotificationGateway.record_inbound_reply(
                db,
                settings.clinic_id,
                channel="whatsapp",
                from_address=phone,
                body=body[:4000],
                patient_id=patient.id if patient else None,
                provider_message_id=key.get("id"),
                occurred_at=occurred,
            )
        return {"ok": True}

    if event == "messages.update":
        items = data if isinstance(data, list) else [data]
        for item in items:
            mapped = _STATUS.get(str(item.get("status") or "").upper())
            mid = item.get("keyId") or (item.get("key") or {}).get("id")
            if mapped and mid and item.get("fromMe", True):
                await NotificationGateway.record_delivery_status(
                    db, settings.clinic_id, mid, mapped
                )
        return {"ok": True}

    return {"ok": True}
