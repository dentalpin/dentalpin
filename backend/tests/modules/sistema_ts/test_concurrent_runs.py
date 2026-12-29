"""Two runs for one clinic at the same time: the scheduled job and "send now" (#1972)."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.database import async_session_maker
from app.modules.sistema_ts.models import SistemaTsDocument
from app.modules.sistema_ts.services import submission_queue as q
from app.modules.sistema_ts.services import ts_client

from ._fixtures import make_clinic, make_invoice, make_patient

IDLE = {"queued": 0, "accepted": 0, "rejected": 0, "failed": 0}


async def _three_paid_invoices(db_session):
    clinic, user, _ = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    for n in range(3):
        await make_invoice(db_session, clinic, user, patient, number=f"FAC/2026/000{n + 1}")
    await db_session.commit()
    return clinic.id


async def _run(clinic_id):
    async with async_session_maker() as db:
        return await q.process_clinic(db, clinic_id)


async def _documents(db_session):
    rows = await db_session.execute(
        select(SistemaTsDocument.num_documento, SistemaTsDocument.state).order_by(
            SistemaTsDocument.num_documento
        )
    )
    return [tuple(r) for r in rows]


ALL_ACCEPTED = [(f"FAC/2026/000{n}", "accepted") for n in (1, 2, 3)]


class _Service:
    """Holds the first request open until ``release`` is set."""

    def __init__(self):
        self.sends = 0
        self.first_arrived = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, xml, **_):
        self.sends += 1
        if self.sends == 1:
            self.first_arrived.set()
            await self.release.wait()
        return ts_client.TsResponse(esito=0, protocollo="1", raw="<ok/>")


@pytest.fixture
def service(monkeypatch):
    service = _Service()
    monkeypatch.setattr(ts_client, "send", service.send)
    return service


async def _second_run_during_the_first_send(clinic_id, service):
    first = asyncio.create_task(_run(clinic_id))
    try:
        await asyncio.wait_for(service.first_arrived.wait(), 10)
        second = await asyncio.wait_for(_run(clinic_id), 10)
    finally:
        service.release.set()
        counters = await first
    return counters, second


@pytest.mark.asyncio
async def test_a_second_run_leaves_the_clinic_to_the_first(db_session, service):
    clinic_id = await _three_paid_invoices(db_session)
    first, second = await _second_run_during_the_first_send(clinic_id, service)
    assert service.sends == 3
    assert await _documents(db_session) == ALL_ACCEPTED
    assert first == {**IDLE, "queued": 3, "accepted": 3}
    assert second == IDLE


@pytest.mark.asyncio
async def test_two_syncs_do_not_queue_an_invoice_twice(db_session, monkeypatch, service):
    clinic_id = await _three_paid_invoices(db_session)
    service.release.set()
    synced, go_on = asyncio.Event(), asyncio.Event()
    real_sync = q.sync_clinic

    async def slow_first_sync(db, settings):
        counters = await real_sync(db, settings)
        if not synced.is_set():
            synced.set()
            await go_on.wait()  # not committed yet
        return counters

    monkeypatch.setattr(q, "sync_clinic", slow_first_sync)
    first = asyncio.create_task(_run(clinic_id))
    try:
        await asyncio.wait_for(synced.wait(), 10)
        await asyncio.wait_for(_run(clinic_id), 10)
    finally:
        go_on.set()
        await first
    assert await _documents(db_session) == ALL_ACCEPTED
    assert service.sends == 3


@pytest.mark.asyncio
async def test_each_document_is_claimed_right_before_it_is_sent(db_session, monkeypatch, service):
    """Also without the lock (its connection may be lost) nothing goes out twice."""

    @asynccontextmanager
    async def no_lock(clinic_id):
        yield True

    monkeypatch.setattr(q, "_clinic_lock", no_lock)
    clinic_id = await _three_paid_invoices(db_session)
    first, second = await _second_run_during_the_first_send(clinic_id, service)
    assert service.sends == 3
    assert await _documents(db_session) == ALL_ACCEPTED
    assert (first["accepted"], second["accepted"]) == (1, 2)


@pytest.mark.asyncio
async def test_a_cancelled_run_gives_the_lock_back(db_session, service):
    clinic_id = await _three_paid_invoices(db_session)
    first = asyncio.create_task(_run(clinic_id))
    await asyncio.wait_for(service.first_arrived.wait(), 10)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    # The document that was in flight waits for the ten-minute requeue.
    assert (await _run(clinic_id))["accepted"] == 2


async def _kill_lock_holder(db_session):
    rows = await db_session.execute(
        text(
            "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory'"
            " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        )
    )
    return len(rows.all())


@pytest.mark.asyncio
async def test_a_lost_lock_connection_does_not_fail_the_run(db_session, service):
    clinic_id = await _three_paid_invoices(db_session)
    first = asyncio.create_task(_run(clinic_id))
    try:
        await asyncio.wait_for(service.first_arrived.wait(), 10)
        killed = await _kill_lock_holder(db_session)
    finally:
        service.release.set()
        counters = await first
    assert killed == 1
    assert counters["accepted"] == 3
    assert (await _run(clinic_id)) == IDLE


@pytest.mark.asyncio
async def test_a_document_that_times_out_waits_for_the_next_run(db_session, monkeypatch):
    """A slow service outlasts the backoff; the newer documents still get their turn."""
    clinic_id = await _three_paid_invoices(db_session)

    async def timeout(*a, **k):
        raise ts_client.TsClientError("HTTP: timeout")

    monkeypatch.setattr(ts_client, "send", timeout)
    monkeypatch.setattr(q, "_backoff", lambda attempts: timedelta(0))
    assert (await _run(clinic_id))["failed"] == 3
    attempts = await db_session.execute(select(SistemaTsDocument.attempts))
    assert attempts.scalars().all() == [1, 1, 1]
