"""Shapes shared by the global record search (#1875)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession


class SearchHit(BaseModel):
    """One record found by a provider.

    ``title`` and ``subtitle`` are plain, language-independent text (a
    name, a document number). Dates and amounts travel as values so the
    browser formats them for the user's language and currency. ``to`` is
    the frontend path that opens the record; it never contains the text
    that was searched.
    """

    id: UUID
    title: str
    subtitle: str | None = None
    date: date | datetime | None = None
    amount: Decimal | None = None
    to: str


SearchHandler = Callable[[AsyncSession, UUID, str, int], Awaitable[list[SearchHit]]]


@dataclass(frozen=True)
class SearchProvider:
    """What a module contributes to the global search.

    ``handler(db, clinic_id, query, limit)`` must filter by ``clinic_id``
    and return at most ``limit`` hits. ``permission`` is the full
    permission name that already gates the module's list route, so a
    person only finds what they could open anyway. Providers return
    identifying data only (names, numbers, dates, amounts): never clinical
    content.
    """

    key: str
    label: str
    permission: str
    handler: SearchHandler
    order: int = 100
