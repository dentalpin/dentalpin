"""Patient cancel / change links in appointment emails (#1727). Synthetic data only."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from booking_helpers import appointment, configure, professional, tomorrow_at
from sqlalchemy import func, select, update

from app.modules.agenda.models import Appointment, AppointmentStatusEvent
from app.modules.notifications.manage_links import prepare_manage_links
from app.modules.online_booking import manage
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.service import BookingService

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
    token = manage.mint(visit.clinic_id, visit.id, visit.start_time, visit.status)
    assert token
    return token


def url(clinic, path: str) -> str:
    return f"/api/v1/online_booking/public/{clinic.id}/appointment/{path}"


def test_token_is_bound_to_clinic_appointment_and_version():
    clinic, visit = uuid4(), uuid4()
    start = tomorrow_at(10)
    token = manage.mint(clinic, visit, start, "scheduled")
    assert manage.verify(token, clinic) == (visit, manage.appointment_version(start, "scheduled"))
    with pytest.raises(manage.ManageLinkError):
        manage.verify(token, uuid4())
    with pytest.raises(manage.ManageLinkError):
        manage.verify(token[:-3] + "abc", clinic)
    with pytest.raises(manage.ManageLinkError):
        manage.verify("not-a-token", clinic)
    assert manage.mint(clinic, visit, start - timedelta(days=3), "scheduled") is None
    assert manage.appointment_version(start, "scheduled") != manage.appointment_version(
        start + timedelta(minutes=30), "scheduled"
    )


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
    assert manage.mint(test_clinic.id, visit.id, tomorrow_at(10), "scheduled") is None


@pytest.mark.asyncio
async def test_meta_shows_no_clinical_or_personal_data(
    client, db_session, test_clinic, test_patient
):
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    visit.treatment_type = "implant"
    visit.notes = "Synthetic secret note"
    test_patient.first_name = "Zelda"
    test_patient.last_name = "Quillfeather"
    await db_session.commit()
    response = await client.post(url(test_clinic, "meta"), json={"token": token_for(visit)})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == META_KEYS
    text = response.text
    for forbidden in ("implant", "secret", "Zelda", "Quillfeather", test_patient.email):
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
        manage.mint(uuid4(), visit.id, visit.start_time, "scheduled"),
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
