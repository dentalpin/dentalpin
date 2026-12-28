"""Optional online booking module; public surface is disabled by default."""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor
from app.core.plugins import BaseModule
from app.core.scheduling import ScheduledJob
from app.core.settings.spec import SettingSpec

from .models import BookingRateLimit, BookingRequest, BookingSettings


class OnlineBookingModule(BaseModule):
    manifest = {
        "name": "online_booking",
        "version": "0.1.0",
        "summary": "Online booking requests",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "official",
        "depends": ["agenda", "schedules", "patients", "notifications"],
        "installable": True,
        "auto_install": False,
        "removable": True,
        "role_permissions": {"admin": ["*"], "receptionist": ["read", "write"]},
        "frontend": {
            "layer_path": "frontend",
            "navigation": [
                {
                    "label": "onlineBooking.title",
                    "icon": "i-lucide-calendar-check",
                    "to": "/online-booking",
                    "permission": "online_booking.read",
                    "order": 26,
                }
            ],
        },
    }

    def get_models(self) -> list:
        return [BookingSettings, BookingRequest, BookingRateLimit]

    def get_router(self) -> APIRouter:
        from .router import router

        return router

    async def get_booking_branding(
        self, db: AsyncSession, clinic_id: UUID
    ) -> tuple[str | None, bytes | None]:
        """Read-only snapshot for an authorised import. Never enable public booking."""
        settings = await db.get(BookingSettings, clinic_id)
        return (settings.accent_color, settings.logo_data) if settings else (None, None)

    async def get_appointment_links(self, db: AsyncSession, appointment) -> dict[str, str]:
        """Signed cancel / change URLs for a patient email (#1727); ``{}`` when off."""
        from .service import BookingService

        return await BookingService.appointment_links(db, appointment)

    def get_permissions(self) -> list[str]:
        return ["read", "write", "settings"]

    def get_settings(self) -> list[SettingSpec]:
        return [
            SettingSpec(
                key="logo_includes_name",
                type="boolean",
                default=False,
                permission="online_booking.settings",
                label_key="onlineBooking.logoIncludesName",
                description_key="onlineBooking.logoIncludesNameHelp",
            ),
            *(
                SettingSpec(
                    key=f"latest_start_{day}_minutes",
                    type="integer",
                    default=None,
                    nullable=True,
                    min_value=0,
                    max_value=1439,
                    permission="online_booking.settings",
                    label_key=f"onlineBooking.latestStart.days.{day}",
                    description_key="onlineBooking.latestStart.description",
                )
                for day in (
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                )
            ),
        ]

    def get_erasure_contributors(self) -> list[ErasureContributor]:
        from .erasure import OnlineBookingErasureContributor

        return [OnlineBookingErasureContributor()]

    def get_scheduled_jobs(self) -> list[ScheduledJob]:
        from .tasks import cleanup

        return [
            ScheduledJob(
                id="online_booking_cleanup",
                func=cleanup,
                trigger="interval",
                trigger_args={"minutes": 15},
                name="Expire and purge online booking requests",
            ),
        ]
