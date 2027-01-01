"""Shared fixtures of the notifications tests."""

from __future__ import annotations

import ipaddress

import pytest

from app.core.webhooks import url_safety


@pytest.fixture(autouse=True)
def _push_hosts_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    """Example push hosts have no DNS record; give them a public address."""

    async def resolved(hostname: str) -> list[ipaddress.IPv4Address]:
        return [ipaddress.IPv4Address("93.184.216.34")]

    monkeypatch.setattr(url_safety, "_resolved_ips", resolved)
