"""GET /razorpay/availability: the "Record payment" chips ask this.

Readable by every role allowed to collect (``payments.record.write``),
answers only whether the clinic can collect — never key, mode or
webhook health, which stay behind admin-only ``razorpay.settings.read``.
Before it existed the chips called ``/settings`` and every non-admin
role got a 403 and disabled chips.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.core.email.encryption import encrypt_password
from app.modules.razorpay.models import RazorpaySettings


async def _configure(db: AsyncSession, clinic_id, *, is_active: bool = True) -> None:
    db.add(
        RazorpaySettings(
            id=uuid4(),
            clinic_id=clinic_id,
            key_id="rzp_test_ABC123",
            key_secret_encrypted=encrypt_password("key-secret-value"),
            webhook_secret_encrypted=encrypt_password("webhook-secret-value"),
            is_active=is_active,
        )
    )
    await db.commit()


async def _as_role(db: AsyncSession, clinic_id, role: str) -> None:
    await db.execute(
        update(ClinicMembership).where(ClinicMembership.clinic_id == clinic_id).values(role=role)
    )
    await db.commit()


@pytest.mark.parametrize("role", ["admin", "dentist", "assistant", "receptionist"])
async def test_collecting_roles_see_the_gateway_available(
    role: str,
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    test_clinic: Clinic,
):
    await _configure(db_session, test_clinic.id)
    await _as_role(db_session, test_clinic.id, role)

    resp = await client.get("/api/v1/razorpay/availability", headers=auth_headers)

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data == {"available": True}
    # Nothing from the settings row leaks through this route.
    assert "key-secret-value" not in resp.text
    assert "webhook-secret-value" not in resp.text
    assert "rzp_test_ABC123" not in resp.text


async def test_a_role_that_cannot_collect_is_refused(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_clinic: Clinic
):
    # hygienist holds payments.record.read only.
    await _configure(db_session, test_clinic.id)
    await _as_role(db_session, test_clinic.id, "hygienist")

    resp = await client.get("/api/v1/razorpay/availability", headers=auth_headers)

    assert resp.status_code == 403


async def test_unconfigured_or_inactive_is_not_available(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_clinic: Clinic
):
    await _as_role(db_session, test_clinic.id, "receptionist")
    resp = await client.get("/api/v1/razorpay/availability", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"] == {"available": False}

    await _configure(db_session, test_clinic.id, is_active=False)
    resp = await client.get("/api/v1/razorpay/availability", headers=auth_headers)
    assert resp.json()["data"] == {"available": False}


async def test_settings_stay_admin_only(
    client: AsyncClient, auth_headers, db_session: AsyncSession, test_clinic: Clinic
):
    await _configure(db_session, test_clinic.id)
    await _as_role(db_session, test_clinic.id, "receptionist")

    assert (await client.get("/api/v1/razorpay/settings", headers=auth_headers)).status_code == 403
