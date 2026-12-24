"""GDPR erasure: an accepted booking request's email/phone follow the patient's erasure.

A booking request keeps its own copy of the visitor's contact and, once
accepted, points at the patient through ``patient_id``. The confirmation
email was queued before the patient existed, so its log row has
``patient_id = NULL`` and the ``notifications`` contributor skips it.
Without an ``online_booking`` contributor both copies survive an erasure
that reports ``email`` and ``phone`` as erased.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from booking_helpers import configure, dispatch, professional, proof_for, tomorrow_at
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.registry import erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.notifications import NotificationsModule
from app.modules.notifications.erasure import ERASED_PLACEHOLDER
from app.modules.notifications.models import CommunicationMessage
from app.modules.online_booking import OnlineBookingModule
from app.modules.online_booking.models import BookingRequest

EMAIL = "erase.me@example.com"
PHONE = "+34611222333"


@pytest_asyncio.fixture
async def contributors() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active modules' contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(NotificationsModule())
    erasure_registry.register_from(OnlineBookingModule())
    yield
    erasure_registry.clear()


async def _erase(db: AsyncSession, clinic_id, patient_id, categories: list[str]):
    for cat in categories:
        await RetentionService.create(
            db, clinic_id, RetentionPolicyCreate(data_category=cat, retention_years=0)
        )
    return await ErasureService.execute(
        db, clinic_id, patient_id=patient_id, categories=categories, rationale="Art.17"
    )


async def _accepted_request(client, db, headers, clinic_id, delivery, patient_id):
    """Public request -> emailed confirmation -> staff accepts it for ``patient_id``."""
    staff = await professional(db, clinic_id)
    await configure(db, clinic_id, staff.id)
    url = f"/api/v1/online_booking/public/{clinic_id}"
    body = {
        "start_time": tomorrow_at(10).isoformat(),
        "contact_name": "Olivia Wilson",
        "contact_email": EMAIL,
        "contact_phone": PHONE,
        "reason": "checkup",
        "altcha": proof_for(clinic_id),
    }
    assert (await client.post(f"{url}/requests", json=body)).status_code == 201
    await dispatch(db)
    sent = [m for m in delivery if m.body_text and "#token=" in m.body_text]
    token = sent[0].body_text.split("#token=")[1].split()[0]
    assert (await client.post(f"{url}/confirm", json={"token": token})).status_code == 200
    item = await db.scalar(select(BookingRequest).where(BookingRequest.clinic_id == clinic_id))
    accepted = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers=headers,
        json={
            "patient_id": str(patient_id),
            "professional_id": str(staff.id),
            "duration_minutes": 30,
        },
    )
    assert accepted.status_code == 200, accepted.text
    return item, staff


@pytest.mark.asyncio
async def test_erasure_blanks_the_accepted_request_and_its_confirmation(
    client, db_session, auth_headers, test_clinic, open_hours, delivery, contributors
):
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    created = await client.post(
        "/api/v1/patients",
        headers=headers,
        json={"first_name": "Olivia", "last_name": "Wilson", "email": EMAIL, "phone": PHONE},
    )
    assert created.status_code == 201, created.text
    patient_id = created.json()["data"]["id"]
    item, staff = await _accepted_request(
        client, db_session, headers, test_clinic.id, delivery, patient_id
    )
    # Same address, never accepted for this patient: possibly someone else, so it stays.
    start = datetime.now(UTC) + timedelta(days=2)
    stranger = BookingRequest(
        id=uuid4(),
        clinic_id=test_clinic.id,
        professional_id=staff.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="confirmed",
        reason="checkup",
        confirmation_deadline=datetime.now(UTC),
        contact_name="Someone Else",
        contact_email=EMAIL,
        contact_phone=PHONE,
    )
    db_session.add(stranger)
    await db_session.commit()

    result = await _erase(db_session, test_clinic.id, item.patient_id, ["email", "phone"])

    assert {c.scope: c.status for c in result.coverage}.get("online_booking") == "erased"
    db_session.expire_all()
    listed = await client.get("/api/v1/online_booking/requests?status=accepted", headers=headers)
    assert listed.status_code == 200
    assert EMAIL not in listed.text and PHONE not in listed.text
    await db_session.refresh(item)
    assert (item.contact_email, item.contact_phone) == (None, None)
    # The booking history stays: only the erased contact copies go.
    assert item.contact_name == "Olivia Wilson" and item.status == "accepted"
    await db_session.refresh(stranger)
    assert (stranger.contact_email, stranger.contact_phone) == (EMAIL, PHONE)
    confirmation = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == test_clinic.id,
            CommunicationMessage.template_key == "booking_confirmation",
        )
    )
    assert confirmation.patient_id is None
    assert confirmation.to_address == ERASED_PLACEHOLDER
    assert confirmation.body_text is None and confirmation.context_data is None
    assert confirmation.status == "sent"


@pytest.mark.asyncio
async def test_phone_only_erasure_keeps_the_email_and_the_confirmation(
    client, db_session, auth_headers, test_clinic, open_hours, delivery, contributors, test_patient
):
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    item, _ = await _accepted_request(
        client, db_session, headers, test_clinic.id, delivery, test_patient.id
    )

    result = await _erase(db_session, test_clinic.id, test_patient.id, ["phone"])

    assert {c.scope: c.status for c in result.coverage}.get("online_booking") == "erased"
    await db_session.refresh(item)
    assert (item.contact_email, item.contact_phone) == (EMAIL, None)
    confirmation = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.template_key == "booking_confirmation"
        )
    )
    await db_session.refresh(confirmation)
    assert confirmation.to_address == EMAIL


@pytest.mark.asyncio
async def test_identity_only_and_unpolicied_runs_touch_nothing(
    client, db_session, auth_headers, test_clinic, open_hours, delivery, contributors, test_patient
):
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    item, _ = await _accepted_request(
        client, db_session, headers, test_clinic.id, delivery, test_patient.id
    )

    result = await _erase(db_session, test_clinic.id, test_patient.id, ["identity"])
    assert {c.scope: c.status for c in result.coverage}.get("online_booking") == "not_applicable"
    # No policy for email: the legal-hold gate keeps it.
    result = await ErasureService.execute(
        db_session, test_clinic.id, patient_id=test_patient.id, categories=["email"], rationale=None
    )
    assert {c.scope: c.status for c in result.coverage}.get("online_booking") == "retained"

    await db_session.refresh(item)
    assert (item.contact_email, item.contact_phone) == (EMAIL, PHONE)
