"""HTTP routes of the consents inbox (``consent_inbox.py``)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.patient_access import RecordPatientAccess
from app.database import get_db

from . import consent_inbox
from .consent_inbox import InboxStatus
from .consent_service import ConsentService
from .exceptions import ConsentRoute

router = APIRouter(route_class=ConsentRoute)
Db = Annotated[AsyncSession, Depends(get_db)]
Ctx = Annotated[ClinicContext, Depends(get_clinic_context)]
Read = Annotated[None, Depends(require_permission("documents.read"))]


@router.get("/consents/inbox")
async def consents_inbox(
    ctx: Ctx,
    _: Read,
    db: Db,
    status: InboxStatus = Query(default="missing"),
    q: str | None = Query(default=None, max_length=100),
    professional_id: uuid.UUID | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict:
    return await consent_inbox.inbox(
        db,
        ctx.clinic,
        status,
        q=q,
        professional_id=professional_id,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.get("/consents/inbox/summary")
async def consents_inbox_summary(
    ctx: Ctx,
    _: Read,
    db: Db,
    q: str | None = Query(default=None, max_length=100),
    professional_id: uuid.UUID | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
) -> dict:
    counts = await consent_inbox.summary(
        db,
        ctx.clinic,
        q=q,
        professional_id=professional_id,
        date_from=date_from,
        date_to=date_to,
    )
    return {"data": counts}


@router.get("/consents/{document_id}/preview")
async def consent_preview(
    document_id: uuid.UUID,
    ctx: Ctx,
    _: Read,
    db: Db,
    record_access: RecordPatientAccess,
) -> dict:
    return await ConsentService.preview_consent(document_id, ctx, db, record_access)
