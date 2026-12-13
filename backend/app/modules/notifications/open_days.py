"""Read the optional schedules calendar without registering its ORM models."""

from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agenda.tz import get_clinic_tz

weekly = table("clinic_weekly_schedules", column("id"), column("clinic_id"))
shifts = table(
    "schedule_shifts", column("clinic_weekly_id"), column("clinic_override_id"), column("weekday")
)
overrides = table(
    "clinic_overrides",
    *(column(key) for key in ("id", "clinic_id", "start_date", "end_date", "created_at", "kind")),
)


def due_through(
    local: datetime,
    days: int,
    send_at: time,
    weekdays: set[int],
    exceptions: list[tuple[date, date, bool]],
) -> datetime | None:
    """Find the last due appointment day, inclusive, in one pass per clinic.

    Count open days whose cutoff has NOT yet passed. The Nth such day
    is itself due (its own opening never counts towards its lead time).
    This includes late bookings, even when today's clinic is closed.
    """
    day = local.date()
    # Use the first occurrence of a repeated hour. In a spring gap,
    # send at the first sweep after the missing wall time.
    before_cutoff = local.time() < send_at
    if local.fold:
        cutoff = datetime.combine(day, send_at, local.tzinfo)
        before_cutoff = local.astimezone(UTC) < cutoff.astimezone(UTC)
    # Beyond the last exception, one week per required opening suffices.
    last = max((end for _, end, _ in exceptions), default=day)
    limit = last + timedelta(weeks=days + 1)
    while day <= limit:
        opened = next(
            (flag for start, end, flag in exceptions if start <= day <= end),
            day.weekday() in weekdays,
        )
        if opened and (day > local.date() or before_cutoff):
            days -= 1
            if days == 0:
                return datetime.combine(day, time.max, local.tzinfo).astimezone(UTC)
        day += timedelta(days=1)
    return None


async def reminder_window_end(
    db: AsyncSession, clinic_id: UUID, now: datetime, days: int, send_at: str
) -> datetime | None:
    local = now.astimezone(await get_clinic_tz(db, clinic_id))
    weekdays = set(
        await db.scalars(
            select(shifts.c.weekday)
            .join_from(weekly, shifts, weekly.c.id == shifts.c.clinic_weekly_id)
            .where(weekly.c.clinic_id == clinic_id)
        )
    )
    # Same precedence as schedules availability, including custom hours.
    has_hours = (
        select(shifts.c.clinic_override_id)
        .where(shifts.c.clinic_override_id == overrides.c.id)
        .exists()
    )
    rows = await db.execute(
        select(overrides.c.start_date, overrides.c.end_date, overrides.c.kind, has_hours)
        .where(overrides.c.clinic_id == clinic_id, overrides.c.end_date >= local.date())
        .order_by(overrides.c.start_date.desc(), overrides.c.created_at.desc())
    )
    exceptions = [
        (start, end, kind == "custom_hours" and hours) for start, end, kind, hours in rows
    ]
    return due_through(local, days, time.fromisoformat(send_at), weekdays, exceptions)
