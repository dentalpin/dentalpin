"""Consume the optional calendar provider of the active schedules module."""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time
from itertools import islice
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plugins import module_registry
from app.modules.agenda.tz import get_clinic_tz

CalendarStatus = Literal["available", "schedules_unavailable", "no_weekly_hours"]


async def clinic_calendar(db: AsyncSession, clinic_id: UUID):
    """Discovery alone does not mean the module is installed (ADR 0020)."""
    if module_registry.is_active("schedules"):
        provider = getattr(module_registry.get("schedules"), "get_clinic_calendar", None)
        if provider is not None:
            calendar = await provider(db, clinic_id)
            if calendar is None:
                return "no_weekly_hours", None
            return "available", calendar
    return "schedules_unavailable", None


def due_through(
    local: datetime, days: int, send_at: time, openings: Iterable[date]
) -> datetime | None:
    """The Nth opening whose cutoff is still ahead is the last due visit day.

    A visit does not count its own day towards the lead time. Looking forward
    from now includes late bookings, even during the night or a closure.
    """
    day = local.date()
    # Use the first occurrence of a repeated hour. In a spring gap,
    # send at the first sweep after the missing wall time.
    before_cutoff = local.time() < send_at
    if local.fold:
        cutoff = datetime.combine(day, send_at, local.tzinfo)
        before_cutoff = local.astimezone(UTC) < cutoff.astimezone(UTC)
    upcoming = (d for d in openings if d > day or (d == day and before_cutoff))
    last = next(islice(upcoming, days - 1, days), None)
    if last is None:
        return None
    return datetime.combine(last, time.max, local.tzinfo).astimezone(UTC)


async def reminder_window_end(
    db: AsyncSession, clinic_id: UUID, now: datetime, days: int, send_at: str
) -> datetime | None:
    _, calendar = await clinic_calendar(db, clinic_id)
    if calendar is None:
        return None
    local = now.astimezone(await get_clinic_tz(db, clinic_id))
    return due_through(
        local, days, time.fromisoformat(send_at), await calendar.open_dates(db, local.date())
    )
