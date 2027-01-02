"""Authenticated staff intake workflow. The signing surface is a separate change."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.router import limiter
from app.core.events import EventType, event_bus
from app.core.patient_access import RecordPatientAccess
from app.database import get_db
from app.modules.patients.models import Patient
from app.modules.patients_clinical.service import PatientsClinicalService as Clinical

from . import service, tablet
from .defaults import clinic_identity, default_form_definition
from .models import FormVersion, Intake
from .schemas import (
    AdministrativeReview,
    ClinicalReview,
    FormDefinition,
    PublicSubmit,
    Purpose,
    Representative,
    RetentionConfig,
)

router = APIRouter()
Ctx = Annotated[ClinicContext, Depends(get_clinic_context)]
Db = Annotated[AsyncSession, Depends(get_db)]
Configure = Annotated[None, Depends(require_permission("patient_intake.configure"))]
Issue = Annotated[None, Depends(require_permission("patient_intake.issue"))]
AdminReview = Annotated[None, Depends(require_permission("patient_intake.review_admin"))]
ClinicalReviewPermission = Annotated[
    None, Depends(require_permission("patient_intake.review_clinical"))
]
ReadHealth = Annotated[None, Depends(require_permission("patients_clinical.medical.read"))]
WriteHealth = Annotated[None, Depends(require_permission("patients_clinical.medical.write"))]
WritePatient = Annotated[None, Depends(require_permission("patients.write"))]
WriteConsent = Annotated[None, Depends(require_permission("gdpr.consents.write"))]
Withdraw = Annotated[None, Depends(require_permission("patient_intake.withdraw"))]


class IssueRequest(BaseModel):
    patient_id: UUID
    form_id: UUID
    verified_representative: Representative | None = None


class RequestLink(BaseModel):
    patient_id: UUID
    locale: str = Field(default="es", pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$")
    mode: Literal["full", "update"] = "full"
    verified_representative: Representative | None = None


class DefaultForm(BaseModel):
    locale: str = "es"
    # Left empty, the controller and contact come from the clinic profile and letterhead.
    controller: str | None = Field(default=None, max_length=500)
    contact: str | None = Field(default=None, max_length=500)
    dpo: str | None = Field(default=None, max_length=500)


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


def form_summary(form: FormVersion) -> dict:
    return {"id": form.id, **form.definition}


def intake_summary(intake: Intake) -> dict:
    return {
        "id": intake.id,
        "patient_id": intake.patient_id,
        "form_id": intake.form_id,
        "issued_by": intake.issued_by,
        "expires_at": intake.expires_at,
        "signed_at": intake.signed_at,
        "mode": intake.mode,
        "discarded_at": intake.discarded_at,
    }


@router.post("/forms", status_code=201)
async def publish_form(data: FormDefinition, ctx: Ctx, _: Configure, db: Db) -> dict:
    row = await service.publish_form(db, ctx.clinic_id, ctx.user_id, data)
    return {"data": form_summary(row)}


@router.get("/forms")
async def list_forms(ctx: Ctx, _: Issue, db: Db) -> dict:
    rows = await db.scalars(
        select(FormVersion)
        .where(FormVersion.clinic_id == ctx.clinic_id)
        .distinct(FormVersion.locale)
        .order_by(FormVersion.locale, FormVersion.version.desc())
    )
    return {"data": [form_summary(row) for row in rows]}


@router.get("/forms/default-suggestion")
async def default_form_suggestion(ctx: Ctx, _: Configure) -> dict:
    """Controller and contact lines suggested from the clinic profile and letterhead."""
    controller, contact = clinic_identity(ctx.clinic)
    return {"data": {"controller": controller, "contact": contact, "dpo": ""}}


@router.post("/forms/default", status_code=201)
async def publish_default_form(data: DefaultForm, ctx: Ctx, _: Configure, db: Db) -> dict:
    """Publish the bundled form once; a clinic with a form edits it through POST /forms."""
    exists = await db.scalar(
        select(FormVersion.id)
        .where(FormVersion.clinic_id == ctx.clinic_id, FormVersion.locale == data.locale)
        .limit(1)
    )
    if exists is not None:
        raise HTTPException(409, "A form already exists for this language")
    try:
        controller, contact = clinic_identity(ctx.clinic)
        definition = default_form_definition(
            data.locale,
            1,
            (data.controller or controller).strip(),
            (data.contact or contact).strip(),
            (data.dpo or "").strip(),
        )
    except ValueError:
        raise HTTPException(422, "No bundled form for this language") from None
    row = await service.publish_form(db, ctx.clinic_id, ctx.user_id, definition)
    return {"data": form_summary(row)}


@router.put("/retention")
async def set_retention(data: RetentionConfig, ctx: Ctx, _: Configure, db: Db) -> dict:
    ctx.clinic.settings = {
        **(ctx.clinic.settings or {}),
        "patient_intake_retention": data.model_dump(),
    }
    await db.flush()
    return {"data": data}


@router.post("/intakes", status_code=201)
async def issue(data: IssueRequest, ctx: Ctx, _: Issue, db: Db) -> dict:
    row = await service.issue(
        db, ctx.clinic, data.patient_id, data.form_id, ctx.user_id, data.verified_representative
    )
    return {"data": intake_summary(row)}


@router.post("/intakes/request", status_code=201)
async def request_link(data: RequestLink, ctx: Ctx, _: Issue, db: Db, response: Response) -> dict:
    """Issue a 30-minute tablet link (URL and QR) for a patient with a record."""
    _private(response)
    row = await tablet.request_link(
        db,
        ctx.clinic,
        data.patient_id,
        ctx.user_id,
        locale=data.locale,
        mode=data.mode,
        representative=data.verified_representative,
    )
    return {"data": row}


@router.get("/public/intakes/current")
@limiter.limit("30/minute")
async def public_intake(request: Request, response: Response, db: Db, token: Token) -> dict:
    _private(response)
    return await tablet.public_view(db, token)


@router.post("/public/intakes/current/submit")
@limiter.limit("10/minute")
async def public_submit(
    data: PublicSubmit, request: Request, response: Response, db: Db, token: Token
) -> dict:
    _private(response)
    return await tablet.public_submit(
        db,
        token,
        data,
        request.client.host if request.client else None,
        request.headers.get("user-agent", ""),
    )


async def _list_pending(
    db: Db, clinic_id: UUID, patient_id: UUID, scope: str, limit: int, offset: int
) -> list[dict]:
    column = Intake.administrative_review if scope == "administrative" else Intake.clinical_review
    rows = await db.scalars(
        select(Intake)
        .where(
            Intake.clinic_id == clinic_id,
            Intake.patient_id == patient_id,
            Intake.signed_at.is_not(None),
            Intake.discarded_at.is_(None),
            column.is_(None),
        )
        .order_by(Intake.signed_at.desc(), Intake.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return [intake_summary(row) for row in rows]


async def _clinic_pending(db: Db, clinic_id: UUID, scope: str, limit: int, offset: int) -> list:
    column = Intake.administrative_review if scope == "administrative" else Intake.clinical_review
    rows = await db.execute(
        select(Intake, Patient.first_name, Patient.last_name)
        .join(Patient, Patient.id == Intake.patient_id)
        .where(
            Intake.clinic_id == clinic_id,
            Intake.signed_at.is_not(None),
            Intake.discarded_at.is_(None),
            column.is_(None),
        )
        .order_by(Intake.signed_at.asc(), Intake.id.asc())
        .offset(offset)
        .limit(limit)
    )
    return [
        {**intake_summary(row), "mode": row.mode, "patient_name": f"{first} {last}"}
        for row, first, last in rows
    ]


@router.get("/pending/admin")
async def clinic_pending_admin(
    ctx: Ctx,
    _: AdminReview,
    db: Db,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    return {"data": await _clinic_pending(db, ctx.clinic_id, "administrative", limit, offset)}


@router.get("/pending/clinical")
async def clinic_pending_clinical(
    ctx: Ctx,
    _: ClinicalReviewPermission,
    _read: ReadHealth,
    db: Db,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    return {"data": await _clinic_pending(db, ctx.clinic_id, "clinical", limit, offset)}


@router.get("/patients/{patient_id}/pending/admin")
async def pending_admin(
    patient_id: UUID,
    ctx: Ctx,
    _: AdminReview,
    db: Db,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    return {
        "data": await _list_pending(db, ctx.clinic_id, patient_id, "administrative", limit, offset)
    }


@router.get("/patients/{patient_id}/pending/clinical")
async def pending_clinical(
    patient_id: UUID,
    ctx: Ctx,
    _: ClinicalReviewPermission,
    _read: ReadHealth,
    db: Db,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict:
    return {"data": await _list_pending(db, ctx.clinic_id, patient_id, "clinical", limit, offset)}


@router.get("/intakes/{intake_id}/admin")
async def get_admin(
    intake_id: UUID,
    ctx: Ctx,
    _: AdminReview,
    db: Db,
    record_access: RecordPatientAccess,
    response: Response,
) -> dict:
    row = await service.get_intake(db, ctx.clinic_id, intake_id)
    form = await service.get_form(db, ctx.clinic_id, row.form_id)
    await record_access(row.patient_id, "patient_intake_admin")
    response.headers["Cache-Control"] = "no-store"
    answers = row.answers or {}
    patient = await db.get(Patient, row.patient_id)
    current = {
        key: getattr(patient, key, None)
        for key in (
            "first_name",
            "last_name",
            "date_of_birth",
            "phone",
            "email",
            "address",
            "national_id",
            "national_id_type",
            "preferred_language",
            "profession",
        )
    }
    return {
        "data": {
            **intake_summary(row),
            "mode": row.mode,
            "patient_name": f"{patient.first_name} {patient.last_name}" if patient else None,
            "current": current,
            "evidence": {
                key: (row.evidence or {}).get(key)
                for key in ("signer_name", "relationship", "signed_at")
            },
            "representative": row.representative,
            "contact": service.tidied_contact(answers.get("contact")),
            "choices": answers.get("choices"),
            "acknowledged_notice": answers.get("acknowledged_notice"),
            "form": {
                key: form.definition[key]
                for key in (
                    "version",
                    "locale",
                    "privacy_notice",
                    "consent_texts",
                    "enabled_channels",
                )
            },
            "review": row.administrative_review,
        }
    }


@router.get("/intakes/{intake_id}/clinical")
async def get_clinical(
    intake_id: UUID,
    ctx: Ctx,
    _: ClinicalReviewPermission,
    _read: ReadHealth,
    db: Db,
    record_access: RecordPatientAccess,
    response: Response,
) -> dict:
    row = await service.get_intake(db, ctx.clinic_id, intake_id)
    await record_access(row.patient_id, "patient_intake_clinical")
    response.headers["Cache-Control"] = "no-store"
    patient = await db.get(Patient, row.patient_id)
    current = {
        "allergies": [
            a.name for a in await Clinical.list_allergies(db, ctx.clinic_id, row.patient_id)
        ],
        "medications": [
            m.name for m in await Clinical.list_medications(db, ctx.clinic_id, row.patient_id)
        ],
        "diseases": [
            d.name for d in await Clinical.list_systemic_diseases(db, ctx.clinic_id, row.patient_id)
        ],
        "surgeries": [
            x.procedure
            for x in await Clinical.list_surgical_history(db, ctx.clinic_id, row.patient_id)
        ],
    }
    return {
        "data": {
            **intake_summary(row),
            "patient_name": f"{patient.first_name} {patient.last_name}" if patient else None,
            "current": current,
            "health": (row.answers or {}).get("health"),
            "review": row.clinical_review,
        }
    }


@router.post("/intakes/{intake_id}/admin", status_code=204)
async def review_admin(
    intake_id: UUID,
    data: AdministrativeReview,
    ctx: Ctx,
    _: AdminReview,
    _patient: WritePatient,
    _consent: WriteConsent,
    db: Db,
) -> None:
    await service.review_admin(db, ctx.clinic_id, intake_id, ctx.user_id, data)


@router.post("/intakes/{intake_id}/clinical", status_code=204)
async def review_clinical(
    intake_id: UUID,
    data: ClinicalReview,
    ctx: Ctx,
    _: ClinicalReviewPermission,
    _write: WriteHealth,
    db: Db,
) -> None:
    patient_id = await service.review_clinical(db, ctx.clinic_id, intake_id, ctx.user_id, data)
    if patient_id is not None:
        # The existing medical timeline subscriber opens its own session.
        await db.commit()
        await event_bus.publish(
            EventType.PATIENT_MEDICAL_UPDATED,
            {
                "patient_id": str(patient_id),
                "clinic_id": str(ctx.clinic_id),
                "user_id": str(ctx.user_id),
                "section": "history",
                "summary": "First-visit history reviewed",
            },
        )


@router.post("/intakes/{intake_id}/discard", status_code=204)
async def discard(intake_id: UUID, ctx: Ctx, _: AdminReview, db: Db) -> None:
    await service.discard(db, ctx.clinic_id, intake_id, ctx.user_id, "administrative")


@router.post("/intakes/{intake_id}/discard-clinical", status_code=204)
async def discard_clinical(intake_id: UUID, ctx: Ctx, _: ClinicalReviewPermission, db: Db) -> None:
    await service.discard(db, ctx.clinic_id, intake_id, ctx.user_id, "clinical")


@router.post("/patients/{patient_id}/consents/{purpose}/withdraw", status_code=204)
async def withdraw(
    patient_id: UUID, purpose: Purpose, ctx: Ctx, _: Withdraw, _consent: WriteConsent, db: Db
) -> None:
    await service.withdraw(db, ctx.clinic_id, patient_id, ctx.user_id, purpose)
