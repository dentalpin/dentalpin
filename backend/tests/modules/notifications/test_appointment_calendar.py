"""Patient calendars (#1724): exercise the real renderer and MIME builder, never SMTP."""

from datetime import UTC, datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from app.core.auth.models import Clinic
from app.core.email.providers.base import EmailResult, EmailStatus
from app.core.email.providers.smtp import SMTPProvider
from app.core.email.service import TEMPLATES_DIR, email_service
from app.modules.agenda.ics import build_appointment_ics, build_patient_calendar
from app.modules.notifications.channels import Channel, EmailAdapter, OutboundMessage
from app.modules.notifications.service import NotificationService
from app.modules.notifications.template_editor import TemplateCopy, TemplateEditor
from app.modules.notifications.template_variables import available_fields, example_context
from tests.test_appointment_transitions import _mkapt, _mkworld

KEYS = ("appointment_confirmation", "appointment_reminder")
CANCEL = "appointment_cancelled"


def _property(text, name):
    return next(
        line.split(":", 1)[1]
        for line in text.replace("\r\n ", "").split("\r\n")
        if line.startswith(name + ":")
    )


def test_private_event_allowlist_and_revision():
    start = datetime(2027, 7, 2, 11, 0, tzinfo=timezone(timedelta(hours=2)))
    visit = SimpleNamespace(
        id=uuid4(),
        start_time=start,
        end_time=start + timedelta(minutes=47),
        created_at=start - timedelta(days=45),
        updated_at=start - timedelta(days=3),
        status="confirmed",
        treatment_type="PRIVATE-TREATMENT",
        notes="PRIVATE-NOTE",
        patient=SimpleNamespace(first_name="PRIVATE-PATIENT", last_name="Test"),
        professional=SimpleNamespace(first_name="PRIVATE-STAFF", last_name="Test"),
        cabinet="PRIVATE-ROOM",
    )
    clinic = SimpleNamespace(
        id=uuid4(),
        name="Clínica & " + "É" * 50,
        address={"street": "Calle 1, 2; 3\r\nPlanta 4", "city": "Ciudad"},
        phone="+34 900 000 000",
    )
    staff = build_appointment_ics(visit, clinic)
    event = build_patient_calendar(visit, clinic, "es")
    assert event.filename == "appointment.ics" and event.method == "PUBLISH"
    assert all(len(line.encode()) <= 75 for line in staff.split("\r\n"))
    assert "\r\n " in staff
    assert _property(staff, "LOCATION").startswith(clinic.name + r"\, Calle")
    assert "PRIVATE-" in staff
    assert "PRIVATE-" not in event.content
    assert "\n" not in event.content.replace("\r\n", "")
    assert event.content.endswith("END:VCALENDAR\r\n")
    assert all(len(line.encode()) <= 75 for line in event.content.split("\r\n"))
    assert "\r\n " in event.content
    assert _property(event.content, "SUMMARY") == "Cita · " + clinic.name
    assert r"Calle 1\, 2\; 3\nPlanta 4" in _property(event.content, "LOCATION")
    assert _property(event.content, "DTSTART") == "20270702T090000Z"
    assert _property(event.content, "DTEND") == "20270702T094700Z"
    url = urlsplit(event.google_url)
    assert (url.scheme, url.netloc, url.path) == (
        "https",
        "calendar.google.com",
        "/calendar/render",
    )
    assert parse_qs(url.query) == {
        "action": ["TEMPLATE"],
        "text": ["Cita · " + clinic.name],
        "dates": ["20270702T090000Z/20270702T094700Z"],
        "location": [clinic.name + ", Calle 1, 2; 3\r\nPlanta 4, Ciudad"],
        "details": [clinic.name + "\nCalle 1, 2; 3\r\nPlanta 4\nCiudad\n+34 900 000 000"],
    }
    description = _property(event.content, "DESCRIPTION")
    assert description.endswith(r"Ciudad\n+34 900 000 000")
    assert "PRIVATE-" not in description
    visit.start_time -= timedelta(days=1)
    visit.end_time -= timedelta(days=1)
    visit.updated_at += timedelta(minutes=1)
    moved = build_patient_calendar(visit, clinic, "pt-BR")
    assert moved.filename == "appointment.ics"
    visit.status = "cancelled"
    cancelled = build_patient_calendar(visit, clinic, "en")
    assert cancelled.google_url is None
    assert "METHOD:CANCEL\r\n" in cancelled.content
    assert "STATUS:CANCELLED\r\n" in cancelled.content
    versions = [event, moved, cancelled]
    assert {_property(v.content, "UID") for v in versions} == {_property(staff, "UID")}
    organizer = _property(event.content, f'ORGANIZER;CN="{clinic.name}"')
    assert organizer.startswith("urn:uuid:") and str(clinic.id) not in organizer
    assert {_property(v.content, f'ORGANIZER;CN="{clinic.name}"') for v in versions} == {organizer}
    assert all("ATTENDEE" not in v.content for v in versions)
    first, second, third = [int(_property(v.content, "SEQUENCE")) for v in versions]
    assert first < second < third


