"""Integration entry: signed requests from a trusted assistant, without email (#1548)."""

from __future__ import annotations

import json
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from booking_helpers import appointment, configure, dispatch, professional, tomorrow_at
from sqlalchemy import func, inspect, select, text

from app.core.auth.models import Clinic
from app.core.webhooks.signing import SIGNATURE_HEADER, sign
from app.modules.notifications.models import CommunicationMessage
from app.modules.online_booking.migrations.versions import ob_0008_integration_entry as migration
from app.modules.online_booking.models import BookingRequest, BookingSettings

SECRET_URL = "/api/v1/online_booking/settings/integration/secret"
STATE_URL = "/api/v1/online_booking/settings/integration"
REQUESTS = "/api/v1/online_booking/requests"


def entry(clinic_id) -> str:
    return f"/api/v1/online_booking/integration/{clinic_id}/requests"


def staff(auth_headers, clinic) -> dict:
    return {**auth_headers, "X-Clinic-ID": str(clinic.id)}


def payload(start=None, **changes) -> dict:
    body = {
        "start_time": (start or tomorrow_at(10)).isoformat(),
        "reason": "checkup",
        "contact_name": "Lucía Prado",
        "contact_phone": "600 123 456",
        "source": "phone",
        "external_ref": "call-0001",
    }
    body.update(changes)
    return body


def signed(body: dict, secret: str, *, timestamp: int | None = None) -> dict:
    raw = json.dumps(body).encode()
    return {
        "content": raw,
        "headers": {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign(secret, raw, timestamp=timestamp),
        },
    }


async def enable(client, db, auth_headers, clinic) -> str:
    """Configure booking for a synthetic professional and open the entry."""
    user = await professional(db, clinic.id)
    await configure(db, clinic.id, user.id)
    response = await client.post(SECRET_URL, headers=staff(auth_headers, clinic))
    assert response.status_code == 200, response.text
    return response.json()["data"]["secret"]


async def count(db, clinic_id) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(BookingRequest)
        .where(BookingRequest.clinic_id == clinic_id)
    )


@pytest.mark.asyncio
async def test_secret_is_shown_once_rotated_and_revoked(
    client, db_session, auth_headers, test_clinic
):
    headers = staff(auth_headers, test_clinic)
    # No settings row yet: nothing to attach the secret to.
    assert (await client.post(SECRET_URL, headers=headers)).status_code == 409
    state = (await client.get(STATE_URL, headers=headers)).json()["data"]
    assert state == {"has_secret": False, "endpoint_path": entry(test_clinic.id), "secret": None}

    secret = await enable(client, db_session, auth_headers, test_clinic)
    assert secret.startswith("obk_")
    stored = await db_session.get(BookingSettings, test_clinic.id)
    assert secret not in stored.integration_secret_encrypted
    state = (await client.get(STATE_URL, headers=headers)).json()["data"]
    assert state["has_secret"] is True and state["secret"] is None

    rotated = (await client.post(SECRET_URL, headers=headers)).json()["data"]["secret"]
    assert rotated not in (None, secret)
    old = await client.post(entry(test_clinic.id), **signed(payload(), secret))
    assert old.status_code == 401

    # Saving the ordinary settings keeps the secret.
    settings = (await client.get("/api/v1/online_booking/settings", headers=headers)).json()
    assert "integration_secret_encrypted" not in settings["data"]
    saved = await client.put(
        "/api/v1/online_booking/settings", headers=headers, json=settings["data"]
    )
    assert saved.status_code == 200, saved.text
    assert (await client.get(STATE_URL, headers=headers)).json()["data"]["has_secret"] is True

    revoked = await client.delete(SECRET_URL, headers=headers)
    assert revoked.json()["data"]["has_secret"] is False
    closed = await client.post(entry(test_clinic.id), **signed(payload(), rotated))
    assert closed.status_code == 404


@pytest.mark.asyncio
async def test_secret_requires_settings_permission(client, db_session, auth_headers, test_clinic):
    from app.core.auth.models import ClinicMembership

    membership = await db_session.scalar(
        select(ClinicMembership).where(ClinicMembership.clinic_id == test_clinic.id)
    )
    membership.role = "receptionist"
    await db_session.commit()
    headers = staff(auth_headers, test_clinic)
    assert (await client.get(STATE_URL, headers=headers)).status_code == 403
    assert (await client.post(SECRET_URL, headers=headers)).status_code == 403
    assert (await client.delete(SECRET_URL, headers=headers)).status_code == 403


