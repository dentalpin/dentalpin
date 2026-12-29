"""Which staff account an imported ``professional`` / ``user`` row maps to.

``users.email`` is unique across the whole instance while a file belongs to one
clinic. An account that works in another clinic is never attached by email,
the same rule ``POST /auth/users`` applies (#95).
"""

from __future__ import annotations

import hashlib
import secrets
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.core.auth.models import User
from app.core.auth.service import revoke_all_for_user

from ..models import ImportWarning
from .base import MapperContext


def disabled_password_hash() -> str:
    """Sentinel bcrypt cannot match; login stays blocked until an access link is used."""
    return f"!migration_disabled:{secrets.token_urlsafe(32)}"


async def _find(ctx: MapperContext, email: str) -> tuple[User | None, bool]:
    """The account with ``email`` and whether this clinic may use it."""
    # Addresses written before #840 can carry capitals; match them, or the
    # import mints a second, unusable account for the same mailbox.
    users = list(
        await ctx.db.scalars(
            select(User)
            .options(selectinload(User.memberships))
            .where(func.lower(User.email) == email)
            .order_by(User.created_at, User.id)
            .execution_options(populate_existing=True)
        )
    )
    if not users:
        return None, True
    for user in users:
        if any(m.clinic_id == ctx.clinic_id for m in user.memberships):
            return user, True
    if any(user.memberships for user in users):
        return None, False

    # Removed from every clinic: the account comes back so its history stays
    # joined, without its old password, links and sessions (#1068).
    user = users[0]
    user.password_hash = disabled_password_hash()
    user.token_version += 1
    await revoke_all_for_user(ctx.db, user.id)
    return user, True


async def resolve_account(
    ctx: MapperContext, *, email: str, entity_type: str, source_id: str
) -> tuple[User | None, str]:
    """Return ``(existing account to reuse or None, email to create with)``.

    When the address is taken by staff of another clinic the row gets a
    placeholder address. It is derived from clinic + address, so the same
    person listed as both ``user`` and ``professional`` stays one account.
    """
    user, usable = await _find(ctx, email)
    if usable:
        return user, email

    ctx.db.add(
        ImportWarning(
            id=uuid4(),
            job_id=ctx.job_id,
            entity_type=entity_type,
            source_id=source_id,
            severity="warning",
            code=f"{entity_type}.email_already_registered",
            message=(
                f"{email} is already registered, so the person was imported as a new "
                "account with a placeholder email. Set another email in Settings → Users."
            ),
            raw_data=None,
        )
    )
    digest = hashlib.sha256(f"{ctx.clinic_id}:{email}".encode()).hexdigest()[:16]
    placeholder = f"migrado+{digest}@dental-bridge.local"
    user, usable = await _find(ctx, placeholder)
    if usable:
        return user, placeholder
    return None, f"migrado+{uuid4().hex}@dental-bridge.local"
