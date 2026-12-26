"""A message for a channel nobody serves uses up its attempts (#1788)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.notifications.channels import (
    AdapterResult,
    Channel,
    SendStatus,
    channel_registry,
)
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import CommunicationMessage


@pytest.mark.asyncio
async def test_message_stops_retrying_and_is_not_sent_after_reconnect(
    db_session, test_clinic, monkeypatch
) -> None:
    async def _no_adapter(*args, **kwargs):
        return None

    msg = CommunicationMessage(
        clinic_id=test_clinic.id,
        channel="whatsapp",
        direction="outbound",
        template_key="manual_reply",
        message_kind="session",
        to_address="+34600000000",
        body_text="Su cita de mañana queda cancelada",
        status="queued",
        max_attempts=3,
    )
    db_session.add(msg)
    await db_session.commit()

    with monkeypatch.context() as disconnected:
        disconnected.setattr(NotificationGateway, "_supporting_adapter", _no_adapter)
        for attempt in range(1, 4):
            msg.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
            await db_session.commit()
            assert await NotificationGateway.dispatch_outbox(db_session) == 1
            assert (msg.status, msg.attempts) == ("failed", attempt)

    sent: list[str] = []

    class Reconnected:
        channel = Channel.WHATSAPP
        adapter_name = "reconnected_whatsapp_test"

        async def supports(self, db, clinic_id):  # noqa: ARG002
            return True

        async def send(self, db, message):  # noqa: ARG002
            sent.append(message.body_text)
            return AdapterResult(status=SendStatus.SENT, provider="test", provider_message_id="x")

    channel_registry.register(Reconnected())
    try:
        msg.next_attempt_at = datetime.now(UTC) - timedelta(days=1)
        await db_session.commit()
        assert await NotificationGateway.dispatch_outbox(db_session) == 0
    finally:
        channel_registry.unregister("reconnected_whatsapp_test")
    assert sent == []