@pytest.mark.asyncio
async def test_signature_is_required_and_bound_to_the_body(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)

    unsigned = await client.post(url, json=payload())
    assert unsigned.status_code == 401
    forged = await client.post(url, **signed(payload(), "obk_wrong"))
    assert forged.status_code == 401
    stale = await client.post(url, **signed(payload(), secret, timestamp=int(time.time()) - 600))
    assert stale.status_code == 401
    # A valid signature of another body does not authorise this one.
    request = signed(payload(), secret)
    request["content"] = json.dumps(payload(contact_name="Otra Persona")).encode()
    assert (await client.post(url, **request)).status_code == 401
    assert await count(db_session, test_clinic.id) == 0

    unknown = await client.post(entry(uuid4()), **signed(payload(), secret))
    assert unknown.status_code == 404


@pytest.mark.asyncio
async def test_request_without_email_reaches_the_inbox_confirmed(
    client, db_session, auth_headers, test_clinic, open_hours, delivery
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    start = tomorrow_at(10)

    created = await client.post(entry(test_clinic.id), **signed(payload(start), secret))
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert set(data) == {"id", "status"} and data["status"] == "confirmed"

    row = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    assert str(row.id) == data["id"]
    assert (row.source, row.external_ref) == ("phone", "call-0001")
    assert row.contact_email is None and row.contact_phone == "+34600123456"
    assert row.token_hash is None and row.comment is None
    assert row.end_time - row.start_time == timedelta(minutes=30)

    # No confirmation email: the integration already confirmed with the person.
    assert await dispatch(db_session) == 0 and delivery == []

    headers = staff(auth_headers, test_clinic)
    inbox = (await client.get(REQUESTS, headers=headers)).json()
    assert inbox["total"] == 1
    assert inbox["data"][0]["source"] == "phone"
    assert inbox["data"][0]["contact_name"] == "Lucía Prado"
    assert (await client.get(f"{REQUESTS}/count", headers=headers)).json()["data"] == 1

    # The slot is held like any confirmed request.
    url = f"/api/v1/online_booking/public/{test_clinic.id}/availability"
    starts = (await client.get(url, params={"day": start.date().isoformat()})).json()
    assert start.isoformat() not in starts["data"]["starts"]


@pytest.mark.asyncio
async def test_signed_request_without_email_queues_no_receipt_in_direct_mode(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    config = await db_session.get(BookingSettings, test_clinic.id)
    config.require_email_confirmation = False
    await db_session.commit()

    response = await client.post(entry(test_clinic.id), **signed(payload(), secret))
    assert response.status_code == 201, response.text
    request = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    assert request.status == "confirmed"
    assert request.contact_email is None
    queued = await db_session.scalars(
        select(CommunicationMessage.template_key).where(
            CommunicationMessage.clinic_id == test_clinic.id
        )
    )
    assert "booking_received" not in queued.all()


@pytest.mark.asyncio
async def test_retry_with_same_reference_creates_nothing(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)

    first = await client.post(url, **signed(payload(), secret))
    assert first.status_code == 201, first.text
    retry = await client.post(url, **signed(payload(), secret))
    assert retry.status_code == 200, retry.text
    assert retry.json() == first.json()
    assert await count(db_session, test_clinic.id) == 1

    # The same reference with other data is a conflict, not a second request.
    other = await client.post(url, **signed(payload(tomorrow_at(12)), secret))
    assert other.status_code == 409
    renamed = await client.post(url, **signed(payload(contact_name="Otra Persona"), secret))
    assert renamed.status_code == 409
    # An email or a language the first call did not carry is other data too:
    # answering 200 would drop it without telling the integration.
    with_email = await client.post(
        url, **signed(payload(contact_email="lucia@example.org"), secret)
    )
    assert with_email.status_code == 409
    with_language = await client.post(url, **signed(payload(language="en"), secret))
    assert with_language.status_code == 409
    assert await count(db_session, test_clinic.id) == 1

    # A retry still answers once reception has decided, with the new status.
    headers = staff(auth_headers, test_clinic)
    request_id = first.json()["data"]["id"]
    rejected = await client.post(
        f"{REQUESTS}/{request_id}/reject", headers=headers, json={"message": "Synthetic"}
    )
    assert rejected.status_code == 200, rejected.text
    again = await client.post(url, **signed(payload(), secret))
    assert again.status_code == 200
    assert again.json()["data"] == {"id": request_id, "status": "rejected"}


@pytest.mark.asyncio
async def test_input_is_closed_and_validated(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)

    for body in (
        payload(comment="free text"),
        payload(source="web"),
        payload(source="fax"),
        payload(contact_phone="12"),
        payload(external_ref="x" * 65),
        payload(external_ref="with space"),
        payload(start_time="2030-01-01T10:00:00"),
        payload(contact_email="not-an-email"),
        {key: value for key, value in payload().items() if key != "external_ref"},
    ):
        response = await client.post(url, **signed(body, secret))
        assert response.status_code == 422, body
        # Submitted values are never echoed back.
        assert "Lucía" not in response.text and "600 123 456" not in response.text

    raw = b"not json"
    headers = {"Content-Type": "application/json", SIGNATURE_HEADER: sign(secret, raw)}
    assert (await client.post(url, content=raw, headers=headers)).status_code == 422
    assert await count(db_session, test_clinic.id) == 0


@pytest.mark.asyncio
async def test_booking_rules_apply(client, db_session, auth_headers, test_clinic, open_hours):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)
    config = await db_session.get(BookingSettings, test_clinic.id)
    start = tomorrow_at(10)

    # Slot taken by an appointment of the configured professional.
    db_session.add(appointment(test_clinic.id, config.professional_id, start))
    await db_session.commit()
    taken = await client.post(url, **signed(payload(start), secret))
    assert taken.status_code == 409
    # A past slot is never free.
    past = await client.post(
        url, **signed(payload(tomorrow_at(10) - timedelta(days=2), external_ref="p"), secret)
    )
    assert past.status_code == 409
    # Unknown or inactive reason.
    reason = await client.post(
        url, **signed(payload(tomorrow_at(12), reason="implant", external_ref="r"), secret)
    )
    assert reason.status_code == 409

    # Per-contact limit counts the phone when there is no email.
    config.active_patient_limit = 1
    await db_session.commit()
    one = await client.post(url, **signed(payload(tomorrow_at(12), external_ref="a"), secret))
    assert one.status_code == 201, one.text
    two = await client.post(url, **signed(payload(tomorrow_at(13), external_ref="b"), secret))
    assert two.status_code == 409
    other_phone = await client.post(
        url,
        **signed(payload(tomorrow_at(13), external_ref="c", contact_phone="600 654 321"), secret),
    )
    assert other_phone.status_code == 201, other_phone.text

    # Daily limit.
    config.active_patient_limit = None
    config.daily_limit = 2
    await db_session.commit()
    full = await client.post(
        url,
        **signed(payload(tomorrow_at(15), external_ref="d", contact_phone="600 111 222"), secret),
    )
    assert full.status_code == 409

    # Booking switched off: the entry refuses even with a valid signature.
    config.daily_limit = None
    config.enabled = False
    await db_session.commit()
    disabled = await client.post(
        url,
        **signed(payload(tomorrow_at(15), external_ref="e", contact_phone="600 111 222"), secret),
    )
    assert disabled.status_code == 409
    assert await count(db_session, test_clinic.id) == 2


@pytest.mark.asyncio
async def test_accept_and_reject_without_email(
    client, db_session, auth_headers, test_clinic, open_hours, delivery
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)
    headers = staff(auth_headers, test_clinic)
    config = await db_session.get(BookingSettings, test_clinic.id)

    first = await client.post(url, **signed(payload(tomorrow_at(10)), secret))
    second = await client.post(
        url,
        **signed(payload(tomorrow_at(12), external_ref="call-0002", language="en"), secret),
    )
    assert first.status_code == second.status_code == 201

    request_id = first.json()["data"]["id"]
    suggestions = await client.get(f"{REQUESTS}/{request_id}/patient-suggestions", headers=headers)
    assert suggestions.status_code == 200, suggestions.text
    accepted = await client.post(
        f"{REQUESTS}/{request_id}/accept",
        headers=headers,
        json={
            "first_name": "Lucía",
            "last_name": "Prado",
            "professional_id": str(config.professional_id),
            "duration_minutes": 30,
        },
    )
    assert accepted.status_code == 200, accepted.text
    from app.modules.patients.models import Patient

    patient = await db_session.scalar(select(Patient).where(Patient.clinic_id == test_clinic.id))
    assert patient.phone == "+34600123456" and patient.email is None

    rejected = await client.post(
        f"{REQUESTS}/{second.json()['data']['id']}/reject",
        headers=headers,
        json={"message": "Synthetic"},
    )
    assert rejected.status_code == 200, rejected.text
    # There is no address to write to: no rejection email is queued.
    queued = await db_session.scalar(
        select(func.count())
        .select_from(CommunicationMessage)
        .where(CommunicationMessage.template_key.in_(("booking_rejection", "booking_confirmation")))
    )
    assert queued == 0

    history = (await client.get(REQUESTS, headers=headers, params={"status": "accepted"})).json()
    assert history["data"][0]["source"] == "phone"


@pytest.mark.asyncio
async def test_optional_email_is_stored_and_used_for_rejection(
    client, db_session, auth_headers, test_clinic, open_hours, delivery
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    body = payload(contact_email="Lucia@Example.com", source="chat", language="en")
    created = await client.post(entry(test_clinic.id), **signed(body, secret))
    assert created.status_code == 201, created.text
    row = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.clinic_id == test_clinic.id)
    )
    assert (row.contact_email, row.source, row.language) == ("lucia@example.com", "chat", "en")

    rejected = await client.post(
        f"{REQUESTS}/{row.id}/reject",
        headers=staff(auth_headers, test_clinic),
        json={"message": "Synthetic"},
    )
    assert rejected.status_code == 200, rejected.text
    assert await dispatch(db_session) == 1
    assert delivery[0].to_email == "lucia@example.com"


