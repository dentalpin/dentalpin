"""Public request receipt, using the real outbox and a fake email sink."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from booking_helpers import appointment, configure, dispatch, professional, proof_for, tomorrow_at
from pydantic import ValidationError
from sqlalchemy import inspect, select, text

from app.modules.notifications.channels import Channel
from app.modules.notifications.models import CommunicationMessage
from app.modules.notifications.template_editor import TemplateEditor, TemplatePreviewRequest
from app.modules.online_booking import service
from app.modules.online_booking.migrations.versions import ob_0010_email_confirmation as migration
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.schemas import SettingsInput
from tests.modules._roundtrip_depends import _script_directory


def payload(clinic_id, language="es"):
    return {
        "start_time": tomorrow_at(14).isoformat(),
        "contact_name": "Synthetic",
        "contact_email": "receipt@example.com",
        "contact_phone": "+34600123456",
        "reason": "checkup",
        "language": language,
        "altcha": proof_for(clinic_id),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("require_confirmation", [False, True], ids=["direct", "token"])
async def test_skipped_request_email(
    client, db_session, test_clinic, open_hours, delivery, monkeypatch, caplog, require_confirmation
):
    monkeypatch.setattr(service.settings, "ALLOWED_ORIGINS", "https://staff.example.org")
    test_clinic.phone = "+1 202 555 0100"
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    config.require_email_confirmation = require_confirmation
    config.staff_emails = ["desk@example.org"]
    await db_session.commit()
    enqueue = service.NotificationGateway.enqueue

    async def skip_requester(db, clinic_id, notification_type, **kwargs):
        if notification_type == "booking_staff_alert":
            return await enqueue(db, clinic_id, notification_type, **kwargs)
        return SimpleNamespace(status="skipped")

    monkeypatch.setattr(service.NotificationGateway, "enqueue", skip_requester)
    response = await client.post(
        f"/api/v1/online_booking/public/{config.clinic_id}/requests",
        json=payload(config.clinic_id),
    )
    if require_confirmation:
        assert response.status_code == 503
        assert await db_session.scalar(select(CommunicationMessage)) is None
        # The test client shares a session. Mirror get_db's rollback on HTTP errors.
        await db_session.rollback()
        assert await db_session.scalar(select(BookingRequest)) is None
        return

    assert response.status_code == 201, response.text
    assert response.json()["data"]["clinic_phone"] == test_clinic.phone
    await db_session.commit()
    item = (await db_session.scalars(select(BookingRequest))).one()
    assert item.status == "confirmed" and item.token_hash is None
    assert "Booking receipt skipped" in caplog.text
    alert = (await db_session.scalars(select(CommunicationMessage))).one()
    assert alert.template_key == "booking_staff_alert" and alert.status == "queued"


@pytest.mark.asyncio
async def test_confirmation_settings_round_trip(client, auth_headers, test_clinic):
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    url = "/api/v1/online_booking/settings"
    settings = {"require_email_confirmation": False, "confirmation_minutes": 1440}
    saved = await client.put(url, headers=headers, json=settings)
    assert saved.status_code == 200, saved.text
    loaded = await client.get(url, headers=headers)
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["data"]["require_email_confirmation"] is False
    assert loaded.json()["data"]["confirmation_minutes"] == 1440


@pytest.mark.asyncio
@pytest.mark.parametrize("language,copy", [("es", "Hemos recibido"), ("en", "We received")])
@pytest.mark.parametrize("phone", ["+1 202 555 0100", None, "   "])
async def test_direct_receipt(
    client, db_session, test_clinic, open_hours, delivery, language, copy, phone
):
    test_clinic.phone = phone
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    config.require_email_confirmation = False
    await db_session.commit()
    response = await client.post(
        f"/api/v1/online_booking/public/{config.clinic_id}/requests",
        json=payload(config.clinic_id, language),
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["status"] == "confirmed"
    assert response.json()["data"]["clinic_phone"] == ((phone or "").strip() or None)
    item = (await db_session.scalars(select(BookingRequest))).one()
    assert item.status == "confirmed" and item.token_hash is None and item.appointment_id is None
    queued = (await db_session.scalars(select(CommunicationMessage))).one()
    assert queued.template_key == "booking_received"
    assert "confirm_url" not in queued.context_data
    assert await dispatch(db_session) == 1
    for body in (delivery[0].body_html, delivery[0].body_text):
        assert copy in body and "#token=" not in body
        if language == "es":
            assert "Aún no es una cita confirmada." in body
            assert "por correo electrónico para confirmarla o proponerte otra hora." in body
            contact = "Si tienes cualquier duda, llámanos al"
        else:
            assert "Your appointment is not yet confirmed." in body
            assert "email you to confirm your appointment or suggest another time." in body
            contact = "If you have any questions, call us at"
        if phone and phone.strip():
            assert f"{contact} {phone}." in body
        else:
            assert contact not in body
        assert item.contact_phone not in body
        assert queued.context_data["appointment_time"] in body
        assert queued.context_data["appointment_date"] in body


@pytest.mark.asyncio
async def test_direct_request_alerts_staff_and_keeps_inbox_grace(
    client, db_session, test_clinic, open_hours, delivery, monkeypatch
):
    monkeypatch.setattr(service.settings, "ALLOWED_ORIGINS", "https://staff.example.org")
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    config.require_email_confirmation = False
    config.staff_emails = ["desk@example.org"]
    await db_session.commit()
    response = await client.post(
        f"/api/v1/online_booking/public/{config.clinic_id}/requests",
        json=payload(config.clinic_id),
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["status"] == "confirmed"
    queued = await db_session.scalars(select(CommunicationMessage.template_key))
    assert sorted(queued) == ["booking_received", "booking_staff_alert"]

    item = (await db_session.scalars(select(BookingRequest))).one()
    cutoff = item.start_time + service.CONFIRMED_GRACE
    query = select(BookingRequest.id)
    assert await db_session.scalar(query.where(service.live_hold(item.start_time))) is None
    before = cutoff - timedelta(seconds=1)
    assert await db_session.scalar(query.where(service.inbox_pending(before))) == item.id
    assert await db_session.scalar(query.where(service.inbox_pending(cutoff))) is None
    assert await db_session.scalar(query.where(service.confirmed_is_expired(cutoff))) == item.id


@pytest.mark.asyncio
async def test_slot_taken_while_waiting_for_lock(
    client, db_session, test_clinic, open_hours, delivery, monkeypatch
):
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    config.require_email_confirmation = False
    await db_session.commit()
    lock = service.lock_clinic
    occupied = False

    async def occupy(db, clinic_id):
        nonlocal occupied
        await lock(db, clinic_id)
        if not occupied:
            db.add(appointment(clinic_id, user.id, tomorrow_at(14)))
            await db.flush()
            occupied = True

    monkeypatch.setattr(service, "lock_clinic", occupy)
    response = await client.post(
        f"/api/v1/online_booking/public/{config.clinic_id}/requests",
        json=payload(config.clinic_id),
    )
    assert occupied and response.status_code == 409, response.text
    assert await db_session.scalar(select(BookingRequest)) is None
    assert await db_session.scalar(select(CommunicationMessage)) is None


def test_settings_defaults_and_bounds():
    assert SettingsInput().require_email_confirmation
    assert SettingsInput().confirmation_minutes == 10
    for minutes in (9, 1441):
        with pytest.raises(ValidationError):
            SettingsInput(confirmation_minutes=minutes)


def test_confirmation_migration_follows_manage_links_on_one_booking_branch():
    scripts = _script_directory()
    # @head must resolve unambiguously, including after later migrations land.
    head = scripts.get_revision("online_booking@head")
    assert head is not None
    assert migration.down_revision == "ob_0009"
    assert migration.revision in {
        rev.revision for rev in scripts.iterate_revisions(head.revision, "ob_0009")
    }


def roundtrip(conn):
    sql = text(
        "SELECT locale, body_html, body_text FROM notification_templates "
        "WHERE template_key = 'booking_confirmation' ORDER BY locale"
    )
    count = text(
        "SELECT count(*) FROM notification_templates WHERE template_key = 'booking_received'"
    )
    before = conn.execute(sql).all()
    assert before
    with Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
        assert conn.scalar(count) == 0
        columns = {c["name"] for c in inspect(conn).get_columns("online_booking_settings")}
        assert {"require_email_confirmation", "confirmation_minutes"}.isdisjoint(columns)
        migration.upgrade()
        assert conn.scalar(count) == 12
        assert conn.execute(sql).all() != before
        migration.downgrade()
        assert conn.execute(sql).all() == before
        migration.upgrade()
        assert conn.execute(
            text(
                "SELECT require_email_confirmation, confirmation_minutes FROM online_booking_settings"
            )
        ).one() == (True, 10)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language,minutes,window",
    [
        ("es", 30, "30 minutos"),
        ("es", 1440, "24 horas"),
        ("en", 60, "1 hour"),
        ("en", 90, "90 minutes"),
        ("en", 120, "2 hours"),
    ],
)
async def test_window_and_migration(
    client, db_session, test_clinic, open_hours, delivery, language, minutes, window
):
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    await (await db_session.connection()).run_sync(roundtrip)
    config.confirmation_minutes = minutes
    await db_session.commit()
    url = f"/api/v1/online_booking/public/{config.clinic_id}"
    before = datetime.now(UTC)
    response = await client.post(f"{url}/requests", json=payload(config.clinic_id, language))
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert result["status"] == "pending_confirmation" and result["confirmation_minutes"] == minutes
    item = (await db_session.scalars(select(BookingRequest))).one()
    assert item.token_hash
    queued = (await db_session.scalars(select(CommunicationMessage))).one()
    assert queued.context_data["expires_minutes"] == minutes
    assert result["confirmation_hours"] == queued.context_data["expires_hours"]
    assert result["confirmation_hours"] == {60: 1, 120: 2, 1440: 24}.get(minutes)
    assert before <= item.confirmation_deadline - timedelta(minutes=minutes) <= datetime.now(UTC)
    assert await dispatch(db_session) == 1
    assert window in delivery[0].body_html and window in delivery[0].body_text
    token = delivery[0].body_text.split("#token=")[1].split()[0]
    assert (await client.post(f"{url}/confirm", json={"token": token})).status_code == 200
    assert (await client.post(f"{url}/confirm", json={"token": token})).status_code == 410


@pytest.mark.asyncio
async def test_receipt_editor(db_session, test_clinic, email_templates):
    for locale, subject in [("es", "Solicitud recibida"), ("en", "Request received")]:
        editor = TemplateEditor(db_session, test_clinic, "booking_received", locale, Channel.EMAIL)
        selection = await editor.selection()
        assert selection.current.subject.startswith(subject)
        assert "confirm_url" not in {v.key for v in selection.variables}
        assert any(v.key == "clinic_phone" and v.optional for v in selection.variables)
        selection.current.subject = "Updated"
        await editor.save(selection.current)
        preview = await editor.preview(TemplatePreviewRequest())
        assert preview.subject == "Updated"
        assert "#token=" not in preview.body_html
