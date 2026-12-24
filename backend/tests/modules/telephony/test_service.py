"""Telephony service: normalization, caller matching, ingest lifecycle."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email.encryption import encrypt_password
from app.modules.patients.models import Patient
from app.modules.telephony.models import TelephonySettings
from app.modules.telephony.service import TelephonyService, normalize_number


async def _settings(db, clinic_id, *, country="ES") -> TelephonySettings:
    s = TelephonySettings(
        clinic_id=clinic_id,
        signing_secret_encrypted=encrypt_password("tel_secret"),
        default_country=country,
        is_active=True,
    )
    db.add(s)
    await db.commit()
    return s


async def _patient(db, clinic_id, *, phone, first="Ana", last="García", status="active") -> Patient:
    p = Patient(clinic_id=clinic_id, first_name=first, last_name=last, phone=phone, status=status)
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return p


# --- normalization -------------------------------------------------------


def test_normalize_local_number_uses_default_country():
    assert normalize_number("600 11 22 33", "ES") == "+34600112233"
    assert normalize_number("+34 600 11 22 33", "ES") == "+34600112233"


def test_normalize_unparseable_returns_input():
    assert normalize_number("anonymous", "ES") == "anonymous"
    assert normalize_number(None, "ES") is None


# --- matching ------------------------------------------------------------


@pytest.mark.asyncio
async def test_single_match_by_normalized_phone(db_session: AsyncSession, test_clinic):
    p = await _patient(db_session, test_clinic.id, phone="600 11 22 33")
    match = await TelephonyService.match_patient(db_session, test_clinic.id, "+34600112233")
    assert match is not None and match.id == p.id


@pytest.mark.asyncio
async def test_multiple_matches_return_none(db_session: AsyncSession, test_clinic):
    await _patient(db_session, test_clinic.id, phone="+34600112233")
    await _patient(db_session, test_clinic.id, phone="600112233", first="Luis")
    match = await TelephonyService.match_patient(db_session, test_clinic.id, "+34600112233")
    assert match is None


@pytest.mark.asyncio
async def test_no_match_returns_none(db_session: AsyncSession, test_clinic):
    assert await TelephonyService.match_patient(db_session, test_clinic.id, "+34999888777") is None


@pytest.mark.asyncio
async def test_archived_duplicate_does_not_hide_the_live_patient(
    db_session: AsyncSession, test_clinic
):
    """Archiving a duplicate file must leave the live patient matchable (#1525)."""
    live = await _patient(db_session, test_clinic.id, phone="+34600112233")
    await _patient(
        db_session, test_clinic.id, phone="600112233", last="Duplicate", status="archived"
    )
    match = await TelephonyService.match_patient(db_session, test_clinic.id, "+34600112233")
    assert match is not None and match.id == live.id


@pytest.mark.asyncio
async def test_archived_patient_is_never_matched(db_session: AsyncSession, test_clinic):
    """A number held only by an archived patient links nobody (#1525)."""
    await _patient(db_session, test_clinic.id, phone="611223344", status="archived")
    assert await TelephonyService.match_patient(db_session, test_clinic.id, "+34611223344") is None


def _extra(*numbers: str) -> list[dict]:
    return [{"number": n, "label": "Casa"} for n in numbers]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "files, expected",
    [
        # One patient lists it, next to another number.
        ([("600000001", ["93 000 00 00", "91 555 66 77"])], 0),
        # The main-phone owner wins over a file listing it as secondary.
        ([("600000001", ["915556677"]), ("915556677", [])], 1),
        # Two main phones stay ambiguous: no fall back to the secondary one.
        ([("915556677", []), ("+34915556677", []), ("600000001", ["915556677"])], None),
        # Two patients share the landline.
        ([("600000001", ["915556677"]), ("600000002", ["915556677"])], None),
        # Same tail, another country.
        ([("600000001", ["+351915556677"])], None),
    ],
)
async def test_secondary_phone_fallback(
    db_session: AsyncSession, test_clinic, files: list, expected: int | None
):
    made = []
    for phone, extra in files:
        p = await _patient(db_session, test_clinic.id, phone=phone)
        p.secondary_phones = _extra(*extra) or None
        made.append(p.id)
    await db_session.commit()

    match = await TelephonyService.match_patient(db_session, test_clinic.id, "+34915556677")

    assert (match and match.id) == (None if expected is None else made[expected])


