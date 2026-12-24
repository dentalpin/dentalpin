"""EvolutionWhatsappAdapter unit tests (Evolution HTTP client mocked)."""

import pytest

from app.modules.notifications.channels import Channel, OutboundMessage, SendStatus
from app.modules.whatsapp_evolution import client as evo_client
from app.modules.whatsapp_evolution.adapter import EvolutionWhatsappAdapter
from app.modules.whatsapp_evolution.models import WhatsappEvolutionSettings


@pytest.fixture(autouse=True)
def evolution_env(monkeypatch):
    monkeypatch.setenv("EVOLUTION_API_URL", "https://evolution.example.com")
    monkeypatch.setenv("EVOLUTION_API_KEY", "global-key")


async def _settings(db, clinic_id, *, active=True):
    s = WhatsappEvolutionSettings(
        clinic_id=clinic_id,
        instance_name=f"dentalpin-{str(clinic_id)[:8]}",
        webhook_token="t" * 43,
        is_active=active,
    )
    db.add(s)
    await db.commit()
    return s


def _msg(clinic_id, **kw):
    base = dict(
        channel=Channel.WHATSAPP,
        to_address="+34600111222",
        clinic_id=clinic_id,
        template_key="appointment_reminder",
        locale="es",
        context={"patient_name": "Ana"},
        to_name="Ana",
        message_kind="template",
        body_text="Hola {{ patient_name }}",
    )
    base.update(kw)
    return OutboundMessage(**base)


@pytest.mark.asyncio
async def test_send_posts_rendered_text_and_returns_message_id(
    db_session, test_clinic, monkeypatch
):
    settings = await _settings(db_session, test_clinic.id)
    captured = {}

    async def fake_request(method, path, json=None, params=None):
        captured.update(method=method, path=path, json=json)
        return {"key": {"id": "3EB0ABC"}}

    monkeypatch.setattr(evo_client, "request", fake_request)
    res = await EvolutionWhatsappAdapter().send(db_session, _msg(test_clinic.id))

    assert res.status == SendStatus.SENT
    assert res.provider == "whatsapp_evolution"
    assert res.provider_message_id == "3EB0ABC"
    assert res.body_text == "Hola Ana"
    assert captured["method"] == "POST"
    assert captured["path"] == f"/message/sendText/{settings.instance_name}"
    assert captured["json"]["number"] == "34600111222"
    assert captured["json"]["text"] == "Hola Ana"
    assert settings.last_delivery_at is not None
    assert settings.last_error is None


@pytest.mark.asyncio
async def test_literal_body_is_not_rendered(db_session, test_clinic, monkeypatch):
    await _settings(db_session, test_clinic.id)
    captured = {}

    async def fake_request(method, path, json=None, params=None):
        captured.update(json=json)
        return {"key": {"id": "x"}}

    monkeypatch.setattr(evo_client, "request", fake_request)
    msg = _msg(
        test_clinic.id, body_text="Keep {{ this }} as typed", metadata={"literal_body": True}
    )
    res = await EvolutionWhatsappAdapter().send(db_session, msg)
    assert res.status == SendStatus.SENT
    assert captured["json"]["text"] == "Keep {{ this }} as typed"


@pytest.mark.asyncio
async def test_empty_text_is_skipped_without_calling_evolution(
    db_session, test_clinic, monkeypatch
):
    await _settings(db_session, test_clinic.id)

    async def boom(*args, **kwargs):
        raise AssertionError("Evolution must not be called")

    monkeypatch.setattr(evo_client, "request", boom)
    res = await EvolutionWhatsappAdapter().send(db_session, _msg(test_clinic.id, body_text=""))
    assert res.status == SendStatus.SKIPPED
    assert res.error_message == "no_whatsapp_text"


@pytest.mark.asyncio
async def test_invalid_template_is_skipped(db_session, test_clinic, monkeypatch):
    await _settings(db_session, test_clinic.id)
    res = await EvolutionWhatsappAdapter().send(
        db_session, _msg(test_clinic.id, body_text="{% if %}")
    )
    assert res.status == SendStatus.SKIPPED
    assert res.error_message == "invalid_whatsapp_template"


@pytest.mark.asyncio
async def test_http_error_maps_to_failed_and_records_last_error(
    db_session, test_clinic, monkeypatch
):
    settings = await _settings(db_session, test_clinic.id)

    async def fake_request(method, path, json=None, params=None):
        raise evo_client.EvolutionError("HTTP 500: gateway exploded")

    monkeypatch.setattr(evo_client, "request", fake_request)
    res = await EvolutionWhatsappAdapter().send(db_session, _msg(test_clinic.id))
    assert res.status == SendStatus.FAILED
    assert "500" in res.error_message
    assert "500" in settings.last_error


@pytest.mark.asyncio
async def test_send_without_active_instance_fails(db_session, test_clinic):
    res = await EvolutionWhatsappAdapter().send(db_session, _msg(test_clinic.id))
    assert res.status == SendStatus.FAILED
    assert res.error_message == "whatsapp_evolution not connected"


@pytest.mark.asyncio
async def test_supports_requires_server_and_connected_instance(
    db_session, test_clinic, monkeypatch
):
    adapter = EvolutionWhatsappAdapter()
    assert not await adapter.supports(db_session, test_clinic.id)
    settings = await _settings(db_session, test_clinic.id, active=False)
    assert not await adapter.supports(db_session, test_clinic.id)
    settings.is_active = True
    await db_session.commit()
    assert await adapter.supports(db_session, test_clinic.id)

    monkeypatch.delenv("EVOLUTION_API_URL")
    assert not await adapter.supports(db_session, test_clinic.id)


@pytest.mark.asyncio
async def test_normalize_recipient_uses_clinic_country(db_session, test_clinic):
    adapter = EvolutionWhatsappAdapter()
    # No country configured: only international numbers parse.
    assert await adapter.normalize_recipient(db_session, test_clinic.id, "600 11 12 22") is None
    assert (
        await adapter.normalize_recipient(db_session, test_clinic.id, "+34 600 11 12 22")
        == "+34600111222"
    )

    test_clinic.settings = {**(test_clinic.settings or {}), "country": "es"}
    await db_session.commit()
    assert (
        await adapter.normalize_recipient(db_session, test_clinic.id, "600 11 12 22")
        == "+34600111222"
    )
    assert await adapter.normalize_recipient(db_session, test_clinic.id, "123") is None


def test_adapter_declares_free_session_window():
    adapter = EvolutionWhatsappAdapter()
    assert adapter.session_window_free is True
    assert adapter.requires_provider_template is False
    assert adapter.requires_whatsapp_opt_in is False
