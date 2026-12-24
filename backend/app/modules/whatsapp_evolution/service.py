"""whatsapp_evolution business logic: instance lifecycle, status, sending."""

from __future__ import annotations

import os
import re
import secrets
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from . import client
from .models import WhatsappEvolutionSettings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

WEBHOOK_EVENTS = ["MESSAGES_UPSERT", "MESSAGES_UPDATE", "CONNECTION_UPDATE"]


def webhook_url(token: str) -> str:
    base = (os.environ.get("EVOLUTION_WEBHOOK_BASE") or os.environ.get("PUBLIC_URL") or "").rstrip(
        "/"
    )
    return f"{base}/api/v1/whatsapp_evolution/webhook/{token}"


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def normalize_br(number: str) -> str:
    """WhatsApp JIDs of older Brazilian mobiles omit the 9th digit
    (55 + area code + 8 digits). Patients are usually stored with it, so put it back."""
    d = digits(number)
    if d.startswith("55") and len(d) == 12 and d[4] in "6789":
        d = d[:4] + "9" + d[4:]
    return d


def br_variants(phone: str) -> list[str]:
    """The same Brazilian mobile with and without the 9th digit, so a
    patient stored either way is still found (both forms are one WhatsApp
    account). Other countries: a single variant."""
    d = digits(phone)
    out = ["+" + d]
    if d.startswith("55") and len(d) == 13 and d[4] == "9":
        out.append("+" + d[:4] + d[5:])
    elif d.startswith("55") and len(d) == 12 and d[4] in "6789":
        out.append("+" + d[:4] + "9" + d[4:])
    return out


def jid_to_phone(jid: str | None) -> str:
    if not jid or "@" not in jid:
        return ""
    user, _, server = jid.partition("@")
    if server not in ("s.whatsapp.net", "c.us"):
        return ""
    return "+" + normalize_br(user.split(":")[0])