@pytest.mark.asyncio
async def test_secondary_phone_of_an_archived_patient_links_nobody(
    db_session: AsyncSession, test_clinic
):
    p = await _patient(db_session, test_clinic.id, phone="600000001", status="archived")
    p.secondary_phones = _extra("915556677")
    await db_session.commit()
    assert await TelephonyService.match_patient(db_session, test_clinic.id, "+34915556677") is None


# --- ingest lifecycle ----------------------------------------------------


def _event(event, call_id="c-1", **kw):
    base = {
        "event": event,
        "call_id": call_id,
        "direction": "inbound",
        "from_number": "600 11 22 33",
        "to_number": "+34910000000",
        "provider": "webhook",
    }
    base.update(kw)
    return base


@pytest.mark.asyncio
async def test_ringing_answered_ended_lifecycle(db_session: AsyncSession, test_clinic):
    settings = await _settings(db_session, test_clinic.id)
    patient = await _patient(db_session, test_clinic.id, phone="600112233")

    row = await TelephonyService.ingest_event(db_session, settings, _event("call.ringing"))
    assert row.status == "ringing"
    assert row.from_number == "+34600112233"
    assert row.patient_id == patient.id
    assert row.started_at is not None

    row2 = await TelephonyService.ingest_event(db_session, settings, _event("call.answered"))
    assert row2.id == row.id  # same call row, updated
    assert row2.status == "answered"
    assert row2.answered_at is not None

    row3 = await TelephonyService.ingest_event(
        db_session, settings, _event("call.ended", duration_seconds=47)
    )
    assert row3.id == row.id
    assert row3.status == "ended"
    assert row3.duration_seconds == 47
    assert row3.ended_at is not None


@pytest.mark.asyncio
async def test_ended_without_answer_becomes_missed(db_session: AsyncSession, test_clinic):
    settings = await _settings(db_session, test_clinic.id)
    await TelephonyService.ingest_event(db_session, settings, _event("call.ringing", call_id="c-2"))
    row = await TelephonyService.ingest_event(
        db_session, settings, _event("call.ended", call_id="c-2")
    )
    assert row.status == "missed"


@pytest.mark.asyncio
async def test_ended_without_answer_publishes_call_missed(db_session: AsyncSession, test_clinic):
    """The call recorded as missed goes on the bus as ``call.missed`` (#986).

    A PBX that never sends an explicit missed event used to publish
    ``call.ended`` for a row stored as ``missed``, so a ``call.missed``
    subscriber never heard about those calls.
    """
    from app.core.events import EventType, event_bus

    settings = await _settings(db_session, test_clinic.id)
    missed: list[dict] = []
    ended: list[dict] = []

    async def on_missed(data, *, db):
        missed.append(data)

    async def on_ended(data, *, db):
        ended.append(data)

    event_bus.subscribe(EventType.CALL_MISSED, on_missed)
    event_bus.subscribe(EventType.CALL_ENDED, on_ended)
    try:
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.ringing", call_id="c-m")
        )
        row = await TelephonyService.ingest_event(
            db_session, settings, _event("call.ended", call_id="c-m")
        )
        assert row.status == "missed"
        assert [d["event"] for d in missed] == ["call.missed"]
        assert ended == []

        # A PBX that sends both (missed, then ended) yields one call.missed
        # and nothing else: the trailing ended finds a finished call.
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.missed", call_id="c-b")
        )
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.ended", call_id="c-b")
        )
        assert [d["call_id"] for d in missed] == ["c-m", "c-b"]
        assert ended == []

        # An answered call that ends is a plain call.ended.
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.answered", call_id="c-a")
        )
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.ended", call_id="c-a")
        )
        assert [d["call_id"] for d in ended] == ["c-a"]
        assert len(missed) == 2
    finally:
        event_bus.unsubscribe(EventType.CALL_MISSED, on_missed)
        event_bus.unsubscribe(EventType.CALL_ENDED, on_ended)


def _capture_bus():
    from app.core.events import EventType, event_bus

    seen: list[str] = []
    handlers = {}
    for et in (
        EventType.CALL_RINGING,
        EventType.CALL_ANSWERED,
        EventType.CALL_ENDED,
        EventType.CALL_MISSED,
        EventType.CALL_UNKNOWN_CALLER,
    ):

        async def h(data, *, db, _et=et):
            seen.append(str(_et))

        handlers[et] = h
        event_bus.subscribe(et, h)

    def stop():
        for et, h in handlers.items():
            event_bus.unsubscribe(et, h)

    return seen, stop


