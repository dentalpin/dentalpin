"""Rate-limit posture pins (#530).

The limiter is on everywhere except the pytest suite; ENVIRONMENT is a
closed enum so a typo cannot silently degrade to development behavior.
"""

import gc
import warnings
from uuid import uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.config import Settings


def test_environment_rejects_unknown_value() -> None:
    with pytest.raises(ValidationError, match="ENVIRONMENT"):
        Settings(ENVIRONMENT="staging-typo")


@pytest.mark.parametrize("value", ["development", "test", "production"])
def test_environment_accepts_known_values(value: str) -> None:
    # Explicit long secrets: ambient CI secrets are short, and the
    # production SECRET_KEY / public-key floors must not mask the enum
    # check.
    settings = Settings(
        ENVIRONMENT=value,
        SECRET_KEY="x" * 32,
        BUDGET_PUBLIC_SECRET_KEY="x" * 32,
        AGENDA_PUBLIC_SECRET_KEY="x" * 32,
    )
    assert settings.ENVIRONMENT == value


@pytest.mark.asyncio
async def test_login_is_rate_limited_when_limiter_enabled(client: AsyncClient) -> None:
    """Six rapid logins: the sixth answers 429 while the limiter is on."""
    from app.core.auth.router import limiter

    limiter.enabled = True
    try:
        statuses = []
        for _ in range(6):
            response = await client.post(
                "/api/v1/auth/login",
                data={"username": "nobody@example.com", "password": "wrongpass1234"},
            )
            statuses.append(response.status_code)
        assert statuses[:5] == [401] * 5, statuses
        assert statuses[5] == 429, statuses
    finally:
        limiter.enabled = False


REFRESH = "/api/v1/auth/refresh"


async def _refresh_statuses(client: AsyncClient, n: int, **kwargs) -> list[int]:
    return [(await client.post(REFRESH, **kwargs)).status_code for _ in range(n)]


@pytest.mark.asyncio
async def test_refresh_is_rate_limited_per_user_when_limiter_enabled(
    client: AsyncClient,
) -> None:
    """#1495: SlowAPI calls key_func synchronously, so an async key
    function gave every request its own coroutine-named bucket and the
    10/minute refresh limit never tripped. With the limiter on, the 11th
    refresh for the same user answers 429, for cookie and body clients,
    each user has their own bucket, and no coroutine is left un-awaited.
    """
    from app.core.auth.router import limiter
    from app.core.auth.service import create_refresh_token

    # Unknown users: the endpoint answers 401, but the limiter runs first.
    cookie_token = create_refresh_token(uuid4())
    body_token = create_refresh_token(uuid4())
    limiter.enabled = True
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            client.cookies.set("dp_refresh", cookie_token)
            try:
                cookie_statuses = await _refresh_statuses(client, 11)
            finally:
                client.cookies.delete("dp_refresh")
            # Same client IP, different user: a fresh bucket.
            body_statuses = await _refresh_statuses(client, 11, json={"refresh_token": body_token})
            gc.collect()
        assert 429 not in cookie_statuses[:10], cookie_statuses
        assert cookie_statuses[10] == 429, cookie_statuses
        assert 429 not in body_statuses[:10], body_statuses
        assert body_statuses[10] == 429, body_statuses
        never_awaited = [w for w in caught if "never awaited" in str(w.message)]
        assert not never_awaited, never_awaited
    finally:
        limiter.enabled = False
        limiter.reset()


@pytest.mark.asyncio
async def test_refresh_without_token_is_rate_limited_by_ip(client: AsyncClient) -> None:
    """No cookie and no body: the refresh limiter falls back to the client IP."""
    from app.core.auth.router import limiter

    limiter.enabled = True
    try:
        statuses = await _refresh_statuses(client, 11)
        assert statuses[:10] == [401] * 10, statuses
        assert statuses[10] == 429, statuses
    finally:
        limiter.enabled = False
        limiter.reset()
