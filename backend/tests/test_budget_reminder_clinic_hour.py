"""Automatic quote reminders go out at 09:00 on each clinic's clock (#1279).

The job used to be a daily cron at 09:00 on the scheduler's clock, which
is UTC in the Docker image, so a clinic in Mexico City messaged its
patients at 03:00 local time. It is now an hourly gate, like the copilot
digest: a clinic is processed only when its own clock reads 09:00.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.budget.models import Budget
from app.modules.budget.tasks import send_budget_reminders
from app.modules.patients.models import Patient

# Wednesday 2031-03-05. Madrid is UTC+1 and Mexico City UTC-6 that day.
_DAY = date(2031, 3, 5)


async def _clinic_with_old_quote(
    db: AsyncSession, user: User, zone: str, valid_until: date = _DAY + timedelta(days=30)
) -> Budget:
    clinic = Clinic(
        id=uuid4(),
        name=f"Clinic {zone}",
        tax_id=f"B{uuid4().hex[:8]}",
        address={},
        timezone=zone,
        settings={"budget_reminders_enabled": True},
    )
    db.add(clinic)
    await db.flush()
    patient = Patient(
        id=uuid4(), clinic_id=clinic.id, first_name="Paz", last_name="Iente", email="p@test.com"
    )
    db.add(patient)
    await db.flush()
    # No ``sent`` history row, so the count starts at valid_from: 8 days.
    budget = Budget(
        clinic_id=clinic.id,
        patient_id=patient.id,
        budget_number=f"PRES-{uuid4().hex[:6]}",
        status="sent",
        valid_from=_DAY - timedelta(days=8),
        valid_until=valid_until,
        created_by=user.id,
        total=Decimal("150.00"),
    )
    db.add(budget)
    await db.flush()
    return budget


async def _reminded(db: AsyncSession, budget_id) -> bool:
    db.expire_all()
    row = (await db.execute(select(Budget).where(Budget.id == budget_id))).scalar_one()
    return row.last_reminder_sent_at is not None


@pytest.mark.asyncio
async def test_each_clinic_gets_its_reminders_at_nine_local_time(
    db_session: AsyncSession,
) -> None:
    user = User(
        email=f"rem-{uuid4().hex[:8]}@test.com", password_hash="x", first_name="R", last_name="I"
    )
    db_session.add(user)
    await db_session.flush()
    madrid = (await _clinic_with_old_quote(db_session, user, "Europe/Madrid")).id
    mexico = (await _clinic_with_old_quote(db_session, user, "America/Mexico_City")).id
    await db_session.commit()

    # 03:00 UTC: 04:00 in Madrid, 21:00 the evening before in Mexico City.
    await send_budget_reminders(now=datetime(2031, 3, 5, 3, 0, tzinfo=UTC))
    assert not await _reminded(db_session, madrid)
    assert not await _reminded(db_session, mexico)

    # 08:00 UTC: 09:00 in Madrid, 02:00 in Mexico City.
    await send_budget_reminders(now=datetime(2031, 3, 5, 8, 0, tzinfo=UTC))
    assert await _reminded(db_session, madrid)
    assert not await _reminded(db_session, mexico)

    # 15:00 UTC: 09:00 in Mexico City.
    await send_budget_reminders(now=datetime(2031, 3, 5, 15, 0, tzinfo=UTC))
    assert await _reminded(db_session, mexico)


@pytest.mark.asyncio
async def test_a_quote_past_valid_until_gets_no_reminder(db_session: AsyncSession) -> None:
    """09:00 local can come before the 02:00 UTC expiry sweep (east of UTC)."""
    user = User(
        email=f"rem-{uuid4().hex[:8]}@test.com", password_hash="x", first_name="R", last_name="I"
    )
    db_session.add(user)
    await db_session.flush()
    tokyo = (
        await _clinic_with_old_quote(
            db_session, user, "Asia/Tokyo", valid_until=_DAY - timedelta(days=1)
        )
    ).id
    await db_session.commit()

    # 00:00 UTC is 09:00 in Tokyo on _DAY; the quote ran out the day before.
    await send_budget_reminders(now=datetime(2031, 3, 5, 0, 0, tzinfo=UTC))
    assert not await _reminded(db_session, tokyo)
