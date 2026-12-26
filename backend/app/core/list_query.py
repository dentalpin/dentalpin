"""Shared helpers for list endpoints across modules.

Centralises the ``?sort=field:dir`` parsing and the bounded-IDs cap that
the four upgraded list pages (`/patients`, `/budgets`, `/invoices`,
`/payments`) plus the cross-module summary endpoints all need.

Also home of the free-text search clause (``search_condition``) shared
by the patient and lead lists, so "surname name" and a phone typed with
other spacing behave the same on both.

Kept deliberately tiny — modules wire the helper into their own router
+ service. No SQLAlchemy session ownership here, just clause builders.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.sql.elements import ColumnElement, UnaryExpression

from app.core.text_search import fold_contains

ASC = "asc"
DESC = "desc"
_DIRECTIONS = {ASC, DESC}


def parse_sort(
    value: str | None,
    allow: dict[str, Any],
    default: str,
) -> UnaryExpression:
    """Parse ``field:dir`` against an allow-list of column expressions.

    Args:
        value: The raw ``?sort=`` query param. ``None`` → use ``default``.
        allow: ``{"public_field_name": <sqla column or expr>}``. Public names
            decouple the URL from internal column naming.
        default: Fallback sort, e.g. ``"created_at:desc"``. Must reference a
            field present in ``allow``.

    Returns:
        A SQLAlchemy ``column.asc()`` / ``column.desc()`` clause ready for
        ``query.order_by(...)``.

    Raises:
        HTTPException 422 on unknown field, malformed value or bad direction.
    """
    raw = (value or default).strip()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Empty sort value")

    field, _, direction = raw.partition(":")
    field = field.strip()
    direction = (direction or ASC).strip().lower()

    if field not in allow:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(f"Invalid sort field {field!r}. Allowed: {sorted(allow.keys())}"),
        )
    if direction not in _DIRECTIONS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid sort direction {direction!r}. Use 'asc' or 'desc'.",
        )

    col = allow[field]
    return col.asc() if direction == ASC else col.desc()


def cap_ids(ids: list[Any] | None, *, cap: int) -> list[Any] | None:
    """Return ``ids`` unchanged if within the cap, else raise 422.

    Used by endpoints that accept a bounded ID list as a query param or
    body field. ``None`` and ``[]`` pass through (callers decide whether
    those mean "no filter" or "no match").
    """
    if ids is None:
        return None
    if len(ids) > cap:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Too many ids ({len(ids)}); cap is {cap}",
        )
    return ids


# Phone mode (#1373). A search made only of digits and phone punctuation
# (``+``, spaces, ``-``, ``.``, brackets) with at least this many digits
# is also compared against a digits-only copy of the phone column. Fewer
# digits (a year, a house number) stay plain text search.
PHONE_MIN_DIGITS = 6
_PHONE_SHAPE = re.compile(r"[\d\s+\-.()]+")
_NON_DIGITS = re.compile(r"\D")
# Same rule as ``leads/matching.py`` (``phone_key``): only the trailing 9
# digits are compared, so a country prefix ("+34", "+1") on either side
# doesn't matter. Keep the two in step, and the frontend twin
# ``frontend/app/utils/phoneKey.ts`` (duplicate-phone warnings).
PHONE_KEY_LENGTH = 9


def phone_search_key(search: str | None) -> str | None:
    """Digits a phone-shaped search is matched on, or ``None``.

    ``None`` when the search is not phone-shaped or has fewer than
    ``PHONE_MIN_DIGITS`` digits; otherwise its trailing
    ``PHONE_KEY_LENGTH`` digits.
    """
    search = (search or "").strip()
    if not _PHONE_SHAPE.fullmatch(search):
        return None
    digits = _NON_DIGITS.sub("", search)
    if len(digits) < PHONE_MIN_DIGITS:
        return None
    return digits[-PHONE_KEY_LENGTH:]


def phone_digits_match(phone: Any, key: str) -> ColumnElement[bool]:
    """``phone`` (a column or expression) holds ``key`` on digits only."""
    stored_digits = func.regexp_replace(func.coalesce(phone, ""), r"\D", "", "g")
    # Substring, not equality: a partly typed number still matches, like
    # the plain search does.
    return stored_digits.contains(key, autoescape=True)


def _phone_condition(search: str, phone_column: Any) -> ColumnElement[bool] | None:
    """Digits-only match of a phone-shaped search, or ``None``."""
    key = phone_search_key(search)
    if key is None:
        return None
    return phone_digits_match(phone_column, key)


def search_condition(
    search: str | None,
    fields: tuple[Any, ...],
    *,
    phone_column: Any = None,
) -> ColumnElement[bool] | None:
    """WHERE clause for a free-text list search, or ``None`` when blank.

    The query is split on whitespace into terms. A row matches when
    **every** term matches **some** of ``fields`` (AND across terms, OR
    across fields), so "first last" and the reversed "last first" both
    find a name. Pass a concatenated name expression among ``fields``
    when the name is split over columns, so one term can span the
    boundary.

    With ``phone_column``, a phone-shaped search also matches that column
    on digits only, whatever its spacing or country prefix. It is added
    to the term match, not swapped in: digits may also be part of another
    field (a national ID).
    """
    if not search or not search.strip():
        return None
    # Case- and accent-insensitive (#1377); a typed ``%`` / ``_`` stays
    # literal (#1245).
    term_match = and_(
        *(or_(*(fold_contains(field, term) for field in fields)) for term in search.split())
    )
    if phone_column is None:
        return term_match
    phone_match = _phone_condition(search.strip(), phone_column)
    if phone_match is None:
        return term_match
    return or_(term_match, phone_match)
