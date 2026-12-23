"""HTTP routes for consent templates, links and signing."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.router import limiter
from app.core.patient_access import RecordPatientAccess
from app.core.pdf_locales import PDF_LOCALE_PATTERN
from app.database import get_db

from .consent_service import ConsentService
from .exceptions import ConsentRoute

router = APIRouter(route_class=ConsentRoute)
Db = Annotated[AsyncSession, Depends(get_db)]
Ctx = Annotated[ClinicContext, Depends(get_clinic_context)]
Read = Annotated[None, Depends(require_permission("documents.read"))]
Write = Annotated[None, Depends(require_permission("documents.write"))]
Purpose = Literal["sign", "revoke"]


class TemplateBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=30000)
    # What the template is for; omitted keeps the current value (``treatment`` on create).
    purpose: (
        Literal["treatment", "data_protection", "whatsapp", "commercial", "review_reminders"] | None
    ) = None


class TemplateTreatments(BaseModel):
    """Whole list of catalog treatments linked to a template (replaces the old one)."""

    model_config = ConfigDict(extra="forbid")

    catalog_item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)


class TemplateOrder(BaseModel):
    """Template ids in the order they should be listed."""

    model_config = ConfigDict(extra="forbid")

    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class ConsentOverrides(BaseModel):
    """Optional values supplied by staff to fill missing consent variables."""

    model_config = ConfigDict(extra="forbid")

    patient_id_document: str | None = Field(default=None, max_length=50)
    patient_birth_date: date | None = None
    patient_phone: str | None = Field(default=None, max_length=20)
    professional_license: str | None = Field(default=None, max_length=50)
    treatment_teeth: str | None = Field(default=None, max_length=100)

    @field_validator(
        "patient_id_document",
        "patient_phone",
        "professional_license",
        "treatment_teeth",
        mode="before",
    )
    @classmethod
    def _clean_text(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = " ".join(value.split())
            return cleaned or None
        return value

    @field_validator("patient_birth_date", mode="before")
    @classmethod
    def _empty_date_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class CreateConsent(BaseModel):
    patient_id: uuid.UUID
    template_id: uuid.UUID
    # Required for treatment consents; communications/data-protection ones have none.
    professional_id: uuid.UUID | None = None
    overrides: ConsentOverrides | None = None
    save_to_patient: bool = False


class CompleteConsentDraft(BaseModel):
    overrides: ConsentOverrides = Field(default_factory=ConsentOverrides)
    save_to_patient: bool = False


class SignConsent(BaseModel):
    signer_name: str = Field(min_length=1, max_length=200)
    relationship_to_patient: Literal["patient", "guardian", "representative"]
    # Normalised and enforced by ConsentService (required unless the signer is the patient).
    signer_id_document: str | None = Field(default=None, max_length=64)
    signature: str = Field(min_length=1, max_length=1500000)


def _bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(404, "Link not found or expired")
    token = authorization.removeprefix("Bearer ")
    if not token or len(token) > 128:
        raise HTTPException(404, "Link not found or expired")
    return token


Token = Annotated[str, Depends(_bearer_token)]


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


@router.get("/consent-templates")
async def list_templates(
    ctx: Ctx, _: Read, db: Db, include_archived: bool = Query(default=False)
) -> dict:
    return await ConsentService.list_templates(ctx, db, include_archived)


@router.post("/consent-templates", status_code=201)
async def create_template(data: TemplateBody, ctx: Ctx, _: Write, db: Db) -> dict:
    return await ConsentService.create_template(data, ctx, db)


@router.put("/consent-templates/order")
async def set_template_order(data: TemplateOrder, ctx: Ctx, _: Write, db: Db) -> dict:
    return await ConsentService.set_template_order(data.ids, ctx, db)


@router.put("/consent-templates/{template_id}")
async def update_template(
    template_id: uuid.UUID, data: TemplateBody, ctx: Ctx, _: Write, db: Db
) -> dict:
    return await ConsentService.update_template(template_id, data, ctx, db)


@router.get("/consent-templates/{template_id}/treatments")
async def get_template_treatments(template_id: uuid.UUID, ctx: Ctx, _: Read, db: Db) -> dict:
    return await ConsentService.get_template_treatments(template_id, ctx, db)


@router.put("/consent-templates/{template_id}/treatments")
async def set_template_treatments(
    template_id: uuid.UUID, data: TemplateTreatments, ctx: Ctx, _: Write, db: Db
) -> dict:
    return await ConsentService.set_template_treatments(template_id, data.catalog_item_ids, ctx, db)


@router.post("/consent-templates/{template_id}/archive")
async def archive_template(template_id: uuid.UUID, ctx: Ctx, _: Write, db: Db) -> dict:
    return await ConsentService.set_template_active(template_id, False, ctx, db)


@router.post("/consent-templates/{template_id}/unarchive")
async def unarchive_template(template_id: uuid.UUID, ctx: Ctx, _: Write, db: Db) -> dict:
    return await ConsentService.set_template_active(template_id, True, ctx, db)


@router.get("/consents/signature-status")
async def consent_signature_status(
    patient_id: uuid.UUID, ctx: Ctx, _: Read, db: Db, record_access: RecordPatientAccess
) -> dict:
    return await ConsentService.consent_signature_status(patient_id, ctx, db, record_access)


@router.post("/consents", status_code=201)
async def create_consent(data: CreateConsent, ctx: Ctx, _: Write, db: Db) -> dict:
    return await ConsentService.create_consent(data, ctx, db)


@router.post("/consents/{document_id}/complete")
async def complete_consent(
    document_id: uuid.UUID, data: CompleteConsentDraft, ctx: Ctx, _: Write, db: Db
) -> dict:
    return await ConsentService.complete_consent(document_id, data, ctx, db)


@router.delete("/consents/{document_id}", status_code=204)
async def delete_consent(document_id: uuid.UUID, ctx: Ctx, _: Write, db: Db) -> None:
    await ConsentService.delete_consent(document_id, ctx, db)


@router.post("/consents/{document_id}/links", status_code=201)
async def create_link(
    document_id: uuid.UUID,
    purpose: Purpose,
    ctx: Ctx,
    _: Write,
    db: Db,
    response: Response,
    locale: str | None = Query(default=None, pattern=PDF_LOCALE_PATTERN),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return await ConsentService.create_link(document_id, purpose, ctx, db, locale)


@router.get("/public/consents/current")
@limiter.limit("30/minute")
async def public_consent(request: Request, response: Response, db: Db, token: Token) -> dict:
    _private(response)
    return await ConsentService.public_consent(db, token)


@router.post("/public/consents/current/sign")
@limiter.limit("10/minute")
async def sign_consent(
    data: SignConsent, request: Request, response: Response, db: Db, token: Token
) -> dict:
    _private(response)
    return await ConsentService.sign_consent(
        data,
        db,
        token,
        request.client.host if request.client else None,
        request.headers.get("user-agent", ""),
    )


@router.get("/consents/{document_id}/evidence")
async def list_evidence(
    document_id: uuid.UUID, ctx: Ctx, _: Read, db: Db, record_access: RecordPatientAccess
) -> dict:
    return await ConsentService.list_evidence(document_id, ctx, db, record_access)


@router.get("/consents/{document_id}/evidence/{purpose}/download")
async def download_evidence(
    document_id: uuid.UUID,
    purpose: Purpose,
    ctx: Ctx,
    _: Read,
    db: Db,
    record_access: RecordPatientAccess,
) -> Response:
    data = await ConsentService.download_evidence(document_id, purpose, ctx, db, record_access)
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="consent-{purpose}.pdf"',
        },
    )
