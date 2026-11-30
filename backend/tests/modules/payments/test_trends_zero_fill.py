"""``GET /payments/reports/trends`` returns every bucket in the range (#1317).

The endpoint used to return only the buckets that had a payment or refund.
``TrendAreaChart`` and the "Cash collected" sparkline place points by index,
so on the dashboard's daily chart 1, 2 and 28 Nov were drawn evenly spaced.
Empty buckets now come back as zero, for day, week, month and year.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment, Refund

URL = "/api/v1/payments/reports/trends"


async def _pay(client: AsyncClient, headers: dict, patient: Patient, day: str) -> str:
    r = await client.post(
        "/api/v1/payments",
        json={
            "patient_id": str(patient.id),
            "amount": "100.00",
            "method": "cash",
            "payment_date": day,
            "allocations": [{"target_type": "on_account", "amount": "100.00"}],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


async def _trend(client: AsyncClient, headers: dict, f: str, t: str, g: str) -> list[tuple]:
    r = await client.get(
        URL, params={"date_from": f, "date_to": t, "granularity": g}, headers=headers
    )
    assert r.status_code == 200, r.text
    return [
        (p["bucket_start"], Decimal(p["collected"]), Decimal(p["refunded"]), Decimal(p["net"]))
        for p in r.json()["data"]["points"]
    ]


@pytest.mark.asyncio
async def test_daily_trend_returns_every_day_of_the_range(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    for day in ("2026-11-01", "2026-11-02", "2026-11-28"):
        await _pay(client, auth_headers, test_patient, day)

    points = await _trend(client, auth_headers, "2026-11-01", "2026-11-30", "day")

    assert [p[0] for p in points] == [f"2026-11-{d:02d}" for d in range(1, 31)]
    paid = {"2026-11-01", "2026-11-02", "2026-11-28"}
    for bucket_start, collected, refunded, net in points:
        expected = Decimal("100.00") if bucket_start in paid else Decimal("0")
        assert (collected, refunded, net) == (expected, Decimal("0"), expected), bucket_start


@pytest.mark.asyncio
async def test_weekly_trend_fills_empty_weeks_from_the_monday_of_the_first(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    # 2026-11-04 is a Wednesday; its week starts Monday 2 Nov.
    await _pay(client, auth_headers, test_patient, "2026-11-04")
    await _pay(client, auth_headers, test_patient, "2026-11-25")

    points = await _trend(client, auth_headers, "2026-11-04", "2026-11-30", "week")

    assert [(p[0], p[1]) for p in points] == [
        ("2026-11-02", Decimal("100.00")),
        ("2026-11-09", Decimal("0")),
        ("2026-11-16", Decimal("0")),
        ("2026-11-23", Decimal("100.00")),
        ("2026-11-30", Decimal("0")),
    ]


@pytest.mark.asyncio
async def test_monthly_trend_fills_across_dst_and_buckets_refunds_on_clinic_days(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
):
    # Madrid moves to summer time on 29 Mar 2026 and back on 25 Oct 2026.
    test_clinic.timezone = "Europe/Madrid"
    await db_session.commit()
    pid = await _pay(client, auth_headers, test_patient, "2026-02-10")
    user = User(
        email=f"staff-{uuid4().hex[:8]}@test.com",
        password_hash="x",
        first_name="Dra",
        last_name="Mes",
    )
    db_session.add(user)
    await db_session.flush()
    payment = await db_session.get(Payment, pid)
    assert payment is not None
    # 23:30 UTC on 31 Oct is 00:30 on 1 Nov in Madrid: a November refund.
    db_session.add(
        Refund(
            clinic_id=test_clinic.id,
            payment_id=payment.id,
            amount=Decimal("30.00"),
            method="cash",
            reason_code="error",
            refunded_at=datetime(2026, 10, 31, 23, 30, tzinfo=UTC),
            refunded_by=user.id,
        )
    )
    await db_session.commit()

    points = await _trend(client, auth_headers, "2026-01-15", "2026-12-31", "month")

    assert [p[0] for p in points] == [date(2026, m, 1).isoformat() for m in range(1, 13)]
    by_month = {p[0]: (p[1], p[2]) for p in points}
    assert by_month["2026-02-01"] == (Decimal("100.00"), Decimal("0"))
    assert by_month["2026-10-01"] == (Decimal("0"), Decimal("0"))
    assert by_month["2026-11-01"] == (Decimal("0"), Decimal("30.00"))
    assert by_month["2026-03-01"] == (Decimal("0"), Decimal("0"))


@pytest.mark.asyncio
async def test_yearly_trend_and_a_single_empty_day(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    await _pay(client, auth_headers, test_patient, "2026-06-01")

    years = await _trend(client, auth_headers, "2024-03-01", "2026-12-31", "year")
    assert [(p[0], p[1]) for p in years] == [
        ("2024-01-01", Decimal("0")),
        ("2025-01-01", Decimal("0")),
        ("2026-01-01", Decimal("100.00")),
    ]

    empty_day = await _trend(client, auth_headers, "2026-06-02", "2026-06-02", "day")
    assert empty_day == [("2026-06-02", Decimal("0"), Decimal("0"), Decimal("0"))]

    inverted = await _trend(client, auth_headers, "2026-06-02", "2026-06-01", "day")
    assert inverted == []


@pytest.mark.asyncio
async def test_a_range_too_long_for_its_granularity_is_rejected(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    r = await client.get(
        URL,
        params={"date_from": "1900-01-01", "date_to": "2026-12-31", "granularity": "day"},
        headers=auth_headers,
    )
    assert r.status_code == 422, r.text

    r = await client.get(
        URL,
        params={"date_from": "1900-01-01", "date_to": "2026-12-31", "granularity": "month"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["data"]["points"]) == 127 * 12
