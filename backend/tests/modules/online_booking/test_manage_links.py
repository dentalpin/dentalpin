"""Patient cancel / change links in appointment emails (#1727). Synthetic data only."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from booking_helpers import appointment, configure, professional, tomorrow_at
from jose import jwt
from sqlalchemy import func, select, update

from app.core.auth.models import Clinic
from app.modules.agenda import ics
from app.modules.agenda.models import Appointment, AppointmentStatusEvent
from app.modules.agenda.service import AppointmentService
from app.modules.notifications.appointment_calendar import prepare_calendar
from app.modules.notifications.manage_links import prepare_manage_links
from app.modules.notifications.service import NotificationService
from app.modules.online_booking import manage
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.service import BookingService
from app.modules.patients.models import Patient
from tests._compose import REPO_ROOT, backend_block

META_KEYS = {
    "clinic_name",
    "clinic_phone",
    "start_time",
    "end_time",
    "timezone",
    "status",
    "can_cancel",
    "can_change",
    "reason",
    "slot_minutes",
    "calendar",
}


async def setup(db, clinic, patient, *, enabled=True, hours=24, days=3):
    """A configured clinic and a patient with one future appointment."""
    pro = await professional(db, clinic.id)
    config = await configure(db, clinic.id, pro.id)
    config.manage_links_enabled = enabled
    config.manage_min_notice_hours = hours
    visit = appointment(clinic.id, pro.id, tomorrow_at(10) + timedelta(days=days - 1))
    visit.patient_id = patient.id
    db.add(visit)
    await db.commit()
    return pro, config, visit


def token_for(visit) -> str:
    token = manage.mint(visit.clinic_id, visit.id, visit.start_time)
    assert token
    return token


def url(clinic, path: str) -> str:
    return f"/api/v1/online_booking/public/{clinic.id}/appointment/{path}"


def test_token_is_bound_to_clinic_appointment_and_version():
    clinic, visit = uuid4(), uuid4()
    start = tomorrow_at(10)
    token = manage.mint(clinic, visit, start)
    assert manage.verify(token, clinic) == (visit, manage.appointment_version(start))
    with pytest.raises(manage.ManageLinkError):
        manage.verify(token, uuid4())
    with pytest.raises(manage.ManageLinkError):
        manage.verify(token[:-3] + "abc", clinic)
    with pytest.raises(manage.ManageLinkError):
        manage.verify("not-a-token", clinic)
    assert manage.mint(clinic, visit, start - timedelta(days=3)) is None
    assert manage.appointment_version(start) != manage.appointment_version(
        start + timedelta(minutes=30)
    )


def test_token_without_aud_is_rejected():
    clinic, visit = uuid4(), uuid4()
    start = tomorrow_at(10)
    key = manage._secret()
    assert key is not None
    token_without_aud = jwt.encode(
        {
            "c": str(clinic),
            "a": str(visit),
            "v": manage.appointment_version(start),
            "exp": int(start.astimezone(UTC).timestamp()),
        },
        key,
        algorithm=manage.ALGORITHM,
    )
    with pytest.raises(manage.ManageLinkError):
        manage.verify(token_without_aud, clinic)


def test_url_keeps_the_token_in_the_fragment_only():
    clinic = uuid4()
    link = manage.build_url("https://clinic.example/p/booking/xyz?a=1", clinic, "tok.en", "cancel")
    assert link == f"https://clinic.example/p/booking/manage/{clinic}#t=tok.en&i=cancel"
    assert "?" not in link.split("#")[0]


@pytest.mark.asyncio
async def test_off_by_default_everywhere(client, db_session, test_clinic, test_patient):
    _, _, visit = await setup(db_session, test_clinic, test_patient, enabled=False)
    assert await BookingService.appointment_links(db_session, visit) == {}
    token = token_for(visit)
    for path in ("meta", "cancel"):
        response = await client.post(url(test_clinic, path), json={"token": token})
        assert response.status_code == 404
    context = {"appointment_id": str(visit.id), "appointment_cancel_url": "https://evil.example"}
    await prepare_manage_links(
        db_session, test_clinic.id, test_patient.id, "appointment_confirmation", context
    )
    assert "appointment_cancel_url" not in context


@pytest.mark.asyncio
async def test_links_are_built_for_patient_emails_only(
    db_session, test_clinic, test_patient, monkeypatch
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    links = await BookingService.appointment_links(db_session, visit)
    assert set(links) == {"appointment_cancel_url", "appointment_change_url"}
    assert links["appointment_cancel_url"].endswith("&i=cancel")
    assert links["appointment_change_url"].endswith("&i=change")
    assert "gestion" not in "".join(links.values())
    context = {"appointment_id": str(visit.id), "appointment_cancel_url": "https://evil.example"}
    await prepare_manage_links(
        db_session, test_clinic.id, test_patient.id, "appointment_reminder", context
    )
    assert context["appointment_cancel_url"].startswith("https://example.invalid/p/booking/manage/")
    other = {"appointment_id": str(visit.id)}
    await prepare_manage_links(
        db_session, test_clinic.id, test_patient.id, "appointment_cancelled", other
    )
    assert not set(other) & set(links)
    wrong_patient = {"appointment_id": str(visit.id)}
    await prepare_manage_links(
        db_session, test_clinic.id, uuid4(), "appointment_reminder", wrong_patient
    )
    assert "appointment_cancel_url" not in wrong_patient
    # Inside the notice window the buttons would be useless: no link.
    visit.start_time = visit.start_time.replace() - timedelta(days=3) + timedelta(hours=2)
    visit.end_time = visit.start_time + timedelta(minutes=30)
    assert await BookingService.appointment_links(db_session, visit) == {}
    monkeypatch.setattr("app.config.settings.ENVIRONMENT", "production")
    monkeypatch.setattr("app.config.settings.APPOINTMENT_LINK_SECRET_KEY", "")
    assert manage.mint(test_clinic.id, visit.id, tomorrow_at(10)) is None


async def enable_calendar(db, clinic):
    await NotificationService.update_clinic_settings(
        db, clinic.id, {"settings": {"appointment_calendar": {"enabled": True}}}
    )


@pytest.mark.asyncio
async def test_meta_shows_no_clinical_or_personal_data(
    client, db_session, test_clinic, test_patient
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    await enable_calendar(db_session, test_clinic)
    visit.treatment_type = "implant"
    visit.notes = "Synthetic secret note"
    test_patient.first_name = "Zelda"
    test_patient.last_name = "Quillfeather"
    await db_session.commit()
    response = await client.post(url(test_clinic, "meta"), json={"token": token_for(visit)})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == META_KEYS
    assert set(data["calendar"]) == {"content", "google_url"}
    text = response.text
    for forbidden in (
        "implant",
        "secret",
        "Zelda",
        "Quillfeather",
        test_patient.email,
        str(test_patient.id),
        str(visit.professional_id),
        "Professional",
    ):
        assert forbidden not in text
    assert data["status"] == "open" and data["can_cancel"] and data["can_change"]


@pytest.mark.asyncio
async def test_invalid_expired_stale_and_cross_clinic_tokens_are_alike(
    client, db_session, test_clinic, test_patient
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    good = token_for(visit)
    bad = [
        good[:-4] + "AAAA",
        "x" * 40,
        manage.mint(uuid4(), visit.id, visit.start_time),
    ]
    for token in bad:
        response = await client.post(url(test_clinic, "meta"), json={"token": token})
        assert response.status_code == 410
    visit.start_time += timedelta(hours=1)  # moved after the email went out
    visit.end_time += timedelta(hours=1)
    await db_session.commit()
    assert (await client.post(url(test_clinic, "meta"), json={"token": good})).status_code == 410


@pytest.mark.asyncio
async def test_cancel_needs_the_button_runs_once_and_respects_the_notice(
    client, db_session, test_clinic, test_patient, delivery
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)
    # Opening the link (meta) never changes anything.
    await client.post(url(test_clinic, "meta"), json={"token": token})
    assert (await db_session.get(Appointment, visit.id)).status == "scheduled"
    response = await client.post(url(test_clinic, "cancel"), json={"token": token})
    assert response.status_code == 200, response.text
    await db_session.refresh(visit)
    assert visit.status == "cancelled"
    event = await db_session.scalar(
        select(AppointmentStatusEvent).where(
            AppointmentStatusEvent.appointment_id == visit.id,
            AppointmentStatusEvent.to_status == "cancelled",
        )
    )
    assert event.note == manage.NOTE_PATIENT_CANCEL
    assert (await client.post(url(test_clinic, "cancel"), json={"token": token})).status_code == 410


@pytest.mark.asyncio
async def test_cancel_is_refused_inside_the_notice_window(
    client, db_session, test_clinic, test_patient
):
    # Two calendar days ahead is within 72 hours even before the slot time.
    _, _, visit = await setup(db_session, test_clinic, test_patient, hours=72, days=2)
    token = token_for(visit)
    meta = (await client.post(url(test_clinic, "meta"), json={"token": token})).json()["data"]
    assert meta["status"] == "late" and not meta["can_cancel"] and not meta["can_change"]
    response = await client.post(url(test_clinic, "cancel"), json={"token": token})
    assert response.status_code == 409
    await db_session.refresh(visit)
    assert visit.status == "scheduled"


@pytest.mark.asyncio
async def test_change_keeps_the_old_visit_until_reception_accepts(
    client, db_session, auth_headers, test_clinic, test_patient, open_hours
):
    pro, _, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)
    new_start = tomorrow_at(15)
    patients_before = await db_session.scalar(select(func.count()).select_from(visit.__class__))
    response = await client.post(
        url(test_clinic, "change"),
        json={"token": token, "start_time": new_start.isoformat(), "language": "es"},
    )
    assert response.status_code == 200, response.text
    request = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    assert request.status == "confirmed" and request.replaces_appointment_id == visit.id
    assert request.patient_id == test_patient.id
    await db_session.refresh(visit)
    assert visit.status == "scheduled"  # untouched
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    listed = await client.get("/api/v1/online_booking/requests", headers=headers)
    row = listed.json()["data"][0]
    assert row["replaces_appointment_id"] == str(visit.id) and row["replaces_start_time"]
    accepted = await client.post(
        f"/api/v1/online_booking/requests/{request.id}/accept",
        headers=headers,
        json={"professional_id": str(pro.id), "duration_minutes": 30},
    )
    assert accepted.status_code == 200, accepted.text
    await db_session.refresh(visit)
    assert visit.status == "cancelled"
    new = await db_session.get(Appointment, accepted.json()["data"]["appointment_id"])
    assert new.patient_id == test_patient.id and new.status in ("scheduled", "confirmed")
    event = await db_session.scalar(
        select(AppointmentStatusEvent).where(
            AppointmentStatusEvent.appointment_id == visit.id,
            AppointmentStatusEvent.to_status == "cancelled",
        )
    )
    assert event.note == manage.NOTE_REPLACED
    assert patients_before is not None


@pytest.mark.asyncio
async def test_change_for_a_patient_archived_meanwhile_is_not_accepted(
    client, db_session, auth_headers, test_clinic, test_patient, open_hours
):
    pro, _, visit = await setup(db_session, test_clinic, test_patient)
    response = await client.post(
        url(test_clinic, "change"),
        json={"token": token_for(visit), "start_time": tomorrow_at(15).isoformat()},
    )
    assert response.status_code == 200, response.text
    request = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    test_patient.status = "archived"
    await db_session.commit()

    accepted = await client.post(
        f"/api/v1/online_booking/requests/{request.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json={"professional_id": str(pro.id), "duration_minutes": 30},
    )

    assert accepted.status_code == 404, accepted.text
    await db_session.refresh(visit)
    assert visit.status == "scheduled"


@pytest.mark.asyncio
async def test_cancel_replaced_rereads_an_appointment_cached_before_a_status_change(
    db_session, test_clinic, test_patient, monkeypatch
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    async with db_session.bind.begin() as writer:
        await writer.execute(
            update(Appointment).where(Appointment.id == visit.id).values(status="cancelled")
        )
    assert visit.status == "scheduled"

    transition = AsyncMock()
    monkeypatch.setattr(
        "app.modules.online_booking.service.AppointmentService.transition", transition
    )
    await BookingService._cancel_replaced(
        db_session,
        SimpleNamespace(clinic_id=test_clinic.id),
        BookingRequest(replaces_appointment_id=visit.id),
        test_patient.id,
    )

    transition.assert_not_awaited()
    assert visit.status == "cancelled"


@pytest.mark.asyncio
async def test_accept_is_atomic_when_the_old_visit_cannot_be_cancelled(
    client, db_session, auth_headers, test_clinic, test_patient, open_hours, monkeypatch
):
    pro, _, visit = await setup(db_session, test_clinic, test_patient)
    await client.post(
        url(test_clinic, "change"),
        json={"token": token_for(visit), "start_time": tomorrow_at(15).isoformat()},
    )
    request = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    request_id, visit_id, patient_id, clinic_id = (
        request.id,
        visit.id,
        test_patient.id,
        test_clinic.id,
    )
    await db_session.commit()

    async def boom(*args, **kwargs):
        raise RuntimeError("second step failed")

    monkeypatch.setattr(BookingService, "_cancel_replaced", boom)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    with pytest.raises((RuntimeError, BaseExceptionGroup)):
        await client.post(
            f"/api/v1/online_booking/requests/{request_id}/accept",
            headers=headers,
            json={"professional_id": str(pro.id), "duration_minutes": 30},
        )
    await db_session.rollback()
    count = await db_session.scalar(
        select(func.count())
        .select_from(Appointment)
        .where(Appointment.clinic_id == clinic_id, Appointment.patient_id == patient_id)
    )
    assert count == 1
    assert (await db_session.get(Appointment, visit_id)).status == "scheduled"
    assert (await db_session.get(BookingRequest, request_id)).status == "confirmed"


@pytest.mark.asyncio
async def test_a_new_change_request_supersedes_the_previous_one(
    client, db_session, test_clinic, test_patient, open_hours
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)
    for hour in (15, 16):
        response = await client.post(
            url(test_clinic, "change"),
            json={"token": token, "start_time": tomorrow_at(hour).isoformat()},
        )
        assert response.status_code == 200, response.text
    statuses = sorted((await db_session.scalars(select(BookingRequest.status))).all())
    assert statuses == ["confirmed", "expired"]


@pytest.mark.asyncio
async def test_change_is_phone_only_for_another_professional_or_taken_slot(
    client, db_session, test_clinic, test_patient, open_hours
):
    pro, config, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)
    taken = tomorrow_at(15)
    other = appointment(test_clinic.id, pro.id, taken)
    db_session.add(other)
    await db_session.commit()
    response = await client.post(
        url(test_clinic, "change"), json={"token": token, "start_time": taken.isoformat()}
    )
    assert response.status_code == 409
    elsewhere = await professional(db_session, test_clinic.id)
    visit.professional_id = elsewhere.id
    await db_session.commit()
    token = token_for(visit)
    meta = (await client.post(url(test_clinic, "meta"), json={"token": token})).json()["data"]
    assert meta["can_cancel"] and not meta["can_change"]
    response = await client.post(
        url(test_clinic, "change"),
        json={"token": token, "start_time": tomorrow_at(16).isoformat()},
    )
    assert response.status_code == 409
    assert await db_session.scalar(select(func.count()).select_from(BookingRequest)) == 0


@pytest.mark.asyncio
async def test_confirming_keeps_link_valid_while_moving_and_cancelling_reject(
    client, db_session, test_clinic, test_patient, open_hours
):
    pro, _, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)

    await AppointmentService.transition(db_session, visit, "confirmed")
    await db_session.commit()

    meta = await client.post(url(test_clinic, "meta"), json={"token": token})
    assert meta.status_code == 200, meta.text
    assert meta.json()["data"]["can_cancel"] is True and meta.json()["data"]["can_change"] is True

    changed = await client.post(
        url(test_clinic, "change"),
        json={"token": token, "start_time": tomorrow_at(15).isoformat(), "language": "es"},
    )
    assert changed.status_code == 200, changed.text

    cancelled = await client.post(url(test_clinic, "cancel"), json={"token": token})
    assert cancelled.status_code == 200, cancelled.text
    await db_session.refresh(visit)
    assert visit.status == "cancelled"

    # Once cancelled, MANAGEABLE rejects the token.
    assert (await client.post(url(test_clinic, "meta"), json={"token": token})).status_code == 410

    # Moving the start time invalidates a previously issued link.
    moved = appointment(test_clinic.id, pro.id, tomorrow_at(11) + timedelta(days=2))
    moved.patient_id = test_patient.id
    db_session.add(moved)
    await db_session.commit()
    moved_token = token_for(moved)
    moved.start_time += timedelta(hours=2)
    moved.end_time += timedelta(hours=2)
    await db_session.commit()
    assert (
        await client.post(url(test_clinic, "meta"), json={"token": moved_token})
    ).status_code == 410


@pytest.mark.asyncio
async def test_default_24h_reminder_omits_links_unless_reminder_leads_notice(
    db_session, test_clinic, test_patient
):
    _, config, visit = await setup(db_session, test_clinic, test_patient, hours=24, days=1)
    # Inside the default 24 h reminder window (20 h ahead) with default 24 h notice: no buttons.
    visit.start_time = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=20)
    visit.end_time = visit.start_time + timedelta(minutes=30)
    await db_session.commit()

    inside_default = {"appointment_id": str(visit.id)}
    await prepare_manage_links(
        db_session, test_clinic.id, test_patient.id, "appointment_reminder", inside_default
    )
    assert "appointment_cancel_url" not in inside_default
    assert "appointment_change_url" not in inside_default

    # When the reminder runs earlier than the minimum notice (e.g. 20 h before with 12 h notice):
    config.manage_min_notice_hours = 12
    await db_session.commit()
    leading_notice = {"appointment_id": str(visit.id)}
    await prepare_manage_links(
        db_session, test_clinic.id, test_patient.id, "appointment_reminder", leading_notice
    )
    assert leading_notice["appointment_cancel_url"].endswith("&i=cancel")
    assert leading_notice["appointment_change_url"].endswith("&i=change")


@pytest.mark.asyncio
async def test_missing_secret_in_production_exposes_boolean_and_answers_410(
    client, db_session, auth_headers, test_clinic, test_patient, monkeypatch
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    token = token_for(visit)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    monkeypatch.setattr("app.config.settings.ENVIRONMENT", "production")
    monkeypatch.setattr("app.config.settings.APPOINTMENT_LINK_SECRET_KEY", "")

    got = await client.get("/api/v1/online_booking/settings", headers=headers)
    assert got.status_code == 200
    data = got.json()["data"]
    assert data["manage_links_signing_configured"] is False

    # Roundtrip PUT tolerates the read-only field and never lets the client spoof it.
    saved = await client.put(
        "/api/v1/online_booking/settings",
        headers=headers,
        json={**data, "manage_links_signing_configured": True},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["manage_links_signing_configured"] is False

    # Without the secret in production, public routes answer 410, not 404.
    for path, body in (
        ("meta", {"token": token}),
        ("cancel", {"token": token}),
        ("change", {"token": token, "start_time": tomorrow_at(15).isoformat()}),
    ):
        resp = await client.post(url(test_clinic, path), json=body)
        assert resp.status_code == 410

    secret = "s" * 32
    monkeypatch.setattr("app.config.settings.APPOINTMENT_LINK_SECRET_KEY", secret)
    ready = await client.get("/api/v1/online_booking/settings", headers=headers)
    assert ready.status_code == 200
    assert ready.json()["data"]["manage_links_signing_configured"] is True
    assert secret not in ready.text


@pytest.mark.asyncio
async def test_accepting_change_for_another_patient_leaves_old_appointment_intact(
    client, db_session, auth_headers, test_clinic, test_patient, open_hours
):
    pro, _, visit = await setup(db_session, test_clinic, test_patient)
    other_patient = Patient(
        id=uuid4(),
        clinic_id=test_clinic.id,
        first_name="Other",
        last_name="Synthetic",
        email="other.synthetic@example.invalid",
    )
    db_session.add(other_patient)
    await db_session.commit()

    response = await client.post(
        url(test_clinic, "change"),
        json={"token": token_for(visit), "start_time": tomorrow_at(15).isoformat()},
    )
    assert response.status_code == 200, response.text
    request = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    assert request is not None

    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    accepted = await client.post(
        f"/api/v1/online_booking/requests/{request.id}/accept",
        headers=headers,
        json={
            "patient_id": str(other_patient.id),
            "professional_id": str(pro.id),
            "duration_minutes": 30,
        },
    )
    assert accepted.status_code == 200, accepted.text
    new_visit = await db_session.get(Appointment, accepted.json()["data"]["appointment_id"])
    assert new_visit is not None and new_visit.patient_id == other_patient.id
    await db_session.refresh(visit)
    assert visit.status == "scheduled"


@pytest.mark.asyncio
async def test_manage_change_locks_clinic_before_resolving_token(
    db_session, test_clinic, test_patient, monkeypatch
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    order: list[str] = []

    async def fake_lock(db, clinic_id):
        order.append("lock_clinic")

    async def fake_target(db, clinic_id, token):
        order.append("_manage_target")
        raise manage.ManageLinkError("stop")

    monkeypatch.setattr("app.modules.online_booking.service.lock_clinic", fake_lock)
    monkeypatch.setattr(BookingService, "_manage_target", staticmethod(fake_target))

    with pytest.raises(manage.ManageLinkError):
        await BookingService.manage_change(
            db_session,
            test_clinic.id,
            SimpleNamespace(token=token_for(visit), start_time=tomorrow_at(15), language="es"),
        )
    assert order == ["lock_clinic", "_manage_target"]


def test_appointment_link_secret_wired_in_env_example_and_prod_compose():
    env_example = REPO_ROOT / ".env.example"
    if env_example.is_file():
        assert re.search(r"^APPOINTMENT_LINK_SECRET_KEY=$", env_example.read_text(), re.M)
    for compose_name in ("docker-compose.prod.yml", "docker-compose.coolify.yml"):
        block = backend_block(compose_name)
        match = re.search(r"^\s+APPOINTMENT_LINK_SECRET_KEY:\s*(\S+)", block, re.M)
        assert match, f"{compose_name} must forward APPOINTMENT_LINK_SECRET_KEY"
        assert match.group(1) == "${APPOINTMENT_LINK_SECRET_KEY:-}"


@pytest.mark.asyncio
async def test_meta_calendar_respects_clinic_setting_late_and_tenant(
    client, db_session, test_clinic, test_patient
):
    test_clinic.address = {
        "street": "Calle Sintética 42",
        "city": "Madrid",
        "postal_code": "28001",
    }
    test_clinic.phone = "+34 910 000 000"
    await db_session.commit()

    _, _, visit = await setup(db_session, test_clinic, test_patient, hours=24, days=3)
    token = token_for(visit)

    # Off by default.
    off_resp = await client.post(url(test_clinic, "meta"), json={"token": token})
    assert off_resp.status_code == 200, off_resp.text
    off = off_resp.json()["data"]
    assert set(off) == META_KEYS
    assert off["calendar"] is None

    # Another clinic enabling appointment_calendar must not affect this clinic.
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Synthetic Clinic",
        tax_id=f"B{uuid4().hex[:8]}",
        address={"street": "Calle Otra 1", "city": "Sevilla"},
        settings={},
    )
    db_session.add(other_clinic)
    await db_session.commit()
    await enable_calendar(db_session, other_clinic)
    still_off = (await client.post(url(test_clinic, "meta"), json={"token": token})).json()["data"]
    assert still_off["calendar"] is None

    await enable_calendar(db_session, test_clinic)
    on_resp = await client.post(url(test_clinic, "meta"), json={"token": token})
    assert on_resp.status_code == 200
    on = on_resp.json()["data"]
    assert set(on) == META_KEYS
    assert "Calle Sintética 42" in on["calendar"]["content"]
    assert on["calendar"]["google_url"].startswith("https://calendar.google.com/")

    # Late appointment (inside minimum notice): calendar stays enabled with the same UID.
    _, _, late_visit = await setup(db_session, test_clinic, test_patient, hours=72, days=2)
    late_resp = await client.post(url(test_clinic, "meta"), json={"token": token_for(late_visit)})
    assert late_resp.status_code == 200, late_resp.text
    late = late_resp.json()["data"]
    assert late["status"] == "late"
    assert late["can_cancel"] is False and late["can_change"] is False
    assert f"UID:{late_visit.id}@dentalpin.com" in late["calendar"]["content"]

    # Cross-clinic token is rejected with 410 even with manage links and calendar enabled on both.
    other_pro = await professional(db_session, other_clinic.id)
    other_config = await configure(db_session, other_clinic.id, other_pro.id)
    other_config.manage_links_enabled = True
    await db_session.commit()
    cross = await client.post(url(other_clinic, "meta"), json={"token": token})
    assert cross.status_code == 410


@pytest.mark.asyncio
@pytest.mark.parametrize("days_since_creation", [0, 4])
async def test_meta_matches_email_and_later_cancellation(
    client, db_session, test_clinic, test_patient, monkeypatch, days_since_creation
):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, tzinfo=tz)

    monkeypatch.setattr(ics, "datetime", FixedClock)
    test_clinic.name = 'Clínica "A, B; C"'
    test_clinic.address = {"street": "Calle Sintética 42", "postal_code": "28001", "city": "Madrid"}
    test_clinic.phone = "+34 910 000 000"
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    await enable_calendar(db_session, test_clinic)
    visit.created_at = datetime.now(UTC) - timedelta(days=days_since_creation)
    visit.updated_at = visit.created_at
    if days_since_creation:
        visit.start_time += timedelta(hours=1)
        visit.end_time += timedelta(hours=1)
        visit.updated_at += timedelta(days=days_since_creation)
    await db_session.commit()

    async def email(key):
        return await prepare_calendar(
            db_session,
            test_clinic.id,
            test_patient.id,
            key,
            "es",
            {"appointment_id": str(visit.id)},
        )

    token = token_for(visit)
    response = await client.post(url(test_clinic, "meta"), json={"token": token, "language": "es"})
    assert response.status_code == 200
    calendar = response.json()["data"]["calendar"]
    confirmation = await email("appointment_confirmation")
    assert confirmation.method == "PUBLISH"
    assert calendar["google_url"] == confirmation.google_url
    lines = calendar["content"].split("\r\n")
    assert lines == confirmation.content.split("\r\n")
    assert "DTSTAMP:20260101T000000Z" in lines
    assert f"SEQUENCE:{86659200 if days_since_creation else 0}" in lines

    assert (await client.post(url(test_clinic, "cancel"), json={"token": token})).status_code == 200
    cancellation = await email("appointment_cancelled")
    assert cancellation.method == "CANCEL"
    assert "METHOD:CANCEL" in cancellation.content

    def field(content, prefix):
        return next(
            line for line in content.replace("\r\n ", "").split("\r\n") if line.startswith(prefix)
        )

    for prefix in ("UID:", "ORGANIZER;"):
        assert field(calendar["content"], prefix) == field(cancellation.content, prefix)
    assert int(field(cancellation.content, "SEQUENCE:").split(":")[1]) > int(
        field(calendar["content"], "SEQUENCE:").split(":")[1]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "label"),
    [({}, "Appointment"), ({"language": "zz"}, "Appointment"), ({"language": "pt-BR"}, "Consulta")],
)
async def test_meta_calendar_language(client, db_session, test_clinic, test_patient, body, label):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    await enable_calendar(db_session, test_clinic)
    response = await client.post(url(test_clinic, "meta"), json={"token": token_for(visit), **body})
    assert response.status_code == 200
    assert f"SUMMARY:{label} · " in response.json()["data"]["calendar"]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["", "es\n", "en_US", "a" * 11])
async def test_meta_rejects_malformed_language(client, test_clinic, language):
    response = await client.post(
        url(test_clinic, "meta"), json={"token": "x" * 40, "language": language}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_gone_links_never_build_calendar(
    client, db_session, test_clinic, test_patient, monkeypatch
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    await enable_calendar(db_session, test_clinic)

    def unexpected(*args):
        pytest.fail("Calendar generation before link validation")

    monkeypatch.setattr("app.modules.online_booking.service.build_patient_calendar", unexpected)
    token = token_for(visit)
    assert (
        await client.post(url(test_clinic, "meta"), json={"token": "x" * 40})
    ).status_code == 410
    visit.status = "cancelled"
    await db_session.commit()
    assert (await client.post(url(test_clinic, "meta"), json={"token": token})).status_code == 410
    visit.status = "scheduled"
    await db_session.commit()
    # Advance the service clock past the visit while the original signature still verifies.
    monkeypatch.setattr(
        "app.modules.online_booking.service.datetime",
        SimpleNamespace(now=lambda tz: visit.end_time),
    )
    assert (await client.post(url(test_clinic, "meta"), json={"token": token})).status_code == 410
