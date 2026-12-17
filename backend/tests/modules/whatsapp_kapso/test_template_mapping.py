"""Mapping a synced Kapso template stores it under the template's own language.

The settings page used to post ``locale: 'es'`` for every template, so an
English template was stored as ``es`` + ``pending`` and an ``en`` clinic got
no WhatsApp channel (``no_viable_channel``). Meta template languages are
codes like ``en_US`` / ``pt_BR``: the mapping serves the DentalPin locale
(``en`` / ``pt-BR``) and the adapter sends the template's own code (#1680).
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic
from app.modules.notifications.channels import Channel, OutboundMessage, channel_registry
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import NotificationPreference, NotificationTemplate
from app.modules.whatsapp_kapso import client as kclient
from app.modules.whatsapp_kapso.adapter import KapsoAdapter
from app.modules.whatsapp_kapso.service import KapsoService

SYNC = "/api/v1/whatsapp_kapso/templates/sync"
MAP = "/api/v1/whatsapp_kapso/templates/map"


async def _setup(db, clinic_id, monkeypatch, templates):
    await KapsoService.upsert_settings(
        db,
        clinic_id,
        {
            "api_key": "k",
            "phone_number_id": "pn-kml",
            "business_account_id": "ba1",
            "webhook_secret": "s",
        },
    )

    async def fake_list(api_key, ba):
        return templates

    monkeypatch.setattr(kclient, "list_templates", fake_list)


async def _whatsapp_rows(db, clinic_id):
    rows = (
        (
            await db.execute(
                select(NotificationTemplate).where(
                    NotificationTemplate.clinic_id == clinic_id,
                    NotificationTemplate.channel == "whatsapp",
                )
            )
        )
        .scalars()
        .all()
    )
    return [
        (t.template_key, t.locale, t.provider_template_name, t.provider_template_status)
        for t in rows
    ]


def _tpl(name, language, status="APPROVED"):
    return {"name": name, "language": language, "status": status, "category": "UTILITY"}


@pytest.mark.parametrize(
    ("language", "locale"),
    [
        ("en", "en"),
        ("en_US", "en"),
        ("es_ES", "es"),
        ("pt_BR", "pt-BR"),
        ("pt_PT", "pt"),
        ("fr", "fr"),
        ("zh_CN", "zh-CN"),
    ],
)
def test_locale_for_language(language, locale):
    from app.modules.whatsapp_kapso.service import locale_for_language

    assert locale_for_language(language) == locale


@pytest.mark.asyncio
async def test_english_template_maps_under_en_and_reaches_whatsapp(
    db_session, test_clinic, test_patient, client, auth_headers, monkeypatch
):
    clinic = await db_session.get(Clinic, test_clinic.id)
    clinic.settings = {**(clinic.settings or {}), "communication_language": "en"}
    await db_session.commit()
    await _setup(db_session, test_clinic.id, monkeypatch, [_tpl("appt_reminder_en", "en_US")])

    r = await client.post(SYNC, headers=auth_headers)
    assert r.status_code == 200, r.text

    # The body KapsoSettingsPage.vue posts: the picked template's own language.
    r = await client.post(
        MAP,
        headers=auth_headers,
        json={
            "notification_type": "appointment_reminder",
            "template_name": "appt_reminder_en",
            "template_language": "en_US",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "notification_type": "appointment_reminder",
        "template_name": "appt_reminder_en",
        "template_language": "en_US",
        "locale": "en",
        "status": "approved",
    }
    assert await _whatsapp_rows(db_session, test_clinic.id) == [
        ("appointment_reminder", "en", "appt_reminder_en", "approved")
    ]

    db_session.add(
        NotificationPreference(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            whatsapp_enabled=True,
            whatsapp_opt_in_at=datetime.now(UTC),
            preferred_locale="en",
        )
    )
    await db_session.commit()
    channel_registry.register(KapsoAdapter())
    try:
        msg = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            "appointment_reminder",
            context={"patient_name": "Test Patient"},
            patient_id=test_patient.id,
            channels=["whatsapp"],
            force_send=True,
        )
    finally:
        channel_registry.unregister("whatsapp_kapso")
    assert msg.channel == "whatsapp", (msg.status, msg.error_message)

    # Meta needs the template's own code, not the DentalPin locale.
    sent = {}

    async def fake_send(api_key, pnid, payload):
        sent["payload"] = payload
        return {"messages": [{"id": "wamid.kml"}]}

    monkeypatch.setattr(kclient, "send_message", fake_send)
    await KapsoAdapter().send(
        db_session,
        OutboundMessage(
            channel=Channel.WHATSAPP,
            to_address="+34600111222",
            clinic_id=test_clinic.id,
            template_key="appointment_reminder",
            locale="en",
            context={"patient_name": "Ana"},
            message_kind="template",
            provider_template_name="appt_reminder_en",
        ),
    )
    assert sent["payload"]["template"]["language"] == {"code": "en_US"}


@pytest.mark.asyncio
async def test_locale_that_template_does_not_serve_is_refused(
    db_session, test_clinic, client, auth_headers, monkeypatch
):
    """The old page body (``locale: 'es'`` for an English template) no longer
    stores a dead ``es`` + ``pending`` row reported as mapped."""
    await _setup(db_session, test_clinic.id, monkeypatch, [_tpl("appt_reminder_en", "en")])
    await client.post(SYNC, headers=auth_headers)

    r = await client.post(
        MAP,
        headers=auth_headers,
        json={
            "notification_type": "appointment_reminder",
            "locale": "es",
            "template_name": "appt_reminder_en",
        },
    )
    assert r.status_code == 404, r.text
    r = await client.post(
        MAP,
        headers=auth_headers,
        json={"notification_type": "appointment_reminder", "template_name": "never_synced"},
    )
    assert r.status_code == 404, r.text
    assert await _whatsapp_rows(db_session, test_clinic.id) == []


@pytest.mark.asyncio
async def test_name_in_several_languages_needs_the_language(
    db_session, test_clinic, client, auth_headers, monkeypatch
):
    await _setup(
        db_session,
        test_clinic.id,
        monkeypatch,
        [_tpl("reminder", "es"), _tpl("reminder", "pt_BR")],
    )
    await client.post(SYNC, headers=auth_headers)

    body = {"notification_type": "appointment_reminder", "template_name": "reminder"}
    r = await client.post(MAP, headers=auth_headers, json=body)
    assert r.status_code == 422, r.text

    # An API caller's locale still narrows it.
    r = await client.post(MAP, headers=auth_headers, json={**body, "locale": "pt-BR"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["template_language"] == "pt_BR"
    assert await _whatsapp_rows(db_session, test_clinic.id) == [
        ("appointment_reminder", "pt-BR", "reminder", "approved")
    ]


@pytest.mark.asyncio
async def test_provider_language_falls_back_to_locale(db_session, test_clinic):
    """No synced row (e.g. a mapping made before sync data existed): the
    adapter keeps sending the locale, as before."""
    assert await KapsoService.provider_language(db_session, test_clinic.id, "nope", "es") == "es"


@pytest.mark.asyncio
async def test_adapter_sends_the_synced_template_language(db_session, test_clinic, monkeypatch):
    """A mapping under ``pt-BR`` is sent with Meta's ``pt_BR`` code, not the locale."""
    from app.modules.whatsapp_kapso.models import WhatsappKapsoTemplate

    await _setup(db_session, test_clinic.id, monkeypatch, [])
    db_session.add(
        WhatsappKapsoTemplate(
            clinic_id=test_clinic.id, name="lembrete", language="pt_BR", status="approved"
        )
    )
    await db_session.commit()
    sent = {}

    async def fake_send(api_key, pnid, payload):
        sent["payload"] = payload
        return {"messages": [{"id": "wamid.pt"}]}

    monkeypatch.setattr(kclient, "send_message", fake_send)
    await KapsoAdapter().send(
        db_session,
        OutboundMessage(
            channel=Channel.WHATSAPP,
            to_address="+5511999990000",
            clinic_id=test_clinic.id,
            template_key="appointment_reminder",
            locale="pt-BR",
            context={"patient_name": "Ana"},
            message_kind="template",
            provider_template_name="lembrete",
        ),
    )
    assert sent["payload"]["template"]["language"] == {"code": "pt_BR"}