@pytest.mark.asyncio
async def test_stale_events_never_move_a_call_back(db_session: AsyncSession, test_clinic):
    """Re-delivered / out-of-order CTI events are no-ops on a later state.

    A ``call.ringing`` retried after the call ended used to set it back to
    ringing (it reappeared in the live view and the pop); a repeated event
    was published again.
    """
    settings = await _settings(db_session, test_clinic.id)
    for ev in ("call.ringing", "call.answered", "call.ended"):
        await TelephonyService.ingest_event(
            db_session, settings, _event(ev, call_id="c-r", duration_seconds=40)
        )
    seen, stop = _capture_bus()
    try:
        for ev in ("call.ringing", "call.answered", "call.ended", "call.missed"):
            row = await TelephonyService.ingest_event(
                db_session, settings, _event(ev, call_id="c-r", duration_seconds=99)
            )
            assert row.status == "ended", ev
        assert row.duration_seconds == 40
        active = await TelephonyService.active_calls(db_session, test_clinic.id)
        assert "c-r" not in [c.call_id for c in active]

        # An answered call does not go back to ringing; a repeated event
        # on the current state is not published again.
        for ev in ("call.ringing", "call.answered"):
            await TelephonyService.ingest_event(db_session, settings, _event(ev, call_id="c-s"))
        before = list(seen)
        for ev in ("call.ringing", "call.answered"):
            row = await TelephonyService.ingest_event(
                db_session, settings, _event(ev, call_id="c-s")
            )
            assert row.status == "answered", ev
        assert seen == before
    finally:
        stop()
    assert seen.count("call.ringing") == 1  # c-s only, never c-r again
    assert "call.ended" not in seen and "call.missed" not in seen


@pytest.mark.asyncio
async def test_late_answered_turns_a_missed_call_into_an_answered_ended_one(
    db_session: AsyncSession, test_clinic
):
    """``ended`` delivered before ``answered``: the late answer is recorded
    on the finished call (missed -> ended) instead of reopening it."""
    settings = await _settings(db_session, test_clinic.id)
    await TelephonyService.ingest_event(db_session, settings, _event("call.ringing", call_id="c-l"))
    row = await TelephonyService.ingest_event(
        db_session, settings, _event("call.ended", call_id="c-l", duration_seconds=40)
    )
    assert row.status == "missed"
    ended_at = row.ended_at

    seen, stop = _capture_bus()
    try:
        row = await TelephonyService.ingest_event(
            db_session, settings, _event("call.answered", call_id="c-l")
        )
        assert row.status == "ended"
        assert row.answered_at is not None
        assert row.ended_at == ended_at
        assert row.duration_seconds == 40
        # A second copy of the late answer changes nothing.
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.answered", call_id="c-l")
        )
    finally:
        stop()
    assert seen == ["call.answered"]
    active = await TelephonyService.active_calls(db_session, test_clinic.id)
    assert "c-l" not in [c.call_id for c in active]


@pytest.mark.asyncio
async def test_unusable_event_is_ignored(db_session: AsyncSession, test_clinic):
    settings = await _settings(db_session, test_clinic.id)
    assert (
        await TelephonyService.ingest_event(db_session, settings, {"event": "call.exotic"}) is None
    )
    assert (
        await TelephonyService.ingest_event(
            db_session, settings, _event("call.ringing", call_id="")
        )
        is None
    )


@pytest.mark.asyncio
async def test_unknown_caller_event_published(db_session: AsyncSession, test_clinic):
    from app.core.events import EventType, event_bus

    settings = await _settings(db_session, test_clinic.id)
    seen: list[dict] = []

    async def capture(data, *, db):
        seen.append(data)

    event_bus.subscribe(EventType.CALL_UNKNOWN_CALLER, capture)
    try:
        row = await TelephonyService.ingest_event(
            db_session, settings, _event("call.ringing", call_id="c-3", from_number="+34999888777")
        )
        assert row.patient_id is None
        assert len(seen) == 1
        assert seen[0]["call_log_id"] == str(row.id)
    finally:
        event_bus.unsubscribe(EventType.CALL_UNKNOWN_CALLER, capture)


