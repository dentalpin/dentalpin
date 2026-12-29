"""Imported staff never join an account that works in another clinic."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.migration_import.mappers.professional import ProfessionalMapper
from app.modules.migration_import.mappers.user import UserMapper
from app.modules.migration_import.models import ImportWarning

from .test_user_email_case import _setup

EMAIL = "taken@clinic.example"
MAPPERS = [(UserMapper, "user"), (ProfessionalMapper, "professional")]


async def _import(ctx, mapper, entity_type, canonical=None):
    return await mapper().apply(
        ctx,
        entity_type=entity_type,
        payload={"email": EMAIL, "given_name": "Anna", "family_name": "K", "role": "admin"},
        raw={},
        canonical_uuid=canonical or str(uuid4()),
        source_id="1",
        source_system="gesden",
    )


async def _account(db, *clinic_ids) -> User:
    user = User(id=uuid4(), email=EMAIL.title(), password_hash="x", first_name="T", last_name="K")
    db.add(user)
    await db.flush()
    for clinic_id in clinic_ids:
        db.add(
            ClinicMembership(id=uuid4(), clinic_id=clinic_id, user_id=user.id, role="receptionist")
        )
    await db.flush()
    return user


async def _clinics(db, user_id) -> set:
    return set(
        await db.scalars(
            select(ClinicMembership.clinic_id).where(ClinicMembership.user_id == user_id)
        )
    )


@pytest.fixture
async def other(db_session) -> Clinic:
    clinic = Clinic(id=uuid4(), name="Other", tax_id="B2")
    db_session.add(clinic)
    await db_session.flush()
    return clinic


@pytest.mark.parametrize(("mapper", "entity_type"), MAPPERS)
async def test_email_of_another_clinic_gets_its_own_account(
    db_session, other, mapper, entity_type
) -> None:
    clinic, _, ctx = await _setup(db_session)
    taken = await _account(db_session, other.id)

    imported = await _import(ctx, mapper, entity_type)

    assert imported != taken.id
    assert await _clinics(db_session, taken.id) == {other.id}
    assert await _clinics(db_session, imported) == {clinic.id}
    created = await db_session.get(User, imported)
    assert created.email.endswith("@dental-bridge.local")
    assert created.password_hash.startswith("!migration_disabled:")
    codes = list(await db_session.scalars(select(ImportWarning.code)))
    assert codes == [f"{entity_type}.email_already_registered"]


async def test_same_person_as_user_and_professional_stays_one_account(db_session, other) -> None:
    _, _, ctx = await _setup(db_session)
    await _account(db_session, other.id)

    first = await _import(ctx, ProfessionalMapper, "professional")
    second = await _import(ctx, UserMapper, "user")

    assert first == second


@pytest.mark.parametrize(("mapper", "entity_type"), MAPPERS)
async def test_placeholder_taken_by_another_clinic_is_not_attached_either(
    db_session, other, mapper, entity_type
) -> None:
    clinic, _, ctx = await _setup(db_session)
    await _account(db_session, other.id)
    placeholder = await _import(ctx, mapper, entity_type)
    membership = await db_session.scalar(
        select(ClinicMembership).where(ClinicMembership.user_id == placeholder)
    )
    membership.clinic_id = other.id
    await db_session.flush()

    imported = await _import(ctx, mapper, entity_type)

    assert imported != placeholder
    assert await _clinics(db_session, imported) == {clinic.id}


@pytest.mark.parametrize(("mapper", "entity_type"), MAPPERS)
async def test_staff_shared_with_this_clinic_is_reused(
    db_session, other, mapper, entity_type
) -> None:
    clinic, _, ctx = await _setup(db_session)
    member = await _account(db_session, clinic.id, other.id)

    assert await _import(ctx, mapper, entity_type) == member.id
    assert await _clinics(db_session, member.id) == {clinic.id, other.id}
    assert not list(await db_session.scalars(select(ImportWarning.id)))


@pytest.mark.parametrize(("mapper", "entity_type"), MAPPERS)
async def test_someone_removed_from_every_clinic_needs_a_new_access_link(
    db_session, mapper, entity_type
) -> None:
    clinic, _, ctx = await _setup(db_session)
    removed = await _account(db_session)
    version = removed.token_version

    assert await _import(ctx, mapper, entity_type) == removed.id
    await db_session.refresh(removed)

    assert await _clinics(db_session, removed.id) == {clinic.id}
    assert removed.password_hash.startswith("!migration_disabled:")
    assert removed.token_version == version + 1


@pytest.mark.parametrize(("mapper", "entity_type"), MAPPERS)
async def test_own_member_wins_over_an_older_spelling_elsewhere(
    db_session, other, mapper, entity_type
) -> None:
    clinic, _, ctx = await _setup(db_session)
    await _account(db_session, other.id)
    own = User(id=uuid4(), email=EMAIL, password_hash="x", first_name="T", last_name="K")
    db_session.add(own)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), clinic_id=clinic.id, user_id=own.id, role="dentist")
    )
    await db_session.flush()

    assert await _import(ctx, mapper, entity_type) == own.id
    assert own.password_hash == "x"
