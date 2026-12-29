"""An account shared by several clinics is changed by an admin of all of them.

Name, email, active flag and password belong to the account; role and
``is_professional`` belong to one clinic's membership and stay with it.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from tests.test_auth_last_admin import manager_headers  # noqa: F401

USERS = "/api/v1/auth/users"


@pytest.fixture
async def shared(db_session: AsyncSession, test_clinic: Clinic) -> tuple[User, Clinic]:
    """A dentist of the caller's clinic who also works in another one."""
    other = Clinic(id=uuid4(), name="Other", tax_id="X99999999", settings={})
    user = User(
        id=uuid4(),
        email="shared@test.clinic",
        password_hash="x",
        first_name="Sam",
        last_name="Shared",
        professional_id="123",
    )
    db_session.add_all([other, user])
    await db_session.flush()
    for clinic in (test_clinic, other):
        db_session.add(
            ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic.id, role="dentist")
        )
    await db_session.commit()
    return user, other


async def _join(db: AsyncSession, client: AsyncClient, headers: dict, clinic: Clinic, role: str):
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["data"]["user"]["id"]
    db.add(ClinicMembership(id=uuid4(), user_id=me, clinic_id=clinic.id, role=role))
    await db.commit()
    return me


@pytest.mark.parametrize("caller_role_elsewhere", [None, "dentist"])
async def test_access_link_needs_an_admin_of_every_clinic(
    client, auth_headers, db_session, test_clinic, shared, caller_role_elsewhere
) -> None:
    user, other = shared
    params = {"clinic_id": str(test_clinic.id)}
    if caller_role_elsewhere:
        await _join(db_session, client, auth_headers, other, caller_role_elsewhere)

    r = await client.post(f"{USERS}/{user.id}/invite-link", headers=auth_headers, params=params)
    assert r.status_code == 403, r.text


async def test_admin_of_every_clinic_manages_the_account(
    client, auth_headers, db_session, test_clinic, shared
) -> None:
    user, other = shared
    params = {"clinic_id": str(test_clinic.id)}
    await _join(db_session, client, auth_headers, other, "admin")

    r = await client.post(f"{USERS}/{user.id}/invite-link", headers=auth_headers, params=params)
    assert r.status_code == 200, r.text
    r = await client.put(
        f"{USERS}/{user.id}", headers=auth_headers, params=params, json={"first_name": "New"}
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "change",
    [
        {"email": "new@test.clinic"},
        {"first_name": "New"},
        {"last_name": "New"},
        {"professional_id": None},
        {"is_active": False},
        {"role": "assistant", "email": "new@test.clinic"},
    ],
)
async def test_account_fields_need_an_admin_of_every_clinic(
    client, auth_headers, db_session, shared, change
) -> None:
    user, _ = shared
    r = await client.put(f"{USERS}/{user.id}", headers=auth_headers, json=change)
    assert r.status_code == 403, r.text

    row = await db_session.scalar(
        select(User).where(User.id == user.id).execution_options(populate_existing=True)
    )
    assert (row.email, row.first_name, row.last_name, row.professional_id, row.is_active) == (
        "shared@test.clinic",
        "Sam",
        "Shared",
        "123",
        True,
    )


async def test_a_clinic_still_sets_its_own_role(client, auth_headers, db_session, shared) -> None:
    """Unchanged account fields sent along are not a change."""
    user, _ = shared
    user.email = "Shared@test.clinic"  # stored before #840
    await db_session.commit()
    r = await client.put(
        f"{USERS}/{user.id}",
        headers=auth_headers,
        json={
            "role": "hygienist",
            "is_professional": False,
            "email": "shared@test.clinic",
            "first_name": "Sam",
            "last_name": "Shared",
            "professional_id": "123",
            "is_active": True,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["role"] == "hygienist"


async def test_own_account_stays_editable(
    client, auth_headers, db_session, test_clinic, shared
) -> None:
    me = await _join(db_session, client, auth_headers, shared[1], "dentist")
    r = await client.put(
        f"{USERS}/{me}",
        headers=auth_headers,
        params={"clinic_id": str(test_clinic.id)},
        json={"first_name": "Me"},
    )
    assert r.status_code == 200, r.text


async def test_custom_role_still_manages_staff_of_its_own_clinic(
    client,
    db_session,
    test_clinic,
    shared,
    manager_headers,  # noqa: F811
) -> None:
    local = User(
        id=uuid4(), email="local@test.clinic", password_hash="x", first_name="L", last_name="O"
    )
    db_session.add(local)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=local.id, clinic_id=test_clinic.id, role="dentist")
    )
    await db_session.commit()

    r = await client.post(f"{USERS}/{local.id}/invite-link", headers=manager_headers)
    assert r.status_code == 200, r.text
    r = await client.post(f"{USERS}/{shared[0].id}/invite-link", headers=manager_headers)
    assert r.status_code == 403, r.text

    # Admin of the other clinic only: still not an admin of every clinic.
    await _join(db_session, client, manager_headers, shared[1], "admin")
    r = await client.post(
        f"{USERS}/{shared[0].id}/invite-link",
        headers=manager_headers,
        params={"clinic_id": str(test_clinic.id)},
    )
    assert r.status_code == 403, r.text
