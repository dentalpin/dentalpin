"""``POST /api/v1/search``: one box that finds records across modules (#1875).

What is typed is sent in the request body, never in the URL, is not logged,
and is not stored; the response is not cacheable. Every provider runs only
if the caller holds the permission that already gates that module's list,
and always receives the caller's own ``clinic_id``.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.dependencies import ClinicContext, get_clinic_context
from app.core.auth.rbac import has_permission_for
from app.core.schemas import ApiResponse
from app.core.search.registry import search_registry
from app.core.search.types import SearchHit
from app.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/search", tags=["search"])

MIN_QUERY_LENGTH = 2
MAX_TERMS = 6
HITS_PER_GROUP = 3
# "Show more" asks for one group only and gets up to this many hits.
MAX_GROUP_HITS = 20


class SearchRequest(BaseModel):
    q: str = Field(max_length=100)
    # Only this group, with up to MAX_GROUP_HITS hits ("show more" and the
    # type filter). Unknown or not permitted keys simply return nothing.
    group: str | None = Field(default=None, max_length=40)


class SearchGroup(BaseModel):
    key: str
    label: str
    hits: list[SearchHit]
    has_more: bool = False


class SearchAvailable(BaseModel):
    key: str
    label: str


class SearchResponse(BaseModel):
    groups: list[SearchGroup]
    # The types this person may search, with or without hits, so the screen
    # offers a filter button only for what they can open.
    available: list[SearchAvailable] = []


@router.post("", response_model=ApiResponse[SearchResponse])
async def global_search(
    body: SearchRequest,
    response: Response,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[SearchResponse]:
    response.headers["Cache-Control"] = "no-store"
    terms = body.q.split()[:MAX_TERMS]
    query = " ".join(terms)
    allowed = []
    for provider in search_registry.providers():
        if await has_permission_for(db, ctx.clinic_id, ctx.role, provider.permission):
            allowed.append(provider)
    available = [SearchAvailable(key=p.key, label=p.label) for p in allowed]
    if len(query) < MIN_QUERY_LENGTH:
        return ApiResponse(data=SearchResponse(groups=[], available=available))

    limit = MAX_GROUP_HITS if body.group else HITS_PER_GROUP
    groups: list[SearchGroup] = []
    for provider in allowed:
        if body.group and provider.key != body.group:
            continue
        try:
            # A savepoint keeps one failing provider from aborting the
            # transaction the next one needs.
            async with db.begin_nested():
                hits = await provider.handler(db, ctx.clinic_id, query, limit + 1)
        except Exception as exc:
            # Only the provider and the error class: the message of a
            # database error can echo the statement and the typed text.
            logger.warning("Search provider %s failed (%s)", provider.key, type(exc).__name__)
            continue
        if hits:
            groups.append(
                SearchGroup(
                    key=provider.key,
                    label=provider.label,
                    hits=hits[:limit],
                    has_more=len(hits) > limit,
                )
            )
    return ApiResponse(data=SearchResponse(groups=groups, available=available))