class EvolutionService:
    @staticmethod
    async def get_settings(db: AsyncSession, clinic_id: UUID) -> WhatsappEvolutionSettings | None:
        return (
            await db.execute(
                select(WhatsappEvolutionSettings).where(
                    WhatsappEvolutionSettings.clinic_id == clinic_id
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def by_webhook_token(db: AsyncSession, token: str) -> WhatsappEvolutionSettings | None:
        if not token or len(token) < 20:
            return None
        return (
            await db.execute(
                select(WhatsappEvolutionSettings).where(
                    WhatsappEvolutionSettings.webhook_token == token
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def _ensure_row(db: AsyncSession, clinic_id: UUID) -> WhatsappEvolutionSettings:
        settings = await EvolutionService.get_settings(db, clinic_id)
        if settings is None:
            settings = WhatsappEvolutionSettings(
                clinic_id=clinic_id,
                instance_name=f"dentalpin-{str(clinic_id)[:8]}",
                webhook_token=secrets.token_urlsafe(32),
                is_active=False,
            )
            db.add(settings)
            await db.flush()
        return settings

    @staticmethod
    async def _configure_instance(settings: WhatsappEvolutionSettings) -> None:
        """Webhook + behaviour (incoming messages are marked as read, groups ignored)."""
        name = settings.instance_name
        await client.request(
            "POST",
            f"/webhook/set/{name}",
            json={
                "webhook": {
                    "enabled": True,
                    "url": webhook_url(settings.webhook_token),
                    "byEvents": False,
                    "base64": False,
                    "events": WEBHOOK_EVENTS,
                }
            },
        )
        await client.request(
            "POST",
            f"/settings/set/{name}",
            json={
                "rejectCall": False,
                "msgCall": "",
                "groupsIgnore": True,
                "alwaysOnline": False,
                "readMessages": True,
                "readStatus": False,
                "syncFullHistory": False,
            },
        )

    @staticmethod
    async def connect(db: AsyncSession, clinic_id: UUID) -> dict:
        """Create the clinic's instance if needed and return its QR code.

        Returns ``{"state": "open"|"connecting"|"close", "qr": data-uri|None}``.
        """
        settings = await EvolutionService._ensure_row(db, clinic_id)
        name = settings.instance_name
        exists = True
        try:
            await client.request("GET", f"/instance/connectionState/{name}")
        except client.EvolutionError as exc:
            if "404" in str(exc):
                exists = False
            else:
                raise
        if not exists:
            created = await client.request(
                "POST",
                "/instance/create",
                json={
                    "instanceName": name,
                    "integration": "WHATSAPP-BAILEYS",
                    "qrcode": True,
                    "groupsIgnore": True,
                    "readMessages": True,
                    "rejectCall": False,
                    "alwaysOnline": False,
                    "syncFullHistory": False,
                },
            )
            await EvolutionService._configure_instance(settings)
            qr = ((created or {}).get("qrcode") or {}).get("base64")
            if qr:
                return {"state": "connecting", "qr": qr}
        else:
            await EvolutionService._configure_instance(settings)

        state = await EvolutionService.refresh_status(db, settings)
        if state == "open":
            return {"state": "open", "qr": None}
        res = await client.request("GET", f"/instance/connect/{name}")
        qr = (res or {}).get("base64")
        return {"state": state or "connecting", "qr": qr}

    @staticmethod
    async def refresh_status(db: AsyncSession, settings: WhatsappEvolutionSettings) -> str | None:
        """Read the live connection state and the connected number."""
        try:
            res = await client.request("GET", f"/instance/connectionState/{settings.instance_name}")
        except client.EvolutionError as exc:
            settings.last_error = str(exc)[:500]
            await db.flush()
            return None
        state = ((res or {}).get("instance") or {}).get("state")
        settings.is_active = state == "open"
        if state == "open":
            try:
                inst = await client.request(
                    "GET",
                    "/instance/fetchInstances",
                    params={"instanceName": settings.instance_name},
                )
                row = inst[0] if isinstance(inst, list) and inst else {}
                owner = row.get("ownerJid") or (row.get("instance") or {}).get("owner")
                if owner:
                    settings.connected_number = jid_to_phone(owner) or settings.connected_number
                settings.profile_name = (row.get("profileName") or "")[
                    :200
                ] or settings.profile_name
            except client.EvolutionError:
                pass
        await db.flush()
        return state

    @staticmethod
    async def disconnect(db: AsyncSession, clinic_id: UUID) -> None:
        settings = await EvolutionService.get_settings(db, clinic_id)
        if settings is None:
            return
        try:
            await client.request("DELETE", f"/instance/logout/{settings.instance_name}")
        except client.EvolutionError:
            pass
        settings.is_active = False
        settings.connected_number = None
        settings.profile_name = None
        await db.flush()

    @staticmethod
    async def send_text(settings: WhatsappEvolutionSettings, to: str, text: str) -> str | None:
        """Send a text; ``delay`` makes WhatsApp show "typing…" first.
        Returns Evolution's message id (``key.id``)."""
        number = digits(to)
        res = await client.request(
            "POST",
            f"/message/sendText/{settings.instance_name}",
            json={"number": number, "text": text, "delay": 1200, "linkPreview": True},
        )
        key = (res or {}).get("key") or {}
        return key.get("id")

    @staticmethod
    async def send_test(db: AsyncSession, clinic_id: UUID, to: str) -> tuple[bool, str | None]:
        settings = await EvolutionService.get_settings(db, clinic_id)
        if settings is None or not settings.is_active:
            return False, "not_connected"
        try:
            await EvolutionService.send_text(
                settings, to, "DentalPin test: the clinic's WhatsApp is connected. ✅"
            )
        except client.EvolutionError as exc:
            settings.last_error = str(exc)[:500]
            await db.flush()
            return False, str(exc)[:300]
        settings.last_delivery_at = datetime.now(UTC)
        settings.last_error = None
        await db.flush()
        return True, None
