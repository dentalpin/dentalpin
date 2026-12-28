"""Unsent visit messages do not go out once the appointment has ended (#1529).

A confirmation or reminder still in the outbox (never tried, or failed and
waiting to retry) is skipped at dispatch once its appointment is cancelled
or marked no-show. The cancellation notice itself still goes out.

A visit that has already started gets no confirmation either (#1656): none
is queued when it is booked after its start (back-entered visit), and one
still waiting in the outbox is skipped once the start passes or the visit
is completed.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, update

from app.core.auth.models import ClinicMembership, User
from app.core.auth.service import hash_password
from app.modules.notifications.channels import (
    AdapterResult,
    Channel,
    SendStatus,
    channel_registry,
)
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import CommunicationMessage


class FlakyEmail:
    channel = Channel.EMAIL
    adapter_name = "flaky_email_ended_appointment_test"

    def __init__(self) -> None:
        self.fail = False
        self.sent: list[str] = []

    async def supports(self, db, clinic_id):  # noqa: ARG002
        return True

    async def send(self, db, msg):  # noqa: ARG002
        if self.fail:
            return AdapterResult(
                status=SendStatus.FAILED, provider="flaky", error_message="smtp down"
            )
        self.sent.append(msg.template_key)
        return AdapterResult(status=SendStatus.SENT, provider="flaky", provider_message_id="x")


@pytest_asyncio.fixture
async def flaky_email():
    adapter = FlakyEmail()
    channel_registry.register(adapter)
    yield adapter
    channel_registry.unregister(adapter.adapter_name)


async def _create_appointment(
    client, auth_headers, db_session, clinic, patient, *, start: datetime | None = None
) -> str:
    dentist = User(
        id=uuid4(),
        email=f"dent-{uuid4().hex[:8]}@test.clinic",
        password_hash=hash_password("TestPass1234"),
        first_name="Ada",
        last_name="L",
        is_active=True,
    )
    db_session.add(dentist)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=dentist.id, clinic_id=clinic.id, role="dentist")
    )
    await db_session.commit()
    start = start or datetime.now(UTC) + timedelta(days=2)
    response = await client.post(
        "/api/v1/agenda/appointments",
        headers=auth_headers,
        json={
            "patient_id": str(patient.id),
            "professional_id": str(dentist.id),
            "cabinet": "Gabinete 1",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(minutes=30)).isoformat(),
        },
    )
    assert response.status_code == 201, response.text
    await db_session.commit()
    return response.json()["data"]["id"]


async def _rows(db_session) -> dict[str, CommunicationMessage]:
    db_session.expire_all()
    rows = (await db_session.execute(select(CommunicationMessage))).scalars().all()
    return {row.template_key: row for row in rows}


async def _make_all_due(db_session) -> None:
    await db_session.execute(
        update(CommunicationMessage).values(
            next_attempt_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_failed_confirmation_is_not_retried_after_cancellation(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)

    flaky_email.fail = True
    await NotificationGateway.dispatch_outbox(db_session)
    confirmation = (await _rows(db_session))["appointment_confirmation"]
    assert (confirmation.status, confirmation.attempts) == ("failed", 1)

    response = await client.delete(f"/api/v1/agenda/appointments/{apt_id}", headers=auth_headers)
    assert response.status_code == 204
    await db_session.commit()

    # The provider is back and the confirmation's backoff has elapsed.
    flaky_email.fail = False
    await _make_all_due(db_session)
    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == ["appointment_cancelled"]
    rows = await _rows(db_session)
    assert rows["appointment_cancelled"].status == "sent"
    assert rows["appointment_confirmation"].status == "skipped"
    assert rows["appointment_confirmation"].error_message == "appointment_inactive"
    assert rows["appointment_confirmation"].next_attempt_at is None
    assert rows["appointment_confirmation"].attempts == 1


@pytest.mark.asyncio
async def test_queued_confirmation_is_skipped_after_cancellation(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)
    assert (await _rows(db_session))["appointment_confirmation"].status == "queued"

    response = await client.delete(f"/api/v1/agenda/appointments/{apt_id}", headers=auth_headers)
    assert response.status_code == 204
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == ["appointment_cancelled"]
    rows = await _rows(db_session)
    assert rows["appointment_confirmation"].status == "skipped"
    assert rows["appointment_confirmation"].attempts == 0


@pytest.mark.asyncio
async def test_reminder_is_skipped_after_no_show(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)
    await NotificationGateway.dispatch_outbox(db_session)  # confirmation goes out
    reminder = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Test Patient", "appointment_id": apt_id},
        patient_id=test_patient.id,
        force_send=True,
    )
    await db_session.commit()
    assert reminder.status == "queued"

    response = await client.post(
        f"/api/v1/agenda/appointments/{apt_id}/transitions",
        headers=auth_headers,
        json={"to_status": "no_show"},
    )
    assert response.status_code == 200, response.text
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == ["appointment_confirmation"]
    rows = await _rows(db_session)
    assert rows["appointment_reminder"].status == "skipped"
    assert rows["appointment_reminder"].error_message == "appointment_inactive"


@pytest.mark.asyncio
async def test_confirmation_of_an_active_appointment_still_retries(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)

    flaky_email.fail = True
    await NotificationGateway.dispatch_outbox(db_session)
    flaky_email.fail = False
    await _make_all_due(db_session)
    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == ["appointment_confirmation"]
    assert (await _rows(db_session))["appointment_confirmation"].status == "sent"


@pytest.mark.asyncio
async def test_back_entered_visit_gets_no_confirmation(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    """#1656: recording a visit that happened 3 days ago queues no confirmation."""
    start = (datetime.now(UTC) - timedelta(days=3)).replace(microsecond=0)
    await _create_appointment(
        client, auth_headers, db_session, test_clinic, test_patient, start=start
    )

    assert "appointment_confirmation" not in await _rows(db_session)