@pytest.mark.asyncio
async def test_staff_alert_is_queued_for_integration_requests(
    client, db_session, auth_headers, test_clinic, open_hours, monkeypatch
):
    from app.config import settings
    from app.modules.online_booking.migrations.versions import ob_0006_staff_alert as seed

    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://staff.example.invalid")
    await db_session.execute(
        seed._INSERT,
        {"marker": seed._MARKER, "locale": "es", "subject": "s", "html": "h", "body": "b"},
    )
    secret = await enable(client, db_session, auth_headers, test_clinic)
    config = await db_session.get(BookingSettings, test_clinic.id)
    config.staff_emails = ["reception@example.invalid"]
    await db_session.commit()

    created = await client.post(entry(test_clinic.id), **signed(payload(), secret))
    assert created.status_code == 201, created.text
    alerts = (
        await db_session.scalars(
            select(CommunicationMessage).where(
                CommunicationMessage.template_key == "booking_staff_alert"
            )
        )
    ).all()
    assert [alert.to_address for alert in alerts] == ["reception@example.invalid"]
    assert "Lucía" not in json.dumps(alerts[0].context_data)


@pytest.mark.asyncio
async def test_one_clinic_cannot_write_to_another(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    other = Clinic(id=uuid4(), name="Other Clinic", tax_id="B87654321", address={}, settings={})
    db_session.add(other)
    await db_session.flush()
    user = await professional(db_session, other.id)
    await configure(db_session, other.id, user.id)

    # The other clinic has no secret: its entry is closed.
    closed = await client.post(entry(other.id), **signed(payload(), secret))
    assert closed.status_code == 404

    from app.core.email.encryption import encrypt_password

    config = await db_session.get(BookingSettings, other.id)
    config.integration_secret_encrypted = encrypt_password("obk_other-clinic-secret")
    await db_session.commit()
    # This clinic's secret does not sign for the other one.
    cross = await client.post(entry(other.id), **signed(payload(), secret))
    assert cross.status_code == 401

    # The reference is unique per clinic, not per installation.
    here = await client.post(entry(test_clinic.id), **signed(payload(), secret))
    there = await client.post(entry(other.id), **signed(payload(), "obk_other-clinic-secret"))
    assert here.status_code == there.status_code == 201
    assert here.json()["data"]["id"] != there.json()["data"]["id"]
    assert await count(db_session, test_clinic.id) == 1
    assert await count(db_session, other.id) == 1


@pytest.mark.asyncio
async def test_clinic_hourly_limit(
    client, db_session, auth_headers, test_clinic, open_hours, monkeypatch
):
    from app.modules.online_booking import router

    monkeypatch.setattr(router, "INTEGRATION_HOURLY_LIMIT", 2)
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)
    # Unsigned traffic is refused before the counter and does not use it up.
    for _ in range(3):
        assert (await client.post(url, **signed(payload(), "obk_wrong"))).status_code == 401
    assert (await client.post(url, **signed(payload(), secret))).status_code == 201
    assert (await client.post(url, **signed(payload(), secret))).status_code == 200
    assert (await client.post(url, **signed(payload(), secret))).status_code == 429


