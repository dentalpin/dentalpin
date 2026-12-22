"""whatsapp_kapso business logic: credentials, template sync, webhook verify."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email.encryption import decrypt_password, encrypt_password
from app.core.pdf_locales import PDF_LOCALES
from app.modules.notifications.service import NotificationService

from . import client
from .models import WhatsappKapsoSettings, WhatsappKapsoTemplate

_CLEARABLE = ("business_account_id", "display_phone_number")


class PhoneNumberIdTakenError(ValueError):
    """Another clinic already routes this Kapso ``phone_number_id``."""


class TemplateNotSyncedError(LookupError):
    """The template name/language is not among the clinic's synced templates."""


# DentalPin communication locales that keep a region (pt-BR, zh-CN). Every
# other Meta template language (``en_US``, ``es_MX``, ``pt_PT``) serves its
# base language.
_REGIONAL_LOCALES = frozenset(code for code in PDF_LOCALES if "-" in code)


def locale_for_language(language: str) -> str:
    """The DentalPin locale a Meta template language code serves."""
    code = language.replace("_", "-")
    if code in _REGIONAL_LOCALES:
        return code
    return code.split("-", 1)[0].lower()


class KapsoService:
    """All clinic-scoped. Secrets encrypted at rest (Fernet)."""

    @staticmethod
    async def get_settings(db: AsyncSession, clinic_id: UUID) -> WhatsappKapsoSettings | None:
        return (
            await db.execute(
                select(WhatsappKapsoSettings).where(WhatsappKapsoSettings.clinic_id == clinic_id)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def resolve_by_phone_number_id(
        db: AsyncSession, phone_number_id: str
    ) -> list[WhatsappKapsoSettings]:
        """Webhook tenant resolution — NEVER trust a clinic_id in the payload.

        Returns every clinic configured with this ``phone_number_id``; the
        webhook keeps the one whose secret verifies the signature. The
        column is not unique, and a second clinic saving the same id must
        not cut the first one off (#972).
        """
        return list(
            (
                await db.execute(
                    select(WhatsappKapsoSettings)
                    .where(WhatsappKapsoSettings.phone_number_id == phone_number_id)
                    .order_by(WhatsappKapsoSettings.id)
                )
            ).scalars()
        )

    @staticmethod
    async def upsert_settings(
        db: AsyncSession, clinic_id: UUID, data: dict
    ) -> WhatsappKapsoSettings:
        new_number = data.get("phone_number_id")
        if new_number:
            taken = await db.scalar(
                select(WhatsappKapsoSettings.id).where(
                    WhatsappKapsoSettings.phone_number_id == new_number,
                    WhatsappKapsoSettings.clinic_id != clinic_id,
                )
            )
            if taken is not None:
                raise PhoneNumberIdTakenError(
                    "Este phone_number_id ya está configurado en otra clínica."
                )
        settings = await KapsoService.get_settings(db, clinic_id)
        if settings is None:
            settings = WhatsappKapsoSettings(
                clinic_id=clinic_id, api_key_encrypted="", webhook_secret_encrypted=""
            )
            db.add(settings)

        if data.get("api_key"):
            settings.api_key_encrypted = encrypt_password(data["api_key"])
        if data.get("webhook_secret"):
            settings.webhook_secret_encrypted = encrypt_password(data["webhook_secret"])
        if data.get("phone_number_id") is not None:
            settings.phone_number_id = data["phone_number_id"]
        # Optional, not secrets: an explicit null (or "") clears them, an
        # omitted key leaves them alone (#1506). The router passes
        # ``model_dump(exclude_unset=True)``.
        for field in _CLEARABLE:
            if field in data:
                setattr(settings, field, data[field] or None)
        if "is_active" in data and data["is_active"] is not None:
            settings.is_active = data["is_active"]
        # Credential change resets verification.
        if data.get("api_key") or data.get("phone_number_id"):
            settings.is_verified = False
        await db.commit()
        await db.refresh(settings)
        return settings

    @staticmethod
    def verify_signature(settings: WhatsappKapsoSettings, raw_body: bytes, signature: str) -> bool:
        """HMAC-SHA256(raw_body, webhook_secret), constant-time compare."""
        secret = decrypt_password(settings.webhook_secret_encrypted)
        if not secret or not signature:
            return False
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)

    @staticmethod
    async def sync_templates(db: AsyncSession, clinic_id: UUID) -> list[WhatsappKapsoTemplate]:
        settings = await KapsoService.get_settings(db, clinic_id)
        if settings is None or not settings.business_account_id:
            raise ValueError("Kapso no configurado (falta business_account_id).")
        api_key = decrypt_password(settings.api_key_encrypted)
        raw = await client.list_templates(api_key, settings.business_account_id)

        now = datetime.now(UTC)
        out: list[WhatsappKapsoTemplate] = []
        for t in raw:
            name, lang = t.get("name"), t.get("language")
            if not name or not lang:
                continue
            existing = (
                await db.execute(
                    select(WhatsappKapsoTemplate).where(
                        WhatsappKapsoTemplate.clinic_id == clinic_id,
                        WhatsappKapsoTemplate.name == name,
                        WhatsappKapsoTemplate.language == lang,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                existing = WhatsappKapsoTemplate(clinic_id=clinic_id, name=name, language=lang)
                db.add(existing)
            existing.status = (t.get("status") or "").lower()
            existing.category = t.get("category")
            existing.synced_at = now
            out.append(existing)
        settings.last_template_sync_at = now
        await db.commit()
        return out

    @staticmethod
    async def map_template(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        notification_type: str,
        template_name: str,
        template_language: str | None = None,
        locale: str | None = None,
    ) -> tuple[str, WhatsappKapsoTemplate]:
        """Bind a notification type to a synced template, writing the mapping
        into notifications via its public seam (the gateway resolves it).

        The mapping is stored under the DentalPin locale the template's own
        Meta language serves (``en_US`` -> ``en``), never a locale the caller
        picked, because the gateway matches WhatsApp templates on the exact
        patient locale (#1680). ``template_language`` names the synced
        template; without it, ``locale`` only narrows a name synced in
        several languages. Returns ``(locale, template)``.

        Raises ``TemplateNotSyncedError`` for a template that was not synced
        and ``ValueError`` when the name matches several languages.
        """
        query = select(WhatsappKapsoTemplate).where(
            WhatsappKapsoTemplate.clinic_id == clinic_id,
            WhatsappKapsoTemplate.name == template_name,
        )
        if template_language:
            query = query.where(WhatsappKapsoTemplate.language == template_language)
        candidates = list((await db.execute(query)).scalars().all())
        if not template_language and locale:
            candidates = [
                t
                for t in candidates
                if t.language == locale or locale_for_language(t.language) == locale
            ]
        if not candidates:
            raise TemplateNotSyncedError(template_name)
        if len(candidates) > 1:
            raise ValueError("Template exists in several languages; pass template_language.")
        tmpl = candidates[0]
        mapped_locale = locale_for_language(tmpl.language)
        await NotificationService.upsert_provider_template(
            db,
            clinic_id,
            template_key=notification_type,
            locale=mapped_locale,
            provider_template_name=template_name,
            provider_template_status=tmpl.status,
            channel="whatsapp",
        )
        return mapped_locale, tmpl

    @staticmethod
    async def provider_language(
        db: AsyncSession, clinic_id: UUID, template_name: str, locale: str
    ) -> str:
        """The Meta language code to send ``template_name`` in for ``locale``.

        Meta needs the template's own code (``en_US``, ``pt_BR``), not the
        DentalPin locale. Prefers an exact code, then an approved synced
        language serving the locale; falls back to ``locale`` itself.
        """
        rows = (
            (
                await db.execute(
                    select(WhatsappKapsoTemplate).where(
                        WhatsappKapsoTemplate.clinic_id == clinic_id,
                        WhatsappKapsoTemplate.name == template_name,
                    )
                )
            )
            .scalars()
            .all()
        )
        if any(t.language == locale for t in rows):
            return locale
        serving = sorted(
            (t for t in rows if locale_for_language(t.language) == locale),
            key=lambda t: (t.status != "approved", t.language),
        )
        return serving[0].language if serving else locale

    @staticmethod
    async def test_connection(
        db: AsyncSession, clinic_id: UUID, to_number: str, template_name: str, language: str = "es"
    ) -> tuple[bool, str | None]:
        settings = await KapsoService.get_settings(db, clinic_id)
        if settings is None:
            return False, "no configurado"
        api_key = decrypt_password(settings.api_key_encrypted)
        payload = client.template_payload(to_number, template_name, language, [])
        try:
            await client.send_message(api_key, settings.phone_number_id, payload)
        except client.KapsoError as exc:
            return False, str(exc)[:300]
        settings.is_verified = True
        settings.last_verified_at = datetime.now(UTC)
        await db.commit()
        return True, None