@pytest.mark.asyncio
async def test_first_event_race_adopts_winner_row(
    db_session: AsyncSession, test_clinic, monkeypatch
):
    """Two simultaneous first events of one call: the loser of the unique
    constraint must adopt the winner's row instead of raising."""
    from sqlalchemy import text

    settings = await _settings(db_session, test_clinic.id)

    original = TelephonyService.match_patient

    async def match_and_race(db, clinic_id, number, **kwargs):
        # Simulate the concurrent writer landing between our SELECT (which
        # found nothing) and our INSERT: the row exists by flush time.
        await db.execute(
            text(
                "INSERT INTO telephony_call_logs "
                "(id, clinic_id, provider, call_id, direction, from_number, status, "
                " created_at, updated_at) "
                "VALUES (gen_random_uuid(), :clinic, 'webhook', 'c-race', 'inbound', "
                " '+34600112233', 'ringing', now(), now())"
            ),
            {"clinic": str(clinic_id)},
        )
        return await original(db, clinic_id, number, **kwargs)

    monkeypatch.setattr(TelephonyService, "match_patient", match_and_race)
    row = await TelephonyService.ingest_event(
        db_session, settings, _event("call.answered", call_id="c-race")
    )
    assert row is not None
    assert row.call_id == "c-race"
    assert row.status == "answered"  # the update still applied to the winner's row

    from sqlalchemy import func, select

    from app.modules.telephony.models import CallLog

    count = (
        await db_session.execute(
            select(func.count()).select_from(CallLog).where(CallLog.call_id == "c-race")
        )
    ).scalar_one()
    assert count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "caller",
    [
        "+447600112233",  # UK mobile whose last nine digits are a Spanish patient's
        "203456",  # an internal extension: six digits, the tail of a patient's number
    ],
)
async def test_a_different_number_with_the_same_tail_links_nobody(
    db_session: AsyncSession, test_clinic, caller: str
):
    """The match is confirmed on the whole normalized number (#973).

    The module contract says SQL narrows on the last digits and Python
    confirms on the full normalized value, but the Python step re-checked
    the same nine-digit tail, so any number sharing it put that patient's
    record on screen.
    """
    settings = await _settings(db_session, test_clinic.id)
    await _patient(db_session, test_clinic.id, phone="+34 600 112 233")
    await _patient(db_session, test_clinic.id, phone="+34 910 203 456", first="Eva")

    row = await TelephonyService.ingest_event(
        db_session, settings, _event("call.ringing", call_id=f"t-{caller}", from_number=caller)
    )
    assert row.patient_id is None


@pytest.mark.asyncio
async def test_the_same_number_in_another_format_still_matches(
    db_session: AsyncSession, test_clinic
):
    settings = await _settings(db_session, test_clinic.id)
    patient = await _patient(db_session, test_clinic.id, phone="0034 600-11-22-33")
    row = await TelephonyService.ingest_event(
        db_session, settings, _event("call.ringing", call_id="fmt-1", from_number="600112233")
    )
    assert row.patient_id == patient.id


@pytest.mark.asyncio
async def test_outbound_call_matches_the_called_patient(db_session: AsyncSession, test_clinic):
    """An outbound call is matched on the number dialled, not the clinic's line (#964).

    ``from_number`` of an outbound call is the clinic's own number, so the
    call used to link nobody (or whichever patient record held the
    clinic's number) and was announced as an unknown caller.
    """
    from app.core.events import EventType, event_bus

    settings = await _settings(db_session, test_clinic.id)
    patient = await _patient(db_session, test_clinic.id, phone="600112233")
    await _patient(db_session, test_clinic.id, phone="910000000", first="Front", last="Desk")

    unknown: list[dict] = []

    async def record(data, *, db):
        unknown.append(data)

    event_bus.subscribe(EventType.CALL_UNKNOWN_CALLER, record)
    try:
        row = await TelephonyService.ingest_event(
            db_session,
            settings,
            _event(
                "call.ringing",
                call_id="out-1",
                direction="outbound",
                from_number="+34910000000",
                to_number="600 11 22 33",
            ),
        )
        assert row.patient_id == patient.id

        # Dialling a number no patient holds is not an "unknown caller".
        row = await TelephonyService.ingest_event(
            db_session,
            settings,
            _event(
                "call.ringing",
                call_id="out-2",
                direction="outbound",
                from_number="+34910000000",
                to_number="+34699999999",
            ),
        )
        assert row.patient_id is None
        assert unknown == []
    finally:
        event_bus.unsubscribe(EventType.CALL_UNKNOWN_CALLER, record)