@pytest.mark.asyncio
async def test_retry_matches_email_and_language_and_survives_retention(
    client, db_session, auth_headers, test_clinic, open_hours
):
    secret = await enable(client, db_session, auth_headers, test_clinic)
    url = entry(test_clinic.id)
    body = payload(contact_email="Lucia@Example.org", language="en")

    first = await client.post(url, **signed(body, secret))
    assert first.status_code == 201, first.text
    # The stored email is normalised, so the same address in another case is a retry.
    same = await client.post(url, **signed({**body, "contact_email": "lucia@example.org"}, secret))
    assert same.status_code == 200, same.text
    other = await client.post(url, **signed({**body, "contact_email": "otra@example.org"}, secret))
    assert other.status_code == 409
    dropped = await client.post(url, **signed(payload(language="en"), secret))
    assert dropped.status_code == 409

    # Retention erases the contact data of an old accepted request: a late retry
    # still finds it by reference and slot instead of failing on the empty contact.
    row = await db_session.scalar(
        select(BookingRequest).where(BookingRequest.external_ref == "call-0001")
    )
    row.status = "accepted"
    row.contact_name = row.contact_phone = row.contact_email = None
    await db_session.commit()
    late = await client.post(url, **signed(body, secret))
    assert late.status_code == 200, late.text
    assert late.json()["data"]["status"] == "accepted"


