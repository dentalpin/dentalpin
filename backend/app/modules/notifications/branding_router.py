"""Clinic email design. Draft previews never save or enqueue a message."""

import base64
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context, require_permission
from app.core.auth.models import ClinicBranding
from app.core.auth.rbac import has_permission_for
from app.core.email import email_service
from app.core.email.branding import HEX_COLOR, apply_branding, compact_logo
from app.core.plugins import module_registry
from app.core.schemas import ApiResponse
from app.core.utils.logo import MAX_LOGO_BASE64, sanitize_logo
from app.database import get_db

from .template_variables import example_context

router = APIRouter(
    prefix="/email-branding",
    dependencies=[Depends(require_permission("notifications.settings.write"))],
)
DB = Annotated[AsyncSession, Depends(get_db)]
Context = Annotated[ClinicContext, Depends(get_clinic_context)]


class Logo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(pattern=r"(?i)\.(png|jpe?g)$", max_length=255)
    data: str = Field(min_length=1, max_length=MAX_LOGO_BASE64)


class Design(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accent_color: str | None = Field(default=None, pattern=HEX_COLOR)
    logo: Logo | None = None

    def to_brand(self, ctx: ClinicContext) -> ClinicBranding:
        try:
            png = (
                compact_logo(sanitize_logo(self.logo.data, self.logo.filename))
                if self.logo
                else None
            )
        except ValueError as exc:
            raise HTTPException(422, "invalid_logo") from exc
        return ClinicBranding(
            clinic_id=ctx.clinic_id, accent_color=self.accent_color, logo_data=png
        )


def _design(color: str | None, png: bytes | None) -> Design:
    return Design(
        accent_color=color,
        logo=Logo(filename="logo.png", data=base64.b64encode(png).decode("ascii")) if png else None,
    )


class Options(BaseModel):
    current: Design
    booking: Design | None = None


@router.get("")
async def get_design(db: DB, ctx: Context) -> ApiResponse[Options]:
    brand = await db.get(ClinicBranding, ctx.clinic_id)
    current = _design(brand.accent_color, brand.logo_data) if brand else Design()
    options = Options(current=current)
    if module_registry.is_active("online_booking") and await has_permission_for(
        db, ctx.clinic_id, ctx.role, "online_booking.settings"
    ):
        provider = getattr(module_registry.get("online_booking"), "get_booking_branding", None)
        if provider:
            color, png = await provider(db, ctx.clinic_id)
            if color or png:
                options.booking = _design(color, compact_logo(png) if png else None)
    return ApiResponse(data=options)


@router.post("/preview")
async def preview_design(
    data: Design, ctx: Context, locale: Annotated[str, Query(pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$")]
) -> ApiResponse[str]:
    brand = data.to_brand(ctx)
    key = "appointment_reminder"
    context = example_context(key, locale, ctx.clinic, minimal=True)
    context["checkin_url"] = "https://example.invalid/check-in"
    template, _ = email_service.bundled_template(key, locale, "html")
    body = template.render(context)
    return ApiResponse(data=apply_branding(body, brand, preview=True).html)


@router.put("")
async def save_design(data: Design, db: DB, ctx: Context) -> ApiResponse[Design]:
    brand = data.to_brand(ctx)
    if brand.accent_color or brand.logo_data:
        values = {"accent_color": brand.accent_color, "logo_data": brand.logo_data}
        await db.execute(
            insert(ClinicBranding)
            .values(clinic_id=ctx.clinic_id, **values)
            .on_conflict_do_update(index_elements=["clinic_id"], set_=values)
        )
    else:
        await db.execute(delete(ClinicBranding).where(ClinicBranding.clinic_id == ctx.clinic_id))
    await db.commit()
    return ApiResponse(data=_design(brand.accent_color, brand.logo_data))
