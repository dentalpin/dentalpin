"""In-clinic tablet signing links for budgets.

Follows the same single-use, hashed-token bearer pattern as
``documents/consent_service.py`` (CR3):
- Staff issues a 30-minute link bound to one budget, clinic, and signer.
- Prior unused links for that budget are invalidated atomically.
- The raw token is returned once and travels in the URL fragment
  (``/p/budget-sign#<token>``); only its SHA-256 hash is stored.
- Public endpoints authenticate via ``Authorization: Bearer <token>``
  without a staff session and expose only a closed allowlist of fields.
- Signing locks the budget and link rows so concurrent submissions are
  serialized and only the first can succeed.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re
import secrets
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import UUID

import qrcode
from PIL import Image, UnidentifiedImageError
from qrcode.constants import ERROR_CORRECT_M
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic
from app.core.i18n_names import catalog_name
from app.core.pdf_letterhead import letterhead_overrides
from app.core.pdf_locales import PDF_LOCALES
from app.core.utils.dates import clinic_today_for

from .models import Budget, BudgetTabletSignLink
from .pricing import allocate_global_discount, net_line_total
from .schemas import (
    PublicTabletSignBudget,
    PublicTabletSignItem,
    PublicTabletSignResult,
    TabletSignLinkCreate,
    TabletSignLinkResponse,
)
from .service import BudgetService
from .workflow import BudgetWorkflowError, BudgetWorkflowService

TABLET_SIGN_LINK_TTL = timedelta(minutes=30)
ID_DOCUMENT_MAX_LENGTH = 32
_ID_DOCUMENT_RE = re.compile(r"[A-Za-z0-9./-]+")
_SIGNATURE_PREFIX = "data:image/png;base64,"
_MAX_SIGNATURE_BYTES = 1024 * 1024
_MAX_SIGNATURE_PIXELS = 4_000_000


class TabletSignError(Exception):
    """Base error for budget tablet-signing operations."""


class TabletSignNotFoundError(TabletSignError):
    """Budget or link not found (or link already spent/expired on lookup)."""


class TabletSignConflictError(TabletSignError):
    """Budget or link is not in a signable state."""


class TabletSignValidationError(TabletSignError):
    """Invalid signer payload or signature image."""


def _fold_id_char(ch: str) -> str:
    if ch.isspace() or unicodedata.category(ch) == "Cf":
        return ""
    if unicodedata.category(ch) == "Pd":
        return "-"
    if ch.isdecimal():
        return str(unicodedata.decimal(ch))
    return ch


def normalize_id_document(value: str | None, relationship: str) -> str | None:
    """Fold, compact, and uppercase the signer's ID document.

    Mirrors ``documents.consent_service._normalize_id_document``: required for
    ``guardian`` and ``representative``, optional for ``patient``.
    """
    compact = "".join(_fold_id_char(ch) for ch in unicodedata.normalize("NFKC", value or ""))
    if not compact:
        if relationship != "patient":
            raise TabletSignValidationError(
                "Signer ID document required for guardian or representative"
            )
        return None
    if len(compact) > ID_DOCUMENT_MAX_LENGTH or not _ID_DOCUMENT_RE.fullmatch(compact):
        raise TabletSignValidationError("Signer ID document is invalid")
    return compact.upper()


def validate_signature_png(value: str) -> str:
    """Validate a base64-encoded PNG signature data URL.

    Enforces PNG format, <= 1 MiB decoded size, <= 4M pixels, and at least one
    non-blank ink pixel (matching ``documents.consent_service._signature_data``).
    """
    if not value.startswith(_SIGNATURE_PREFIX):
        raise TabletSignValidationError("A PNG signature is required")
    try:
        data = base64.b64decode(value[len(_SIGNATURE_PREFIX) :], validate=True)
        if not data or len(data) > _MAX_SIGNATURE_BYTES:
            raise ValueError("invalid size")
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG" or img.width * img.height > _MAX_SIGNATURE_PIXELS:
                raise ValueError("invalid dimensions")
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            image = img.convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            background.alpha_composite(image)
            if background.convert("L").getextrema()[0] >= 250:
                raise ValueError("blank signature")
    except (ValueError, OSError, UnidentifiedImageError):
        raise TabletSignValidationError("Invalid PNG signature") from None
    return _SIGNATURE_PREFIX + base64.b64encode(data).decode("ascii")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def signing_url(token: str) -> str:
    """Build the tablet signing URL using the first configured origin."""
    origins = settings.allowed_origins_list
    try:
        parsed = urlparse(origins[0]) if origins else None
    except ValueError:
        parsed = None
    if not parsed or parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise TabletSignValidationError("Set ALLOWED_ORIGINS to an http(s) patient-facing origin")
    return f"{parsed.scheme}://{parsed.netloc}/p/budget-sign#{token}"


def signing_qr(url: str) -> str:
    """Generate an inline PNG QR code data URL locally."""
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    png = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(png, format="PNG")
    return "data:image/png;base64," + base64.b64encode(png.getvalue()).decode("ascii")


def _clinic_logo(clinic: Clinic) -> str | None:
    logo = letterhead_overrides(clinic).get("logo") or ""
    return logo if logo.startswith("data:image/") else None


def _clinic_language(clinic: Clinic | None) -> str:
    if clinic and isinstance(clinic.settings, dict):
        lang = clinic.settings.get("communication_language")
        if isinstance(lang, str) and lang in PDF_LOCALES:
            return lang
    return "es"


async def _find_link(db: AsyncSession, token: str) -> BudgetTabletSignLink:
    if not token or len(token) > 128:
        raise TabletSignNotFoundError("Link not found or expired")
    expected_hash = token_hash(token)
    link = (
        await db.execute(
            select(BudgetTabletSignLink).where(BudgetTabletSignLink.token_hash == expected_hash)
        )
    ).scalar_one_or_none()
    if (
        link is None
        or not secrets.compare_digest(link.token_hash, expected_hash)
        or link.used_at is not None
        or link.expires_at <= datetime.now(UTC)
    ):
        raise TabletSignNotFoundError("Link not found or expired")
    return link


async def _lock_budget(db: AsyncSession, clinic_id: UUID, budget_id: UUID) -> Budget:
    budget = (
        await db.execute(
            select(Budget)
            .where(
                Budget.id == budget_id,
                Budget.clinic_id == clinic_id,
                Budget.deleted_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if budget is None:
        raise TabletSignNotFoundError("Budget not found")
    return budget


class BudgetTabletSignService:
    """Clinic-scoped tablet signing link lifecycle for budgets."""

    @staticmethod
    async def create_link(
        db: AsyncSession,
        *,
        clinic_id: UUID,
        budget_id: UUID,
        created_by: UUID,
        data: TabletSignLinkCreate,
    ) -> TabletSignLinkResponse:
        """Issue a single-use 30-minute tablet link and invalidate prior unused ones."""
        await _lock_budget(db, clinic_id, budget_id)
        budget = await BudgetService.get_budget(db, clinic_id, budget_id, include_items=True)
        if budget is None:
            raise TabletSignNotFoundError("Budget not found")

        if budget.status not in ("draft", "sent"):
            raise TabletSignConflictError(
                f"Cannot create tablet signing link for budget in status '{budget.status}'"
            )
        if not budget.items:
            raise TabletSignConflictError("Cannot sign empty budget")

        today = await clinic_today_for(db, clinic_id)
        if budget.valid_until is not None and budget.valid_until < today:
            raise TabletSignConflictError("Budget has expired")

        relationship = data.relationship_to_patient
        signer_name = (data.signer_name or "").strip()
        if relationship == "patient":
            if not signer_name and budget.patient is not None:
                signer_name = f"{budget.patient.first_name} {budget.patient.last_name}".strip()
            if not signer_name:
                raise TabletSignValidationError("Signer name is required")
        elif not signer_name:
            raise TabletSignValidationError(
                "Signer name is required for guardian or representative"
            )

        signer_id_document = normalize_id_document(data.signer_id_document, relationship)

        clinic = await db.get(Clinic, clinic_id)
        selected_locale = data.locale or _clinic_language(clinic)

        now = datetime.now(UTC)
        await db.execute(
            update(BudgetTabletSignLink)
            .where(
                BudgetTabletSignLink.clinic_id == clinic_id,
                BudgetTabletSignLink.budget_id == budget.id,
                BudgetTabletSignLink.used_at.is_(None),
            )
            .values(used_at=now)
        )

        raw_token = secrets.token_urlsafe(32)
        url = signing_url(raw_token)
        qr_data_url = await asyncio.to_thread(signing_qr, url)
        expires_at = now + TABLET_SIGN_LINK_TTL

        db.add(
            BudgetTabletSignLink(
                id=uuid.uuid4(),
                clinic_id=clinic_id,
                budget_id=budget.id,
                token_hash=token_hash(raw_token),
                signer_name=signer_name,
                relationship_to_patient=relationship,
                signer_id_document=signer_id_document,
                locale=selected_locale,
                created_by=created_by,
                expires_at=expires_at,
            )
        )
        await db.flush()

        return TabletSignLinkResponse(
            token=raw_token,
            url=url,
            qr_data_url=qr_data_url,
            expires_at=expires_at,
            signer_name=signer_name,
            relationship_to_patient=relationship,
            signer_id_document=signer_id_document,
        )

    @staticmethod
    async def get_public_budget(db: AsyncSession, token: str) -> PublicTabletSignBudget:
        """Return the closed allowlist of budget data for the tablet page."""
        link = await _find_link(db, token)
        budget = await BudgetService.get_budget(
            db, link.clinic_id, link.budget_id, include_items=True
        )
        if budget is None or budget.status not in ("draft", "sent") or not budget.items:
            raise TabletSignConflictError("Budget is no longer available for signing")

        today = await clinic_today_for(db, link.clinic_id)
        if budget.valid_until is not None and budget.valid_until < today:
            raise TabletSignConflictError("Budget has expired")

        clinic = await db.get(Clinic, link.clinic_id)
        if clinic is None or budget.patient is None:
            raise TabletSignNotFoundError("Link not found or expired")

        shares = allocate_global_discount(
            budget.global_discount_type, budget.global_discount_value, budget.items
        )
        items: list[PublicTabletSignItem] = []
        has_installments = False
        for item, share in zip(budget.items, shares, strict=True):
            is_recurring = bool(item.catalog_item.is_recurring) if item.catalog_item else False
            if is_recurring:
                has_installments = True
            treatment_name = (
                catalog_name(item.catalog_item.names, locale=link.locale)
                if item.catalog_item
                else None
            ) or (item.catalog_item.internal_code if item.catalog_item else "—")
            items.append(
                PublicTabletSignItem(
                    treatment_name=treatment_name,
                    tooth_number=item.tooth_number,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    line_total=item.line_total,
                    net_line_total=net_line_total(item, share),
                    is_recurring=is_recurring,
                )
            )

        patient_name = f"{budget.patient.first_name} {budget.patient.last_name}".strip()
        return PublicTabletSignBudget(
            clinic_name=clinic.name,
            clinic_logo=_clinic_logo(clinic),
            clinic_currency=clinic.currency or "EUR",
            patient_name=patient_name,
            budget_number=budget.budget_number,
            version=budget.version,
            valid_until=budget.valid_until,
            items=items,
            subtotal=budget.subtotal,
            total_discount=budget.total_discount,
            total_tax=budget.total_tax,
            total=budget.total,
            has_installments=has_installments,
            signer_name=link.signer_name,
            relationship_to_patient=link.relationship_to_patient,
            locale=link.locale,
        )

    @staticmethod
    async def sign_public_budget(
        db: AsyncSession,
        *,
        token: str,
        signature_png: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> PublicTabletSignResult:
        """Consume the single-use link and accept the budget with the drawn PNG."""
        validated_png = validate_signature_png(signature_png)
        initial = await _find_link(db, token)

        # Lock budget first, then link, so concurrent submissions serialize cleanly.
        locked_budget = await _lock_budget(db, initial.clinic_id, initial.budget_id)
        link = (
            await db.execute(
                select(BudgetTabletSignLink)
                .where(
                    BudgetTabletSignLink.id == initial.id,
                    BudgetTabletSignLink.clinic_id == initial.clinic_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

        now = datetime.now(UTC)
        if link is None or link.used_at is not None or link.expires_at <= now:
            raise TabletSignConflictError("Link is no longer valid")

        if locked_budget.status not in ("draft", "sent"):
            raise TabletSignConflictError("Budget is no longer available for signing")

        today = await clinic_today_for(db, link.clinic_id)
        if locked_budget.valid_until is not None and locked_budget.valid_until < today:
            raise TabletSignConflictError("Budget has expired")

        full_budget = await BudgetService.get_budget(
            db, link.clinic_id, link.budget_id, include_items=True
        )
        if full_budget is None or not full_budget.items:
            raise TabletSignConflictError("Budget is no longer available for signing")

        sig_data: dict[str, str] = {"png": validated_png}
        if link.signer_id_document:
            sig_data["signer_id_document"] = link.signer_id_document

        sig_payload = {
            "signed_by_name": link.signer_name,
            "relationship_to_patient": link.relationship_to_patient,
            "signature_method": "drawn",
            "signature_data": sig_data,
        }

        try:
            await BudgetWorkflowService.accept_budget(
                db,
                full_budget,
                signature_data=sig_payload,
                accepted_by=link.created_by,
                ip_address=ip_address[:45] if ip_address else None,
                user_agent=user_agent[:1000] if user_agent else None,
                accepted_via="in_clinic",
            )
        except BudgetWorkflowError as exc:
            raise TabletSignConflictError(str(exc)) from exc

        link.used_at = now
        await db.execute(
            update(BudgetTabletSignLink)
            .where(
                BudgetTabletSignLink.clinic_id == link.clinic_id,
                BudgetTabletSignLink.budget_id == link.budget_id,
                BudgetTabletSignLink.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await db.flush()

        return PublicTabletSignResult(
            signed=True,
            budget_number=full_budget.budget_number,
        )
