"""Worker: sync new documents, then send due ``pending`` rows one by one to
the Sistema TS synchronous service. One run per clinic at a time
(``_clinic_lock``); each row is claimed ``FOR UPDATE SKIP LOCKED`` right
before it is sent, and the session commits before the network call.
Transport errors back off
``min(120·2^(attempts-1), 3600)`` s up to ``max_attempts``; a credential
failure pauses the clinic ten minutes. Business rejections (esito 1) are
terminal ``rejected`` with the E messages for the admin, except the ones that
say the document is already filed. Every tick first
requeues rows a crash left in ``sending``."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email.encryption import decrypt_password
from app.database import engine

from ..models import SistemaTsDocument, SistemaTsSettings
from . import ts_client
from .documents import (
    DocumentError,
    build_request,
    queue_variazione_if_opposed,
    sync_clinic,
)

logger = logging.getLogger(__name__)

_BATCH = 20
# Far above the 30 s send timeout, so a send still in flight is never requeued.
_STUCK_AFTER = timedelta(minutes=10)


def credentials_ok(settings: SistemaTsSettings) -> bool:
    return bool(
        settings.username
        and settings.password_encrypted
        and settings.pincode_encrypted
        and settings.cf_proprietario
    )


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(120 * (2 ** max(attempts - 1, 0)), 3600))


@asynccontextmanager
async def _clinic_lock(clinic_id: UUID) -> AsyncIterator[bool]:
    """Yield whether this run is the only one for the clinic (#1972).

    The run commits between documents, so a transaction-level lock would be
    gone after the first one. This lock belongs to a connection of its own;
    Postgres drops it when that connection ends.
    """
    key = func.hashtextextended(f"sistema_ts:{clinic_id}", 0)
    async with engine.connect() as conn:
        # No transaction stays open while the documents are being sent.
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        locked: bool | None = None  # None: stopped before the answer arrived
        try:
            locked = await conn.scalar(select(func.pg_try_advisory_lock(key)))
            yield bool(locked)
        finally:
            if locked is not False:
                try:
                    await conn.execute(select(func.pg_advisory_unlock(key)))
                except BaseException as exc:
                    # Never give a connection that may still hold the lock
                    # back to the pool. A lost one has no lock any more, and
                    # the documents are already stored.
                    await conn.invalidate()
                    if not isinstance(exc, Exception):
                        raise
                    logger.warning("sistema_ts: lock connection lost for clinic %s", clinic_id)


async def _requeue_stuck(db: AsyncSession, clinic_id: UUID) -> None:
    """Put back documents a worker left in ``sending`` when it died between
    committing the state and storing the answer (#1792)."""
    result = await db.execute(
        update(SistemaTsDocument)
        .where(
            SistemaTsDocument.clinic_id == clinic_id,
            SistemaTsDocument.state == "sending",
            SistemaTsDocument.sent_at < datetime.now(UTC) - _STUCK_AFTER,
        )
        .values(state="pending", next_attempt_at=None)
    )
    await db.commit()
    if result.rowcount:
        logger.warning("sistema_ts: requeued %d documents stuck in 'sending'", result.rowcount)


async def _next_due(
    db: AsyncSession, clinic_id: UUID, environment: str, started: datetime
) -> SistemaTsDocument | None:
    """Claim the oldest document that was due when the run started, so one that
    times out is not tried again before the others had their turn. Its row
    stays locked until the next commit."""
    stmt = (
        select(SistemaTsDocument)
        .where(
            SistemaTsDocument.clinic_id == clinic_id,
            SistemaTsDocument.environment == environment,
            SistemaTsDocument.state == "pending",
            (SistemaTsDocument.next_attempt_at.is_(None))
            | (SistemaTsDocument.next_attempt_at <= started),
        )
        .order_by(SistemaTsDocument.created_at, SistemaTsDocument.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


# "Identificativo documento fiscale / documento di rimborso già presente" in
# the Sistema TS error table (v1.1). We send partita IVA, issue date, device
# and number as that identifier.
_ALREADY_FILED = {"inserimento": {"S017"}, "rimborso": {"S023"}}


def _already_filed(doc: SistemaTsDocument, resp: ts_client.TsResponse) -> bool:
    """The first copy was accepted but not recorded: its answer was lost, or it
    went out with a ``test`` label before #1792."""
    codes = {(m.get("codice") or "").strip().upper() for m in resp.blocking_messages}
    return bool(codes) and codes <= _ALREADY_FILED.get(doc.operation, set())


def _apply_response(doc: SistemaTsDocument, resp: ts_client.TsResponse) -> str:
    now = datetime.now(UTC)
    doc.response_xml = resp.raw
    doc.esito = resp.esito
    doc.messages = resp.messages or None
    doc.protocollo = resp.protocollo
    doc.error_message = None  # an earlier attempt may have failed
    if resp.esito == 0:
        doc.state = "accepted"
    elif resp.esito == 2 or _already_filed(doc, resp):
        doc.state = "accepted_with_warnings"
    else:
        doc.state = "rejected"
        doc.error_message = (
            "; ".join(f"{m.get('codice')}: {m.get('descrizione')}" for m in resp.blocking_messages)[
                :2000
            ]
            or "esitoChiamata=1"
        )
    doc.finished_at = now
    return doc.state


async def process_clinic(db: AsyncSession, clinic_id: UUID) -> dict[str, int]:
    async with _clinic_lock(clinic_id) as locked:
        if not locked:
            logger.debug("sistema_ts: clinic %s busy, skip", clinic_id)
            return {"queued": 0, "accepted": 0, "rejected": 0, "failed": 0}
        return await _process_locked(db, clinic_id)


async def _process_locked(db: AsyncSession, clinic_id: UUID) -> dict[str, int]:
    counters = {"queued": 0, "accepted": 0, "rejected": 0, "failed": 0}
    settings = (
        await db.execute(select(SistemaTsSettings).where(SistemaTsSettings.clinic_id == clinic_id))
    ).scalar_one_or_none()
    if settings is None or not settings.enabled or not credentials_ok(settings):
        return counters
    if settings.next_send_after and settings.next_send_after > datetime.now(UTC):
        return counters

    await _requeue_stuck(db, clinic_id)
    try:
        synced = await sync_clinic(db, settings)
        counters["queued"] = sum(n for name, n in synced.items() if name != "skipped")
        await db.commit()
    except DocumentError as exc:
        settings.last_error = str(exc)[:500]
        await db.commit()
        return counters

    password = decrypt_password(settings.password_encrypted)
    started = datetime.now(UTC)
    for _ in range(_BATCH):
        doc = await _next_due(db, clinic_id, settings.environment, started)
        if doc is None:
            break
        doc.attempts += 1
        doc.state = "sending"
        try:
            doc.request_xml = await build_request(db, settings, doc)
        except DocumentError as exc:
            doc.state = "rejected"
            doc.error_message = str(exc)[:500]
            doc.finished_at = datetime.now(UTC)
            counters["rejected"] += 1
            await db.commit()
            continue
        doc.sent_at = datetime.now(UTC)
        await db.commit()  # release the lock before the network call
        try:
            resp = await ts_client.send(
                doc.request_xml,
                environment=settings.environment,
                username=settings.username,
                password=password,
            )
        except ts_client.TsClientError as exc:
            doc.error_message = str(exc)[:500]
            if doc.attempts >= doc.max_attempts:
                doc.state = "failed"
                doc.finished_at = datetime.now(UTC)
            else:
                doc.state = "pending"
                doc.next_attempt_at = datetime.now(UTC) + _backoff(doc.attempts)
            counters["failed"] += 1
            settings.last_error = f"Sistema TS: {exc}"[:500]
            if "credenziali" in str(exc):
                settings.next_send_after = datetime.now(UTC) + timedelta(minutes=10)
            await db.commit()
            if settings.next_send_after:
                return counters
            continue
        settings.last_response_at = datetime.now(UTC)
        settings.last_error = None
        state = _apply_response(doc, resp)
        counters["accepted" if state.startswith("accepted") else "rejected"] += 1
        if doc.operation == "inserimento" and _already_filed(doc, resp):
            await queue_variazione_if_opposed(db, settings, doc)
        await db.commit()
    return counters


async def process_all(session_maker) -> dict[str, int]:
    totals = {"queued": 0, "accepted": 0, "rejected": 0, "failed": 0}
    async with session_maker() as db:
        clinic_ids = list(
            (
                await db.execute(
                    select(SistemaTsSettings.clinic_id).where(SistemaTsSettings.enabled.is_(True))
                )
            )
            .scalars()
            .all()
        )
    for clinic_id in clinic_ids:
        async with session_maker() as db:
            try:
                counters = await process_clinic(db, clinic_id)
            except Exception:  # noqa: BLE001 - one clinic must not stop the others
                logger.exception("sistema_ts: tick failed for clinic %s", clinic_id)
                continue
        for k, v in counters.items():
            totals[k] += v
    return totals