def test_all_bundled_locales_include_google_only_when_available():
    now = datetime(2027, 1, 1, tzinfo=UTC)
    visit = SimpleNamespace(
        id=uuid4(),
        status="scheduled",
        start_time=now,
        end_time=now + timedelta(minutes=30),
        created_at=now,
        updated_at=now,
    )
    clinic = SimpleNamespace(id=uuid4(), name="Test clinic", address={})
    for path in TEMPLATES_DIR.glob("*/appointment_*.html"):
        if path.stem not in KEYS:
            continue
        locale = path.parent.name
        assert build_patient_calendar(visit, clinic, locale).filename == "appointment.ics"
        editor = TemplateEditor(None, None, path.stem, locale, Channel.EMAIL)
        full = editor._render_copy(TemplateCopy())
        minimal = editor._render_copy(TemplateCopy(), minimal=True)
        assert "https://calendar.google.com/calendar/render?" in full.body_html
        assert ".ics" in full.body_html
        assert "calendar.google.com" not in minimal.body_html
        assert ".ics" not in minimal.body_html


@pytest.mark.asyncio
async def test_calendar_editor_and_attachment_delivery(db_session, monkeypatch):
    db = db_session
    world = await _mkworld(db)
    clinic_id = world["clinic_id"]
    visit = await _mkapt(db, world, start=datetime.now(UTC) + timedelta(days=7))
    clinic = await db.get(Clinic, clinic_id)
    for key in KEYS:
        editor = TemplateEditor(db, clinic, key, "es", Channel.EMAIL)
        variables = (await editor.selection()).variables
        assert any(v.key == "calendar_google_url" and v.optional for v in variables)
        assert "calendar_google_url" not in available_fields(key, Channel.WHATSAPP)
        copy = TemplateCopy(body_html="<p>{{ calendar_google_url | default('') }}</p>")
        assert "calendar.google.com" in editor._render_copy(copy).body_html
        assert "calendar.google.com" not in editor._render_copy(copy, minimal=True).body_html
    assert "calendar_google_url" not in available_fields(CANCEL, Channel.EMAIL)

    messages = []

    async def capture(message, **kwargs):
        messages.append(message)
        return EmailResult(status=EmailStatus.SUCCESS, provider="test")

    monkeypatch.setattr(email_service, "send", capture)

    async def deliver(key, patient=world["patient_id"], tenant=clinic_id):
        context = example_context(key, "es", clinic)
        context.update(appointment_id=str(visit.id), calendar_google_url="https://spoof.invalid")
        msg = OutboundMessage(
            channel=Channel.EMAIL,
            clinic_id=tenant,
            patient_id=patient,
            template_key=key,
            to_address="test@example.invalid",
            context=context,
        )
        assert (await EmailAdapter().send(db, msg)).is_sent
        assert "spoof.invalid" not in messages[-1].body_html
        return messages[-1]

    for key in (*KEYS, CANCEL):
        off = await deliver(key)
        assert not off.attachments and "calendar.google.com" not in off.body_html
    await NotificationService.update_clinic_settings(
        db, clinic_id, {"settings": {"appointment_calendar": {"enabled": True}}}
    )
    assert not (await deliver(KEYS[0], patient=uuid4())).attachments
    assert not (await deliver(KEYS[0], tenant=uuid4())).attachments
    versions = []
    for key in (*KEYS, CANCEL):
        if key == CANCEL:
            visit.status = "cancelled"
            await db.commit()
        message = await deliver(key)
        assert ("calendar.google.com" in message.body_html) == (key != CANCEL)
        mime = SMTPProvider("localhost", 25)._build_message(message)
        parsed = BytesParser(policy=policy.default).parsebytes(mime.as_bytes())
        assert parsed.get_content_type() == "multipart/mixed"
        assert parsed.get_body().get_content_type() == "text/html"
        (attachment,) = parsed.iter_attachments()
        assert attachment.get_content_type() == "text/calendar"
        assert attachment.get_filename() == "appointment.ics"
        assert attachment.get_content_charset() == "utf-8"
        assert attachment.get_param("method") == ("CANCEL" if key == CANCEL else "PUBLISH")
        text = attachment.get_payload(decode=True).decode()
        assert _property(text, "METHOD") == attachment.get_param("method")
        assert _property(text, "UID") == f"{visit.id}@dentalpin.com"
        versions.append(int(_property(text, "SEQUENCE")))
    assert versions[0] == versions[1] < versions[2]
    await NotificationService.update_clinic_settings(
        db, clinic_id, {"settings": {"appointment_calendar": {"enabled": False}}}
    )
    assert not (await deliver(CANCEL)).attachments


