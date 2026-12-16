"""History of handled requests: accepted, rejected and expired filters (#1615)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from booking_helpers import clinic_user
from sqlalchemy import inspect

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.online_booking.migrations.versions import ob_0007_decided_by as migration
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.service import CONFIRMED_GRACE

URL = "/api/v1/online_booking/requests"
NOW = datetime.now(UTC)


def make(clinic_id, professional_id, status, start, **extra) -> BookingRequest:
    values = {
        "id": uuid4(),
        "clinic_id": clinic_id,
        "professional_id": professional_id,
        "start_time": start,
        "end_time": start + timedelta(minutes=30),
        "status": status,
        "reason": "checkup",
        # Relative to now, not import time: a slow shard reaches this test
        # minutes after import and a NOW-based deadline would have expired.
        "confirmation_deadline": datetime.now(UTC) + timedelta(hours=1),
        "contact_name": "Synthetic Person",
        "contact_email": "synthetic@example.invalid",
    }
    values.update(extra)
    return BookingRequest(**values)


@pytest.fixture
def headers(auth_headers, test_clinic):
    return {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}


async def ids(client, headers, query=""):
    response = await client.get(f"{URL}{query}", headers=headers)
    assert response.status_code == 200
    return [row["id"] for row in response.json()["data"]], response.json()


@pytest.mark.asyncio
async def test_each_filter_returns_its_rows_and_default_is_unchanged(
    client, db_session, headers, test_clinic
):
    pro = await clinic_user(db_session, test_clinic.id)
    future = NOW + timedelta(days=2)
    pending = make(test_clinic.id, pro, "pending_confirmation", future)
    confirmed = make(test_clinic.id, pro, "confirmed", future + timedelta(hours=1))
    accepted = make(test_clinic.id, pro, "accepted", future, decided_at=NOW, decided_by=pro)
    rejected = make(
        test_clinic.id,
        pro,
        "rejected",
        future,
        decided_at=NOW,
        decided_by=pro,
        rejection_message="Synthetic reason",
    )
    marked = make(test_clinic.id, pro, "expired", NOW - timedelta(days=1), decided_at=NOW)
    lazy_pending = make(
        test_clinic.id,
        pro,
        "pending_confirmation",
        future,
        confirmation_deadline=NOW - timedelta(minutes=1),
    )
    lazy_confirmed = make(
        test_clinic.id, pro, "confirmed", NOW - CONFIRMED_GRACE - timedelta(minutes=1)
    )
    db_session.add_all(
        [pending, confirmed, accepted, rejected, marked, lazy_pending, lazy_confirmed]
    )
    await db_session.commit()

    live = [str(pending.id), str(confirmed.id)]
    assert (await ids(client, headers))[0] == live
    assert (await ids(client, headers, "?status=pending"))[0] == live
    assert (await ids(client, headers, "?status=accepted"))[0] == [str(accepted.id)]
    assert (await ids(client, headers, "?status=rejected"))[0] == [str(rejected.id)]
    expired, body = await ids(client, headers, "?status=expired")
    assert set(expired) == {str(marked.id), str(lazy_pending.id), str(lazy_confirmed.id)}
    assert body["total"] == 3 and all(r["status"] == "expired" for r in body["data"])
    assert (await client.get(f"{URL}?status=bogus", headers=headers)).status_code == 422


@pytest.mark.asyncio
async def test_decision_data_and_newest_first(client, db_session, headers, test_clinic):
    pro = await clinic_user(db_session, test_clinic.id)
    user = await db_session.get(User, pro)
    start = NOW + timedelta(days=3)
    older = make(
        test_clinic.id,
        pro,
        "rejected",
        start,
        decided_at=NOW - timedelta(hours=2),
        decided_by=pro,
        rejection_message="Older",
    )
    newer = make(
        test_clinic.id,
        pro,
        "rejected",
        start,
        decided_at=NOW - timedelta(hours=1),
        rejection_message="Newer",
    )
    db_session.add_all([older, newer])
    await db_session.commit()
    _, body = await ids(client, headers, "?status=rejected")
    assert [r["id"] for r in body["data"]] == [str(newer.id), str(older.id)]
    first, second = body["data"]
    assert first["decided_by_name"] is None and first["rejection_message"] == "Newer"
    assert second["decided_by_name"] == f"{user.first_name} {user.last_name}"
    assert second["decided_at"] is not None and second["appointment_id"] is None


@pytest.mark.asyncio
async def test_accepted_row_links_the_appointment(client, db_session, headers, test_clinic):
    from booking_helpers import appointment

    pro = await clinic_user(db_session, test_clinic.id)
    appt = appointment(test_clinic.id, pro, NOW + timedelta(days=2))
    db_session.add(appt)
    await db_session.flush()
    row = make(
        test_clinic.id,
        pro,
        "accepted",
        appt.start_time,
        decided_at=NOW,
        decided_by=pro,
        appointment_id=appt.id,
    )
    db_session.add(row)
    await db_session.commit()
    _, body = await ids(client, headers, "?status=accepted")
    assert body["data"][0]["appointment_id"] == str(appt.id)


@pytest.mark.asyncio
async def test_pagination_of_history(client, db_session, headers, test_clinic):
    pro = await clinic_user(db_session, test_clinic.id)
    db_session.add_all(
        make(
            test_clinic.id,
            pro,
            "accepted",
            NOW + timedelta(days=1),
            decided_at=NOW - timedelta(minutes=i),
        )
        for i in range(51)
    )
    await db_session.commit()
    first, body = await ids(client, headers, "?status=accepted&page=1")
    second, body2 = await ids(client, headers, "?status=accepted&page=2")
    assert len(first) == 50 and len(second) == 1 and body["total"] == 51
    assert body2["page"] == 2 and not set(first) & set(second)


@pytest.mark.asyncio
async def test_purged_contact_returns_without_names(client, db_session, headers, test_clinic):
    from app.modules.online_booking.tasks import cleanup

    pro = await clinic_user(db_session, test_clinic.id)
    row = make(
        test_clinic.id,
        pro,
        "accepted",
        NOW - timedelta(days=100),
        decided_at=NOW - timedelta(days=91),
        contact_phone="12345",
        comment="Synthetic comment",
    )
    db_session.add(row)
    await db_session.commit()
    await cleanup()
    db_session.expire_all()
    _, body = await ids(client, headers, "?status=accepted")
    item = body["data"][0]
    assert item["id"] == str(row.id)
    assert item["contact_name"] is None and item["contact_email"] is None
    assert item["contact_phone"] is None and item["comment"] is None


@pytest.mark.asyncio
async def test_other_clinic_requests_are_never_listed(client, db_session, headers, test_clinic):
    pro = await clinic_user(db_session, test_clinic.id)
    other = Clinic(id=uuid4(), name="Other", tax_id="B87654321", address={}, settings={})
    db_session.add(other)
    await db_session.flush()
    for status in ("accepted", "rejected", "expired"):
        db_session.add(make(other.id, pro, status, NOW + timedelta(days=1), decided_at=NOW))
    await db_session.commit()
    for status in ("pending", "accepted", "rejected", "expired"):
        assert (await ids(client, headers, f"?status={status}"))[1]["total"] == 0


@pytest.mark.asyncio
async def test_history_requires_the_read_permission(client, db_session, test_clinic):
    user = User(
        email=f"{uuid4()}@example.invalid",
        password_hash=hash_password("Synthetic123!"),
        first_name="No",
        last_name="Access",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ClinicMembership(user_id=user.id, clinic_id=test_clinic.id, role="assistant"))
    await db_session.commit()
    token = create_access_token(user.id, token_version=user.token_version)
    denied = {"Authorization": f"Bearer {token}", "X-Clinic-ID": str(test_clinic.id)}
    for status in ("pending", "accepted", "rejected", "expired"):
        assert (await client.get(f"{URL}?status={status}", headers=denied)).status_code == 403
    assert (await client.get(f"{URL}?status=accepted")).status_code == 401


@pytest.mark.asyncio
async def test_decisions_record_who_decided(client, db_session, headers, test_clinic):
    pro = await clinic_user(db_session, test_clinic.id)
    row = make(test_clinic.id, pro, "confirmed", NOW + timedelta(days=2))
    db_session.add(row)
    await db_session.commit()
    row_id = row.id
    response = await client.post(f"{URL}/{row_id}/reject", headers=headers, json={"message": "No"})
    assert response.status_code == 200
    db_session.expire_all()
    assert (await db_session.get(BookingRequest, row_id)).decided_by == pro
    _, body = await ids(client, headers, "?status=rejected")
    assert body["data"][0]["decided_by_name"] and body["data"][0]["rejection_message"] == "No"


@pytest.mark.asyncio
async def test_migration_round_trip(db_session):
    def roundtrip(conn):
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
            assert "decided_by" not in {
                c["name"] for c in inspect(conn).get_columns("online_booking_requests")
            }
            migration.upgrade()
            assert "decided_by" in {
                c["name"] for c in inspect(conn).get_columns("online_booking_requests")
            }

    await (await db_session.connection()).run_sync(roundtrip)