@pytest.mark.asyncio
async def test_migration_backfills_source_and_downgrades_cleanly(db_session, test_clinic):
    user = await professional(db_session, test_clinic.id)
    start = tomorrow_at(11)
    row = BookingRequest(
        clinic_id=test_clinic.id,
        professional_id=user.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        reason="checkup",
        status="confirmed",
        confirmation_deadline=start,
        contact_name="Synthetic Person",
        contact_phone="+34600123456",
        source="phone",
        external_ref="call-migration",
    )
    db_session.add(row)
    await db_session.commit()
    row_id = row.id

    def names(conn):
        view = inspect(conn)
        return (
            {c["name"] for c in view.get_columns("online_booking_requests")},
            {i["name"] for i in view.get_indexes("online_booking_requests")},
            {c["name"] for c in view.get_check_constraints("online_booking_requests")},
            {c["name"] for c in view.get_columns("online_booking_settings")},
        )

    def roundtrip(conn):
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
            columns, indexes, checks, settings_columns = names(conn)
            assert not {"source", "external_ref"} & columns
            assert "uq_ob_request_external_ref" not in indexes
            assert "ck_ob_request_source" not in checks
            assert "integration_secret_encrypted" not in settings_columns

            migration.upgrade()
            columns, indexes, checks, settings_columns = names(conn)
            assert {"source", "external_ref"} <= columns
            assert "uq_ob_request_external_ref" in indexes
            assert "ck_ob_request_source" in checks
            assert "integration_secret_encrypted" in settings_columns

    conn = await db_session.connection()
    await conn.run_sync(roundtrip)
    # A row that existed before the upgrade is a public-form request.
    stored = (
        await conn.execute(
            text("SELECT source, external_ref FROM online_booking_requests WHERE id = :id"),
            {"id": row_id},
        )
    ).one()
    assert stored.source == "web" and stored.external_ref is None
    await db_session.rollback()
