"""Tablet link: issue a bearer link, show the form and receive the signed answers.

Only the SHA-256 of the token is stored. The token travels in the URL fragment
and reaches the API in the Authorization header, like the consent signing link.
"""

import base64
import hashlib
import io
import secrets
from datetime import UTC, datetime
from urllib.parse import urlparse
from uuid import UUID

import qrcode
from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError
from qrcode.constants import ERROR_CORRECT_M
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic
from app.core.pdf_letterhead import letterhead_overrides
from app.core.utils.dates import clinic_today_for
from app.modules.patients.models import Patient

from . import service
from .models import FormVersion, Intake
from .schemas import FormDefinition, PublicSubmit, Representative

CONTACT_PREFILL = (
    "first_name",
    "last_name",
    "date_of_birth",
    "phone",
    "email",
    "address",
    "national_id",
    "national_id_type",
    "profession",
)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def signing_url(token: str) -> str:
    origins = settings.allowed_origins_list
    try:
        parsed = urlparse(origins[0]) if origins else None
    except ValueError:
        parsed = None
    if not parsed or parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(422, "Set ALLOWED_ORIGINS to an http(s) patient-facing origin")
    return f"{parsed.scheme}://{parsed.netloc}/p/intake#{token}"


def qr_data_url(url: str) -> str:
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    png = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(png, format="PNG")
    return "data:image/png;base64," + base64.b64encode(png.getvalue()).decode("ascii")


def valid_signature(value: str) -> str:
    prefix = "data:image/png;base64,"
    if not value.startswith(prefix):
        raise HTTPException(422, "A PNG signature is required")
    try:
        data = base64.b64decode(value[len(prefix) :], validate=True)
        if not data or len(data) > 1024 * 1024:
            raise ValueError("size")
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG" or img.width * img.height > 4_000_000:
                raise ValueError("dimensions")
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            image = img.convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            background.alpha_composite(image)
            if background.convert("L").getextrema()[0] >= 250:
                raise ValueError("blank")
    except (ValueError, OSError, UnidentifiedImageError):
        raise HTTPException(422, "Invalid PNG signature") from None
    return prefix + base64.b64encode(data).decode("ascii")


async def latest_form(db: AsyncSession, clinic_id: UUID, locale: str) -> FormVersion:
    form = await db.scalar(
        select(FormVersion)
        .where(FormVersion.clinic_id == clinic_id, FormVersion.locale == locale)
        .order_by(FormVersion.version.desc())
        .limit(1)
    )
    if form is None:
        raise HTTPException(409, "No form is published for this language")
    return form


async def request_link(
    db: AsyncSession,
    clinic: Clinic,
    patient_id: UUID,
    user_id: UUID,
    *,
    locale: str,
    mode: str,
    representative: Representative | None,
) -> dict:
    form = await latest_form(db, clinic.id, locale)
    token = secrets.token_urlsafe(32)
    intake = await service.issue(
        db,
        clinic,
        patient_id,
        form.id,
        user_id,
        representative,
        token_hash=token_hash(token),
        mode=mode,
    )
    url = signing_url(token)
    return {
        "id": intake.id,
        "url": url,
        "qr_data_url": qr_data_url(url),
        "expires_at": intake.expires_at,
        "mode": intake.mode,
    }


async def _open_intake(db: AsyncSession, token: str, *, lock: bool = False) -> Intake:
    if not token or len(token) > 128:
        raise HTTPException(404, "Link not found or expired")
    stmt = select(Intake).where(Intake.token_hash == token_hash(token))
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    intake = await db.scalar(stmt)
    if (
        intake is None
        or intake.signed_at
        or intake.discarded_at
        or intake.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(404, "Link not found or expired")
    return intake


def _logo(clinic: Clinic) -> str | None:
    """Inline letterhead logo (a data URL set in Settings), so no public image route is needed."""
    logo = letterhead_overrides(clinic).get("logo") or ""
    return logo if logo.startswith("data:image/") else None


async def public_view(db: AsyncSession, token: str) -> dict:
    intake = await _open_intake(db, token)
    patient = await db.get(Patient, intake.patient_id)
    clinic = await db.get(Clinic, intake.clinic_id)
    form = await db.get(FormVersion, intake.form_id)
    if patient is None or clinic is None or form is None:
        raise HTTPException(404, "Link not found or expired")
    # A first visit shows only the minimal record; an update shows what the clinic holds.
    prefill = {"first_name": patient.first_name, "last_name": patient.last_name}
    prefill["phone"] = patient.phone
    if intake.mode == "update":
        for field in CONTACT_PREFILL:
            value = getattr(patient, field, None)
            prefill[field] = value.isoformat() if hasattr(value, "isoformat") else value
    definition = FormDefinition.model_validate(form.definition)
    return {
        "data": {
            "clinic": clinic.name,
            "logo": _logo(clinic),
            "mode": intake.mode,
            "locale": definition.locale,
            "intro": definition.questionnaire_intro,
            "privacy_notice": definition.privacy_notice,
            "labels": definition.question_labels,
            "prefill": prefill,
            "representative": intake.representative,
            "expires_at": intake.expires_at.isoformat(),
        }
    }


async def public_submit(
    db: AsyncSession, token: str, data: PublicSubmit, client_ip: str | None, user_agent: str
) -> dict:
    signature = valid_signature(data.signature)
    intake = await _open_intake(db, token, lock=True)
    if (
        intake.representative
        and data.signer_name.strip().casefold()
        != str(intake.representative["name"]).strip().casefold()
    ):
        raise HTTPException(422, "The signer must be the verified representative")
    birthday = data.answers.contact.date_of_birth
    if birthday is None:
        patient = await db.get(Patient, intake.patient_id)
        birthday = patient.date_of_birth if patient else None
    if birthday and intake.representative is None:
        today = await clinic_today_for(db, intake.clinic_id)
        age = (
            today.year - birthday.year - ((today.month, today.day) < (birthday.month, birthday.day))
        )
        if age < 18:
            raise HTTPException(422, "Reception must verify a representative for a minor")
    now = datetime.now(UTC)
    await service.record_signed_submission(db, intake.clinic_id, intake.id, data.answers, now)
    intake.evidence = {
        "signer_name": data.signer_name.strip(),
        "relationship": intake.representative["relationship"]
        if intake.representative
        else "patient",
        "signature": signature,
        "ip": client_ip,
        "user_agent": user_agent[:300],
        "signed_at": now.isoformat(),
    }
    await db.flush()
    return {"data": {"ok": True}}