@pytest.mark.asyncio
async def test_calendar_build_failure_still_sends_email(db_session, monkeypatch, caplog):
    db = db_session
    world = await _mkworld(db)
    clinic_id = world["clinic_id"]
    visit = await _mkapt(db, world, start=datetime.now(UTC) + timedelta(days=7))
    clinic = await db.get(Clinic, clinic_id)
    await NotificationService.update_clinic_settings(
        db, clinic_id, {"settings": {"appointment_calendar": {"enabled": True}}}
    )
    # A legacy JSON address that is not an object fails during calendar construction.
    clinic.address = "Synthetic legacy address"
    await db.commit()

    messages = []

    async def capture(message, **kwargs):
        messages.append(message)
        return EmailResult(status=EmailStatus.SUCCESS, provider="test")

    monkeypatch.setattr(email_service, "send", capture)
    msg = OutboundMessage(
        channel=Channel.EMAIL,
        clinic_id=clinic_id,
        patient_id=world["patient_id"],
        template_key=KEYS[0],
        to_address="test@example.invalid",
        context={
            **example_context(KEYS[0], "es", clinic),
            "appointment_id": str(visit.id),
            "calendar_google_url": "https://spoof.invalid",
        },
    )

    assert (await EmailAdapter().send(db, msg)).is_sent
    (message,) = messages
    assert not message.attachments
    assert "calendar.google.com" not in message.body_html
    assert "spoof.invalid" not in message.body_html
    assert any(
        record.exc_info and record.exc_info[0] is AttributeError
        for record in caplog.records
        if record.name == "app.modules.notifications.channels.email_adapter"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["prepare_calendar", "prepare_manage_links"])
async def test_calendar_or_links_database_error_still_sends_email(db_session, monkeypatch, step):
    """A failing statement while preparing the calendar or links must not abort the email."""
    from sqlalchemy import text

    from app.modules.notifications import appointment_calendar, manage_links

    db = db_session
    world = await _mkworld(db)
    clinic = await db.get(Clinic, world["clinic_id"])

    async def failing_prepare(session, *args, **kwargs):
        await session.execute(text("select * from table_that_does_not_exist"))

    owner = appointment_calendar if step == "prepare_calendar" else manage_links
    monkeypatch.setattr(owner, step, failing_prepare)
    messages = []

    async def capture(message, **kwargs):
        messages.append(message)
        return EmailResult(status=EmailStatus.SUCCESS, provider="test")

    monkeypatch.setattr(email_service, "send", capture)
    msg = OutboundMessage(
        channel=Channel.EMAIL,
        clinic_id=world["clinic_id"],
        patient_id=world["patient_id"],
        template_key=KEYS[0],
        to_address="test@example.invalid",
        context=example_context(KEYS[0], "es", clinic),
    )

    assert (await EmailAdapter().send(db, msg)).is_sent
    (message,) = messages
    assert not message.attachments


def test_organizer_name_is_a_quoted_parameter():
    clinic = SimpleNamespace(
        id=uuid4(), name='Dental "Sur"; Norte:\nCentro', address={}, timezone="Europe/Madrid"
    )
    now = datetime(2027, 1, 1, tzinfo=UTC)
    visit = SimpleNamespace(
        id=uuid4(),
        status="scheduled",
        start_time=now,
        end_time=now + timedelta(minutes=30),
        created_at=now,
        updated_at=now,
    )
    content = build_patient_calendar(visit, clinic, "es").content
    line = next(x for x in content.split("\r\n") if x.startswith("ORGANIZER"))
    assert line.startswith("ORGANIZER;CN=\"Dental 'Sur'; Norte: Centro\":urn:uuid:")