@pytest.mark.asyncio
async def test_cancelling_a_past_visit_sends_no_notice(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    """#1311: reception tidies up a visit from three days ago."""
    start = (datetime.now(UTC) - timedelta(days=3)).replace(microsecond=0)
    apt_id = await _create_appointment(
        client, auth_headers, db_session, test_clinic, test_patient, start=start
    )

    response = await client.delete(f"/api/v1/agenda/appointments/{apt_id}", headers=auth_headers)
    assert response.status_code == 204
    await db_session.commit()

    assert "appointment_cancelled" not in await _rows(db_session)


@pytest.mark.asyncio
async def test_cancelling_a_checked_in_patient_sends_no_notice(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    """#1311: the patient came early and is at the desk."""
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)
    for to_status in ("checked_in", "cancelled"):
        response = await client.post(
            f"/api/v1/agenda/appointments/{apt_id}/transitions",
            headers=auth_headers,
            json={"to_status": to_status},
        )
        assert response.status_code == 200, response.text
    await db_session.commit()

    assert "appointment_cancelled" not in await _rows(db_session)


@pytest.mark.asyncio
async def test_queued_confirmation_is_skipped_once_the_visit_is_completed(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    """#1656: a confirmation still in the outbox does not go out after the visit."""
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)
    flaky_email.fail = True
    await NotificationGateway.dispatch_outbox(db_session)

    # The visit took place (moved to now) and was completed while the
    # provider was down.
    from app.modules.agenda.models import Appointment

    now = datetime.now(UTC)
    await db_session.execute(
        update(Appointment)
        .where(Appointment.id == apt_id)
        .values(start_time=now - timedelta(hours=1), end_time=now - timedelta(minutes=30))
    )
    await db_session.commit()
    for to_status in ("checked_in", "in_treatment", "completed"):
        response = await client.post(
            f"/api/v1/agenda/appointments/{apt_id}/transitions",
            headers=auth_headers,
            json={"to_status": to_status},
        )
        assert response.status_code == 200, response.text
        await db_session.commit()

    flaky_email.fail = False
    await _make_all_due(db_session)
    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == []
    confirmation = (await _rows(db_session))["appointment_confirmation"]
    assert confirmation.status == "skipped"
    assert confirmation.error_message == "appointment_started"


@pytest.mark.asyncio
async def test_queued_reminder_is_skipped_once_the_start_has_passed(
    client, auth_headers, test_clinic, test_patient, db_session, flaky_email
):
    """#1656: a reminder retried after the start time is skipped, status untouched."""
    apt_id = await _create_appointment(client, auth_headers, db_session, test_clinic, test_patient)
    await NotificationGateway.dispatch_outbox(db_session)  # confirmation goes out
    await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Test Patient", "appointment_id": apt_id},
        patient_id=test_patient.id,
        force_send=True,
    )
    from app.modules.agenda.models import Appointment

    now = datetime.now(UTC)
    await db_session.execute(
        update(Appointment)
        .where(Appointment.id == apt_id)
        .values(start_time=now - timedelta(minutes=5), end_time=now + timedelta(minutes=25))
    )
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)

    assert flaky_email.sent == ["appointment_confirmation"]
    reminder = (await _rows(db_session))["appointment_reminder"]
    assert (reminder.status, reminder.error_message) == ("skipped", "appointment_started")
