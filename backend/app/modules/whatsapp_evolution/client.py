"""Thin HTTP client for the Evolution API (v2).

The server URL and global key come from the environment, so only the
operator of the deployment decides which Evolution server is used.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

_TIMEOUT = 20.0


class EvolutionError(Exception):
    """Transport failure or non-2xx answer from Evolution."""


def base_url() -> str:
    return os.environ.get("EVOLUTION_API_URL", "").rstrip("/")


def api_key() -> str:
    return os.environ.get("EVOLUTION_API_KEY", "")


def is_configured() -> bool:
    return bool(base_url() and api_key())


async def request(
    method: str, path: str, json: dict | None = None, params: dict | None = None
) -> Any:
    if not is_configured():
        raise EvolutionError("evolution_not_configured")
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
            r = await client.request(
                method,
                base_url() + path,
                json=json,
                params=params,
                headers={"apikey": api_key(), "Content-Type": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise EvolutionError(f"evolution_unreachable: {exc}") from exc
    if r.status_code >= 300:
        raise EvolutionError(f"HTTP {r.status_code}: {r.text[:300]}")
    try:
        return r.json()
    except ValueError:
        return {}
