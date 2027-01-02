"""Domain operations for clinic-scoped consent and immutable signatures."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re
import secrets
import unicodedata
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlparse

import qrcode
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError
from qrcode.constants import ERROR_CORRECT_M
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.rbac import has_permission_for
from app.core.events import event_bus
from app.core.events.types import EventType
from app.core.pdf_locales import PDF_LOCALES, format_pdf_datetime
from app.core.utils.dates import clinic_today, clinic_zone
from app.modules.patients.schemas import PatientExtendedUpdate
from app.modules.patients.service import PatientService

from .consent_links import (
    consent_counts_by_template,
    replace_template_treatments,
    treatments_by_template,
)
from .consent_markdown import render_consent_body
from .consent_pdf import (
    patient_birth,
    patient_id_document,
    professional_info,
    resolve_letterhead,
)
from .consent_variables import (
    BLANK,
    COMPLETABLE_VARIABLES,
    age_and_minor,
    build_values,
    consent_readiness,
    fill_template_variables,
)
from .exceptions import (
    ConsentConflictError,
    ConsentForbiddenError,
    ConsentNotFoundError,
    ConsentStorageError,
    ConsentValidationError,
)
from .models import (
    ConsentEvidence,
    ConsentSigningLink,
    ConsentTemplate,
    DocumentStatus,
    GeneratedDocument,
)
from .pdf import DocumentPDFService
from .service import (
    _documents_root,
    _invalidate_consent_links,
    _require_unsigned_consent,
    _write_pdf_bytes,
)

Purpose = Literal["sign", "revoke"]

ID_DOCUMENT_MAX_LENGTH = 32
# Deliberately loose, ASCII-only charset (A-Z, 0-9, "-", ".", "/"); no country-specific checksum.
_ID_DOCUMENT_RE = re.compile(r"[A-Za-z0-9./-]+")


def _fold_id_char(ch: str) -> str:
    """Map one NFKC-normalised character to what the ID check sees."""
    if ch.isspace() or unicodedata.category(ch) == "Cf":
        return ""  # spaces, zero-width characters and soft hyphens
    if unicodedata.category(ch) == "Pd":
        return "-"  # typographic dashes (U+2011, en dash, ...) typed or pasted on tablets
    if ch.isdecimal():
        return str(unicodedata.decimal(ch))  # Arabic-Indic, Persian, Devanagari... -> 0-9
    return ch


def _normalize_id_document(value: str | None, relationship: str) -> str | None:
    """Fold, compact and uppercase the signer's ID document.

    Required unless the signer is the patient. After NFKC (full-width ``"１２３"`` ->
    ``"123"``), whitespace and invisible format characters are dropped (IDs are often
    written in groups: ``"1234 5678 z"`` -> ``"12345678Z"``), typographic dashes become
    ``-`` and decimal digits of any script become ASCII (``"١٢٣"`` -> ``"123"``), so a
    native number pad still works and the stored value is ASCII. Only ASCII letters,
    digits and ``-./`` are then accepted; the charset is checked before uppercasing so
    that characters such as ``ß`` cannot become ASCII (``SS``). No country-specific
    checksum is applied.
    """
    compact = "".join(_fold_id_char(ch) for ch in unicodedata.normalize("NFKC", value or ""))
    if not compact:
        if relationship != "patient":
            raise ConsentValidationError(
                "Signer ID document required for guardian or representative"
            )
        return None
    if len(compact) > ID_DOCUMENT_MAX_LENGTH or not _ID_DOCUMENT_RE.fullmatch(compact):
        raise ConsentValidationError("Signer ID document is invalid")
    normalized = compact.upper()
    return normalized


def _signer_id_proposal(patient, overrides: dict) -> str | None:
    """The patient's ID number, to prefill the field when they sign themselves.

    The recorded one, or the one staff typed for this consent.

    ``None`` when there is none or it would not pass the signer check.
    """
    number = (patient.national_id or overrides.get("patient_id_document") or "").strip()
    if not number:
        return None
    try:
        return _normalize_id_document(number, "patient")
    except ConsentValidationError:
        return None


def _signing_url(token: str) -> str:
    """Use the configured patient-facing origin, matching agenda check-in."""
    origins = settings.allowed_origins_list
    try:
        parsed = urlparse(origins[0]) if origins else None
    except ValueError:
        parsed = None
    if not parsed or parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConsentValidationError("Set ALLOWED_ORIGINS to an http(s) patient-facing origin")
    return f"{parsed.scheme}://{parsed.netloc}/p/consent#{token}"


def _signing_qr(url: str) -> str:
    """Return a PNG data URL without sending its bearer link to a third party."""
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    png = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(png, format="PNG")
    return "data:image/png;base64," + base64.b64encode(png.getvalue()).decode("ascii")


def _template(
    t: ConsentTemplate,
    treatments: list[dict[str, str]] | None = None,
    consents_count: int = 0,
) -> dict:
    return {
        "id": str(t.id),
        "title": t.title,
        "body": t.body,
        "is_active": t.is_active,
        "purpose": t.purpose,
        "sort_order": t.sort_order,
        "treatments": treatments or [],
        "consents_count": consents_count,
    }


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _signature_data(value: str) -> str:
    prefix = "data:image/png;base64,"
    if not value.startswith(prefix):
        raise ConsentValidationError("A PNG signature is required")
    try:
        data = base64.b64decode(value[len(prefix) :], validate=True)
        if not data or len(data) > 1024 * 1024:
            raise ValueError("invalid size")
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG" or img.width * img.height > 4_000_000:
                raise ValueError("invalid dimensions")
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            image = img.convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            background.alpha_composite(image)
            if background.convert("L").getextrema()[0] >= 250:
                raise ValueError("blank signature")
    except (ValueError, OSError, UnidentifiedImageError):
        raise ConsentValidationError("Invalid PNG signature") from None
    return prefix + base64.b64encode(data).decode("ascii")


async def _document(
    db: AsyncSession, clinic_id: uuid.UUID, doc_id: uuid.UUID, *, lock: bool = False
) -> GeneratedDocument:
    stmt = select(GeneratedDocument).where(
        GeneratedDocument.id == doc_id,
        GeneratedDocument.status != DocumentStatus.DELETED,
        GeneratedDocument.clinic_id == clinic_id,
        GeneratedDocument.document_type == "informed_consent",
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    doc = (await db.execute(stmt)).scalar_one_or_none()
    if doc is None:
        raise ConsentNotFoundError("Consent not found")
    return doc


def _deletable(doc, has_evidence: bool) -> bool:
    """Any consent that was never signed or revoked: draft, preview or archived.

    Evidence of either purpose makes it permanent. The unsigned preview PDF
    (if any) is not evidence: it carries no signature and is removed with it.
    """
    return doc.status != DocumentStatus.DELETED and not has_evidence


def _remove_preview_file(clinic_id, doc) -> None:
    (_documents_root() / str(clinic_id) / f"{doc.id}.pdf").unlink(missing_ok=True)


async def _evidence(
    db: AsyncSession, doc_id: uuid.UUID, purpose: Purpose
) -> ConsentEvidence | None:
    return (
        await db.execute(
            select(ConsentEvidence).where(
                ConsentEvidence.document_id == doc_id,
                ConsentEvidence.purpose == purpose,
            )
        )
    ).scalar_one_or_none()


async def _link(db: AsyncSession, token: str) -> ConsentSigningLink:
    if len(token) > 128:
        raise ConsentNotFoundError("Link not found")
    link = (
        await db.execute(
            select(ConsentSigningLink).where(ConsentSigningLink.token_hash == _token_hash(token))
        )
    ).scalar_one_or_none()
    if not link or link.used_at or link.expires_at <= datetime.now(UTC):
        raise ConsentNotFoundError("Link not found or expired")
    return link


async def _resolve_active_professional(
    db: AsyncSession, clinic_id: uuid.UUID, professional_id: uuid.UUID
) -> User:
    """Return the active clinic practitioner for ``professional_id`` or raise 422.

    Uses the same criterion as ``GET /auth/professionals`` and clinical modules:
    an active user with a membership in ``clinic_id`` flagged ``is_professional``.
    Non-professionals are never accepted, even if they are the issuing staff user.
    """
    professional = (
        await db.execute(
            select(User)
            .join(ClinicMembership, ClinicMembership.user_id == User.id)
            .where(
                ClinicMembership.clinic_id == clinic_id,
                ClinicMembership.user_id == professional_id,
                ClinicMembership.is_professional.is_(True),
                User.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if professional is None:
        raise ConsentValidationError(
            "Selected professional must be an active practitioner of this clinic"
        )
    return professional


def _extract_overrides(overrides) -> dict[str, str | date]:
    if overrides is None:
        return {}
    raw = overrides.model_dump(exclude_none=True)
    result: dict[str, str | date] = {}
    for key in COMPLETABLE_VARIABLES:
        val = raw.get(key)
        if val is None:
            continue
        if isinstance(val, str):
            cleaned = " ".join(val.split())
            if cleaned:
                result[key] = cleaned
        elif isinstance(val, date):
            result[key] = val
    return result


def _serialize_overrides(values: dict[str, str | date]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, val in values.items():
        if key not in COMPLETABLE_VARIABLES:
            continue
        out[key] = val.isoformat() if isinstance(val, date) else str(val)
    return out


def _merge_stored_overrides(
    existing: object, incoming: dict[str, str | date]
) -> dict[str, str | date]:
    merged: dict[str, str | date] = {}
    if isinstance(existing, dict):
        for key in COMPLETABLE_VARIABLES:
            val = existing.get(key)
            if isinstance(val, str) and val.strip():
                if key == "patient_birth_date":
                    try:
                        merged[key] = date.fromisoformat(val.strip())
                    except ValueError:
                        pass
                else:
                    merged[key] = val.strip()
    merged.update(incoming)
    return merged


async def _apply_patient_overrides(
    db: AsyncSession,
    ctx,
    patient,
    overrides: dict[str, str | date],
    save_to_patient: bool,
) -> None:
    """Persist patient overrides to the patient record when requested and permitted.

    Never writes ``professional_license`` to ``User``; practitioner details are
    managed in Settings > Users.
    """
    if not save_to_patient:
        return
    patient_updates: dict[str, str | date] = {}
    if "patient_id_document" in overrides:
        patient_updates["national_id"] = overrides["patient_id_document"]
    if "patient_birth_date" in overrides:
        patient_updates["date_of_birth"] = overrides["patient_birth_date"]
    if "patient_phone" in overrides:
        patient_updates["phone"] = overrides["patient_phone"]
    if not patient_updates:
        return
    if not await has_permission_for(db, ctx.clinic_id, ctx.role, "patients.write"):
        raise ConsentForbiddenError("Permission denied: patients.write")
    try:
        validated = PatientExtendedUpdate.model_validate(patient_updates)
    except ValidationError as exc:
        raise ConsentValidationError(str(exc)) from exc
    await PatientService.update_patient(db, patient, validated.model_dump(exclude_unset=True))


class ConsentService:
    """Clinic-scoped consent operations; HTTP transport is handled by the router."""

    @staticmethod
    async def list_templates(ctx, db, include_archived: bool = False):
        stmt = select(ConsentTemplate).where(ConsentTemplate.clinic_id == ctx.clinic_id)
        if not include_archived:
            stmt = stmt.where(ConsentTemplate.is_active.is_(True))
        rows = list(
            (
                await db.execute(
                    stmt.order_by(
                        ConsentTemplate.sort_order, ConsentTemplate.title, ConsentTemplate.id
                    )
                )
            ).scalars()
        )
        ids = [t.id for t in rows]
        links = await treatments_by_template(db, ctx.clinic_id, ids)
        counts = await consent_counts_by_template(db, ctx.clinic_id, ids)
        return {"data": [_template(t, links.get(t.id), counts.get(t.id, 0)) for t in rows]}

    @staticmethod
    async def get_template_treatments(template_id, ctx, db):
        t = await ConsentService._clinic_template(template_id, ctx, db)
        links = await treatments_by_template(db, ctx.clinic_id, [t.id])
        return {"data": links[t.id]}

    @staticmethod
    async def set_template_treatments(template_id, catalog_item_ids, ctx, db):
        t = await ConsentService._clinic_template(template_id, ctx, db)
        return {"data": await replace_template_treatments(db, ctx.clinic_id, t, catalog_item_ids)}

    @staticmethod
    async def set_template_order(ids, ctx, db):
        """Positions follow ``ids``; templates not listed keep their place after them."""
        if len(set(ids)) != len(ids):
            raise ConsentValidationError("Duplicate template ids")
        rows = {
            t.id: t
            for t in (
                await db.execute(
                    select(ConsentTemplate).where(ConsentTemplate.clinic_id == ctx.clinic_id)
                )
            ).scalars()
        }
        if any(i not in rows for i in ids):
            raise ConsentValidationError("Unknown template in the order")
        for position, template_id in enumerate(ids, start=1):
            rows[template_id].sort_order = position * 10
        rest = sorted(
            (t for t in rows.values() if t.id not in set(ids)),
            key=lambda t: (t.sort_order, t.title),
        )
        for offset, template in enumerate(rest, start=len(ids) + 1):
            template.sort_order = offset * 10
        await db.flush()
        return {"data": [str(i) for i in ids]}

    @staticmethod
    async def create_template(data, ctx, db):
        title, body = data.title.strip(), data.body.strip()
        if not title or not body:
            raise ConsentValidationError("Title and text are required")
        t = ConsentTemplate(
            id=uuid.uuid4(),
            clinic_id=ctx.clinic_id,
            title=title,
            body=body,
            purpose=getattr(data, "purpose", None) or "treatment",
            sort_order=(
                await db.scalar(
                    select(func.coalesce(func.max(ConsentTemplate.sort_order), 0)).where(
                        ConsentTemplate.clinic_id == ctx.clinic_id
                    )
                )
            )
            + 10,
        )
        db.add(t)
        await db.flush()
        return {"data": _template(t)}

    @staticmethod
    async def _clinic_template(template_id, ctx, db) -> ConsentTemplate:
        t = (
            await db.execute(
                select(ConsentTemplate).where(
                    ConsentTemplate.id == template_id, ConsentTemplate.clinic_id == ctx.clinic_id
                )
            )
        ).scalar_one_or_none()
        if t is None:
            raise ConsentNotFoundError("Template not found")
        return t

    @staticmethod
    async def set_template_active(template_id, active: bool, ctx, db):
        """Archive (hide from the picker) or restore a template; idempotent."""
        t = await ConsentService._clinic_template(template_id, ctx, db)
        t.is_active = active
        await db.flush()
        return {"data": _template(t)}

    @staticmethod
    async def update_template(template_id, data, ctx, db):
        t = await ConsentService._clinic_template(template_id, ctx, db)
        if not data.title.strip() or not data.body.strip():
            raise ConsentValidationError("Title and text are required")
        t.title, t.body = data.title.strip(), data.body.strip()
        if getattr(data, "purpose", None):
            t.purpose = data.purpose
        await db.flush()
        links = await treatments_by_template(db, ctx.clinic_id, [t.id])
        counts = await consent_counts_by_template(db, ctx.clinic_id, [t.id])
        return {"data": _template(t, links[t.id], counts.get(t.id, 0))}

    @staticmethod
    async def consent_signature_status(patient_id, ctx, db, record_access):
        """Return signature state for one clinic-scoped patient's consents."""
        patient = await PatientService.get_patient(db, ctx.clinic_id, patient_id)
        if patient is None:
            raise ConsentNotFoundError("Patient not found")
        signed = exists().where(
            ConsentEvidence.clinic_id == ctx.clinic_id,
            ConsentEvidence.document_id == GeneratedDocument.id,
            ConsentEvidence.purpose == "sign",
        )
        revoked = exists().where(
            ConsentEvidence.clinic_id == ctx.clinic_id,
            ConsentEvidence.document_id == GeneratedDocument.id,
            ConsentEvidence.purpose == "revoke",
        )
        rows = (
            await db.execute(
                select(
                    GeneratedDocument.id,
                    GeneratedDocument.status,
                    GeneratedDocument.file_path,
                    signed.label("signed"),
                    revoked.label("revoked"),
                ).where(
                    GeneratedDocument.clinic_id == ctx.clinic_id,
                    GeneratedDocument.patient_id == patient_id,
                    GeneratedDocument.status != DocumentStatus.DELETED,
                    GeneratedDocument.document_type == "informed_consent",
                )
            )
        ).all()
        if rows:
            await record_access(patient_id, "documents")

        def statuses():
            return [
                {
                    "id": str(row.id),
                    "signed": row.signed,
                    "revoked": row.revoked,
                    "deletable": _deletable(row, row.signed or row.revoked),
                }
                for row in rows
            ]

        return {"data": await asyncio.to_thread(statuses)}

    @staticmethod
    async def create_consent(data, ctx, db):
        template = (
            await db.execute(
                select(ConsentTemplate).where(
                    ConsentTemplate.id == data.template_id,
                    ConsentTemplate.clinic_id == ctx.clinic_id,
                )
            )
        ).scalar_one_or_none()
        patient = await PatientService.get_patient(db, ctx.clinic_id, data.patient_id)
        if template is None or patient is None:
            raise ConsentNotFoundError("Patient or template not found")
        if not template.is_active:
            raise ConsentConflictError("Archived templates cannot be used for new consents")
        # Only treatment consents have a practitioner; the others are collected by the
        # clinic as data controller and never carry one.
        professional = None
        if template.purpose == "treatment":
            if data.professional_id is None:
                raise ConsentValidationError("A practitioner is required for treatment consents")
            professional = await _resolve_active_professional(
                db, ctx.clinic_id, data.professional_id
            )
        overrides = _extract_overrides(getattr(data, "overrides", None))
        await _apply_patient_overrides(
            db, ctx, patient, overrides, bool(getattr(data, "save_to_patient", False))
        )
        clinic = ctx.clinic
        communication_language = (clinic.settings or {}).get("communication_language", "es")
        locale = communication_language if communication_language in PDF_LOCALES else "en"
        values = build_values(
            patient=patient,
            clinic_name=DocumentPDFService._letterhead(clinic)["name"],
            user=professional,
            today=clinic_today(clinic.timezone),
            locale=locale,
            overrides=overrides,
        )
        missing = consent_readiness(template.body, values)
        text, unknown = fill_template_variables(template.body, values)
        content: dict[str, object] = {
            "text": text,
            "template_id": str(template.id),
        }
        if overrides:
            content["overrides"] = _serialize_overrides(overrides)
        doc = GeneratedDocument(
            id=uuid.uuid4(),
            clinic_id=ctx.clinic_id,
            patient_id=data.patient_id,
            document_type="informed_consent",
            title=template.title,
            status="draft",
            content=content,
            created_by=ctx.user_id,
            professional_id=professional.id if professional else None,
            template_id=template.id,
            purpose=template.purpose,
        )
        db.add(doc)
        await db.flush()
        result: dict[str, object] = {
            "id": str(doc.id),
            "professional_id": str(professional.id) if professional else None,
            "missing_variables": missing,
        }
        if unknown:
            result["unknown_variables"] = unknown
        return {"data": result}

    @staticmethod
    async def complete_consent(document_id, data, ctx, db):
        """Re-render an unsigned consent draft with completed missing data.

        Applies the same ``consent_variables`` escaping as creation, optionally
        updates the patient record when the caller holds ``patients.write``,
        and invalidates any pending signing links so no link can sign stale text.
        """
        doc = await _document(db, ctx.clinic_id, document_id, lock=True)
        await _require_unsigned_consent(db, doc)
        if doc.status == DocumentStatus.ARCHIVED:
            raise ConsentConflictError("Archived consents cannot be modified")
        raw_template_id = (doc.content or {}).get("template_id")
        if not raw_template_id:
            raise ConsentConflictError("Consent draft has no source template to re-render")
        try:
            template_uuid = uuid.UUID(str(raw_template_id))
        except ValueError:
            raise ConsentConflictError("Consent draft has an invalid source template") from None
        template = (
            await db.execute(
                select(ConsentTemplate).where(
                    ConsentTemplate.id == template_uuid,
                    ConsentTemplate.clinic_id == ctx.clinic_id,
                )
            )
        ).scalar_one_or_none()
        if template is None:
            raise ConsentConflictError("Source consent template not found")
        patient = await PatientService.get_patient(db, ctx.clinic_id, doc.patient_id)
        if patient is None:
            raise ConsentNotFoundError("Patient not found")
        professional = await db.get(User, doc.professional_id) if doc.professional_id else None
        incoming_overrides = _extract_overrides(getattr(data, "overrides", None))
        await _apply_patient_overrides(
            db, ctx, patient, incoming_overrides, bool(getattr(data, "save_to_patient", False))
        )
        merged_overrides = _merge_stored_overrides(
            (doc.content or {}).get("overrides"), incoming_overrides
        )
        clinic = ctx.clinic
        communication_language = (clinic.settings or {}).get("communication_language", "es")
        locale = communication_language if communication_language in PDF_LOCALES else "en"
        values = build_values(
            patient=patient,
            clinic_name=DocumentPDFService._letterhead(clinic)["name"],
            user=professional,
            today=clinic_today(clinic.timezone),
            locale=locale,
            overrides=merged_overrides,
        )
        missing = consent_readiness(template.body, values)
        text, unknown = fill_template_variables(template.body, values)
        await _invalidate_consent_links(db, doc)
        doc.file_path = None
        doc.status = DocumentStatus.DRAFT
        new_content: dict[str, object] = {
            "text": text,
            "template_id": str(template.id),
        }
        if merged_overrides:
            new_content["overrides"] = _serialize_overrides(merged_overrides)
        doc.content = new_content
        await db.flush()
        result: dict[str, object] = {
            "id": str(doc.id),
            "text": text,
            "missing_variables": missing,
        }
        if unknown:
            result["unknown_variables"] = unknown
        return {"data": result}

    @staticmethod
    async def preview_consent(document_id, ctx, db, record_access):
        """What the wizard shows before the tablet: the text and the strip, blanks marked.

        Unsigned, non-archived consents of the caller's clinic only. The blanks
        (``————``) are wrapped in ``<span class="consent-blank">`` in this
        response alone: the stored text and the PDF are untouched.
        """
        doc = await _document(db, ctx.clinic_id, document_id)
        await _require_unsigned_consent(db, doc)
        if doc.status == DocumentStatus.ARCHIVED:
            raise ConsentConflictError("Archived consents cannot be previewed")
        patient = await PatientService.get_patient(db, ctx.clinic_id, doc.patient_id)
        if patient is None:
            raise ConsentNotFoundError("Patient not found")
        professional = await db.get(User, doc.professional_id) if doc.professional_id else None
        content = doc.content or {}
        text = str(content.get("text") or "")
        template = None
        raw_template = doc.template_id or content.get("template_id")
        if raw_template:
            try:
                template_uuid = uuid.UUID(str(raw_template))
            except ValueError:
                template_uuid = None
            if template_uuid is not None:
                template = (
                    await db.execute(
                        select(ConsentTemplate).where(
                            ConsentTemplate.id == template_uuid,
                            ConsentTemplate.clinic_id == ctx.clinic_id,
                        )
                    )
                ).scalar_one_or_none()
        clinic = ctx.clinic
        communication_language = (clinic.settings or {}).get("communication_language", "es")
        locale = communication_language if communication_language in PDF_LOCALES else "en"
        stored = content.get("overrides")
        values = build_values(
            patient=patient,
            clinic_name=DocumentPDFService._letterhead(clinic)["name"],
            user=professional,
            today=clinic_today(clinic.timezone),
            locale=locale,
            overrides=_merge_stored_overrides(stored, {}),
        )
        missing = consent_readiness(template.body, values) if template else []
        body_html = render_consent_body(text).replace(
            BLANK, f'<span class="consent-blank">{BLANK}</span>'
        )
        await record_access(doc.patient_id, "documents")
        return {
            "data": {
                "id": str(doc.id),
                "title": doc.title,
                "body_html": body_html,
                "blank_count": text.count(BLANK),
                "missing_variables": missing,
                "strip": {
                    "patient_name": values["patient_name"],
                    "patient_id_document": values["patient_id_document"],
                    "patient_birth_date": values["patient_birth_date"],
                    "professional_name": values["professional_name"],
                    "professional_license": values["professional_license"],
                },
                "is_minor": age_and_minor(patient.date_of_birth, clinic_today(clinic.timezone))[1],
            }
        }

    @staticmethod
    async def delete_consent(document_id, ctx, db):
        doc = await _document(db, ctx.clinic_id, document_id, lock=True)
        has_evidence = await db.scalar(
            select(
                exists().where(
                    ConsentEvidence.clinic_id == ctx.clinic_id,
                    ConsentEvidence.document_id == doc.id,
                )
            )
        )
        if not _deletable(doc, bool(has_evidence)):
            raise ConsentConflictError("Signed or revoked consents cannot be deleted")

        await _invalidate_consent_links(db, doc)
        doc.status = DocumentStatus.DELETED
        doc.file_path = None
        await asyncio.to_thread(_remove_preview_file, doc.clinic_id, doc)
        # Keep the actor and time even when the optional journal is not installed.
        actor = str(ctx.user_id)
        now = datetime.now(UTC).isoformat()
        doc.content = {**doc.content, "deleted_by": actor, "deleted_at": now}
        await db.flush()
        await event_bus.publish(
            EventType.DOCUMENT_CONSENT_DELETED,
            {
                "clinic_id": str(doc.clinic_id),
                "document_id": str(doc.id),
                "patient_id": str(doc.patient_id),
                "actor_id": actor,
                "occurred_at": now,
            },
            db=db,
        )

    @staticmethod
    async def create_link(document_id, purpose, ctx, db, locale):
        doc = await _document(db, ctx.clinic_id, document_id, lock=True)
        if doc.status == "archived":
            raise ConsentConflictError("Archived consents cannot be signed")
        signed = await _evidence(db, doc.id, "sign")
        revoked = await _evidence(db, doc.id, "revoke")
        if (purpose == "sign" and signed) or (purpose == "revoke" and (not signed or revoked)):
            raise ConsentConflictError("Consent is not eligible for this operation")
        clinic = await db.get(Clinic, ctx.clinic_id)
        clinic_locale = (
            (clinic.settings or {}).get("communication_language", "es") if clinic else "es"
        )
        selected_locale = locale or (clinic_locale if clinic_locale in PDF_LOCALES else "en")
        token = secrets.token_urlsafe(32)
        url = _signing_url(token)
        qr_data_url = await asyncio.to_thread(_signing_qr, url)
        expires = datetime.now(UTC) + timedelta(minutes=30)
        db.add(
            ConsentSigningLink(
                id=uuid.uuid4(),
                clinic_id=ctx.clinic_id,
                document_id=doc.id,
                token_hash=_token_hash(token),
                purpose=purpose,
                locale=selected_locale,
                expires_at=expires,
            )
        )
        await db.flush()
        return {
            "data": {
                "token": token,
                "url": url,
                "qr_data_url": qr_data_url,
                "expires_at": expires.isoformat(),
            }
        }

    @staticmethod
    async def public_consent(db, token):
        initial = await _link(db, token)
        # Recheck the link after acquiring the same document lock as edits and
        # signing: a view that raced an edit must not reveal the changed text.
        doc = await _document(db, initial.clinic_id, initial.document_id, lock=True)
        link = (
            await db.execute(
                select(ConsentSigningLink)
                .where(ConsentSigningLink.id == initial.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if (
            link.used_at
            or link.expires_at <= datetime.now(UTC)
            or doc.status == "archived"
            or await _evidence(db, doc.id, link.purpose)
        ):
            raise ConsentNotFoundError("Link not found or expired")
        patient = await PatientService.get_patient(db, link.clinic_id, doc.patient_id)
        clinic = await db.get(Clinic, link.clinic_id)
        if not patient or not clinic:
            raise ConsentNotFoundError("Consent not found")
        professional = await db.get(User, doc.professional_id) if doc.professional_id else None
        overrides = doc.content.get("overrides")
        overrides = overrides if isinstance(overrides, dict) else {}
        payload = {
            "title": doc.title,
            "text": doc.content["text"],
            # The page renders this, never ``text`` (#1171). Same renderer as the PDF.
            "body_html": render_consent_body(doc.content["text"]),
            "patient": f"{patient.first_name} {patient.last_name}",
            # Same values the signed PDF prints, so the page and the PDF agree (#1871).
            "patient_id_document": patient_id_document(patient, overrides),
            "patient_birth": patient_birth(patient, overrides, link.locale),
            "signer_id_proposal": _signer_id_proposal(patient, overrides),
            "clinic": clinic.name,
            "purpose": link.purpose,
            "locale": link.locale,
        }
        if professional is not None:
            payload["professional"] = f"{professional.first_name} {professional.last_name}"
            _, license_no = professional_info(professional, overrides)
            if license_no:
                payload["professional_license"] = license_no
        # Same letterhead logo as the PDF (inline ``data:image/`` only). The page shows
        # no extra patient data beyond the ID document and birth date above.
        logo = resolve_letterhead(clinic).get("logo") or ""
        if logo.startswith("data:image/"):
            payload["clinic_logo"] = logo
        return {"data": payload}

    @staticmethod
    async def sign_consent(data, db, token, client_ip, user_agent):
        signature = _signature_data(data.signature)
        name = data.signer_name.strip()
        if not name:
            raise ConsentValidationError("Signer name required")
        id_document = _normalize_id_document(data.signer_id_document, data.relationship_to_patient)
        initial = await _link(db, token)
        doc = await _document(db, initial.clinic_id, initial.document_id, lock=True)
        link = (
            await db.execute(
                select(ConsentSigningLink)
                .where(ConsentSigningLink.id == initial.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        now = datetime.now(UTC)
        if (
            doc.status == "archived"
            or link.used_at
            or link.expires_at <= now
            or await _evidence(db, doc.id, link.purpose)
        ):
            raise ConsentConflictError("Link is no longer valid")
        if link.purpose == "revoke" and not await _evidence(db, doc.id, "sign"):
            raise ConsentConflictError("Consent is not signed")
        patient = await PatientService.get_patient(db, link.clinic_id, doc.patient_id)
        clinic = await db.get(Clinic, link.clinic_id)
        if not patient or not clinic:
            raise ConsentNotFoundError("Consent not found")
        # A transient render snapshot: ``doc.content`` never stores it, and the
        # signed PDF is kept as bytes, so only new signatures use this format.
        signed_local = now.astimezone(clinic_zone(clinic.timezone))
        content = {
            **doc.content,
            "signature": signature,
            "signer_name": name,
            "relationship_to_patient": data.relationship_to_patient,
            "signer_id_document": id_document,
            "signed_at": (
                f"{format_pdf_datetime(signed_local, link.locale)} {signed_local.strftime('%Z')}"
            ),
            "purpose": link.purpose,
        }
        professional = await db.get(User, doc.professional_id) if doc.professional_id else None
        snapshot = SimpleNamespace(
            document_type="informed_consent",
            content=content,
            title=doc.title,
            professional_id=doc.professional_id,
        )
        pdf = await DocumentPDFService.generate_pdf(
            snapshot, clinic, patient, link.locale, professional=professional
        )
        if not pdf.startswith(b"%PDF-"):
            raise ConsentStorageError("PDF generation failed")
        evidence_id = uuid.uuid4()
        target = _documents_root() / str(link.clinic_id) / f"consent-{evidence_id}.pdf"
        await asyncio.to_thread(_write_pdf_bytes, target, pdf)
        stored_pdf = await asyncio.to_thread(target.read_bytes)
        if stored_pdf != pdf:
            raise ConsentStorageError("Signed PDF could not be stored intact")
        db.add(
            ConsentEvidence(
                id=evidence_id,
                clinic_id=link.clinic_id,
                document_id=doc.id,
                purpose=link.purpose,
                signer_name=name,
                relationship_to_patient=data.relationship_to_patient,
                signer_id_document=id_document,
                signed_at=now,
                ip_address=client_ip[:45] if client_ip else None,
                user_agent=user_agent[:1000],
                sha256=hashlib.sha256(stored_pdf).hexdigest(),
                file_path=f"documents/{link.clinic_id}/consent-{evidence_id}.pdf",
            )
        )
        link.used_at = now
        if link.purpose == "sign":
            doc.status = "generated"
            doc.file_path = f"documents/{link.clinic_id}/consent-{evidence_id}.pdf"
        await db.flush()
        if link.purpose == "sign":
            payload = {
                "document_id": str(doc.id),
                "clinic_id": str(doc.clinic_id),
                "patient_id": str(doc.patient_id),
                "document_type": doc.document_type,
                "title": doc.title,
            }
            # The patient signs on a public link, so no staff user acted:
            # no ``generated_by``, and the author goes under ``authored_by``
            # (outside the journal's actor keys) so the row stays
            # unattributed instead of naming the preparer (#1409).
            if doc.created_by is not None:
                payload["authored_by"] = str(doc.created_by)
            await event_bus.publish(EventType.DOCUMENT_GENERATED, payload, db=db)
        return {"data": {"signed": True}}

    @staticmethod
    async def list_evidence(document_id, ctx, db, record_access):
        doc = await _document(db, ctx.clinic_id, document_id)
        rows = (
            await db.execute(
                select(ConsentEvidence).where(
                    ConsentEvidence.document_id == document_id,
                    ConsentEvidence.clinic_id == ctx.clinic_id,
                )
            )
        ).scalars()
        await record_access(doc.patient_id, "documents")
        return {
            "data": [
                {
                    "purpose": e.purpose,
                    "signed_at": e.signed_at.isoformat(),
                    "signer_name": e.signer_name,
                    "relationship_to_patient": e.relationship_to_patient,
                    "signer_id_document": e.signer_id_document,
                    "ip_address": e.ip_address,
                    "user_agent": e.user_agent,
                    "sha256": e.sha256,
                }
                for e in rows
            ]
        }

    @staticmethod
    async def download_evidence(document_id, purpose, ctx, db, record_access):
        doc = await _document(db, ctx.clinic_id, document_id)
        evidence = await _evidence(db, doc.id, purpose)
        if evidence is None:
            raise ConsentNotFoundError("Evidence not found")
        target = _documents_root() / str(ctx.clinic_id) / f"consent-{evidence.id}.pdf"
        try:
            data = await asyncio.to_thread(Path.read_bytes, target)
        except OSError:
            raise ConsentNotFoundError("Evidence file missing") from None
        if not secrets.compare_digest(hashlib.sha256(data).hexdigest(), evidence.sha256):
            raise ConsentConflictError("Evidence file integrity check failed")
        await record_access(doc.patient_id, "document_pdf", action="download")
        return data
