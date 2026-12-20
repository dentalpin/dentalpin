"""Push and SMS fall back to the English system template (#1766).

The system push (notif_0008) and SMS (smg_0002) rows ship in es/en only.
A message in another language (clinic language or patient preference) used
to find no template: push was skipped with an empty body and SMS was
handed ``body_text=None`` and marked sent.
"""

from __future__ import annotations

import json
import types
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.config import settings
from app.modules.notifications.channels import Channel, channel_registry
from app.modules.notifications.channels.push_adapter import PushAdapter
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import CommunicationMessage, NotificationTemplate
from app.modules.notifications.push import PushSubscriptionService
from app.modules.notifications.service import NotificationService

KEY = "appointment_confirmation"


@pytest_asyncio.fixture
async def seeded(db_session):
    """The shipped push and SMS system rows, as the migrations seed them."""
    from app.modules.notifications.migrations.versions import (
        notif_0008_seed_push_templates as push_seed,
    )
    from app.modules.sms_gateway.migrations.versions import smg_0002_seed_sms_templates as sms_seed

    for key, es, en in push_seed.ROWS:
        for locale, (subject, body) in (("es", es), ("en", en)):
            await db_session.execute(
                push_seed._INSERT,
                {
                    "key": key,
                    "locale": locale,
                    "subject": subject,
                    "body": body,
                    "marker": push_seed.MARKER,
                },
            )
    for key, es_body, en_body in sms_seed.ROWS:
        for locale, body in (("es", es_body), ("en", en_body)):
            await db_session.execute(
                sms_seed._INSERT,
                {"key": key, "locale": locale, "body": body, "marker": sms_seed.MARKER},
            )
    await db_session.commit()


@pytest.mark.parametrize("channel", [Channel.PUSH, Channel.SMS])
@pytest.mark.parametrize("locale", ["de", "it", "pt-BR"])
@pytest.mark.asyncio
async def test_other_languages_get_the_english_system_row(
    db_session, test_clinic, seeded, channel, locale
):
    template = await NotificationService.get_template(
        db_session, test_clinic.id, KEY, locale, channel=channel.value
    )
    assert template is not None
    assert template.clinic_id is None and template.locale == "en"
    assert template.body_text


@pytest.mark.asyncio
async def test_a_matching_row_still_wins_and_exact_lookups_stay_exact(
    db_session, test_clinic, seeded
):
    db_session.add(
        NotificationTemplate(
            clinic_id=test_clinic.id,
            channel="sms",
            template_key=KEY,
            locale="de",
            body_text="Ihr Termin ist bestätigt.",
            is_system=False,
            is_active=True,
        )
    )
    await db_session.commit()
    found = await NotificationService.get_template(
        db_session, test_clinic.id, KEY, "de", channel="sms"
    )
    assert found.body_text == "Ihr Termin ist bestätigt."
    es = await NotificationService.get_template(
        db_session, test_clinic.id, KEY, "es", channel="push"
    )
    assert es.locale == "es"
    assert (
        await NotificationService.get_template(
            db_session, test_clinic.id, KEY, "it", channel="sms", exact_locale=True
        )
        is None
    )
    # Email keeps its file fallback; WhatsApp provider templates stay per language.
    for other in ("email", "whatsapp"):
        assert (
            await NotificationService.get_template(
                db_session, test_clinic.id, KEY, "de", channel=other
            )
            is None
        )


def _pem() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    return (
        ec.generate_private_key(ec.SECP256R1())
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


async def _set_language(client, auth_headers, lang):
    response = await client.patch(
        "/api/v1/auth/clinic/settings/communications",
        headers=auth_headers,
        json={"language": lang},
    )
    assert response.status_code == 200, response.text


async def _dispatch(db):
    await db.execute(
        update(CommunicationMessage).values(
            next_attempt_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    )
    await db.commit()
    await NotificationGateway.dispatch_outbox(db)
    db.expire_all()
    return (await db.execute(select(CommunicationMessage))).scalars().all()


@pytest.mark.asyncio
async def test_push_in_german_sends_the_english_text(
    client, auth_headers, db_session, test_clinic, test_patient, seeded, monkeypatch
):
    import app.modules.notifications.channels.push_adapter as push_module

    monkeypatch.setattr(settings, "DENTALPIN_VAPID_PRIVATE_KEY", _pem())
    monkeypatch.setattr(settings, "DENTALPIN_VAPID_SUBJECT", "mailto:test@example.com")
    pushed = []

    async def webpush_async(subscription_info, **kw):  # noqa: ARG001
        pushed.append(kw.get("data"))
        return types.SimpleNamespace(status=201, headers={})

    monkeypatch.setattr(push_module, "webpush_async", webpush_async)
    channel_registry.register(PushAdapter())
    await _set_language(client, auth_headers, "de")
    await PushSubscriptionService.subscribe(
        db_session,
        test_clinic.id,
        test_patient.id,
        "https://push.example/sub-de",
        {"p256dh": "p256dh-key", "auth": "auth-secret"},
        user_agent="test-browser",
    )
    await db_session.commit()
    msg = await NotificationGateway.enqueue(
        db_session, test_clinic.id, KEY, context={}, patient_id=test_patient.id, channels=["push"]
    )
    assert msg.channel == "push" and msg.status == "queued"
    await db_session.commit()

    rows = await _dispatch(db_session)
    assert [(r.channel, r.status, r.error_message) for r in rows] == [("push", "sent", None)]
    assert [json.loads(p) for p in pushed] == [
        {
            "title": "Appointment confirmed",
            "body": "Your appointment is confirmed. We look forward to seeing you.",
        }
    ]


@pytest.mark.asyncio
async def test_editor_shows_the_english_text_as_the_german_default(
    client, auth_headers, test_clinic, seeded
):
    res = await client.get(
        f"/api/v1/notifications/templates/editor/{KEY}",
        headers=auth_headers,
        params={"channel": "sms", "locale": "de"},
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["default_locale"] == "en" and not data["has_override"]
    assert data["current"]["body_text"].startswith("Your appointment is confirmed.")
