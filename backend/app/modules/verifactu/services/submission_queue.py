"""Drain pending VerifactuRecord rows and submit them to AEAT.

Called from a periodic APScheduler job (see ``tasks.py``). Per clinic
with ``enabled=true``:

1. Acquire a Postgres advisory lock keyed by clinic id, so two workers
   don't double-submit and break the hash chain.
2. Honour ``settings.next_send_after`` (AEAT-imposed back-pressure).
3. Take up to ``MAX_BATCH`` records in ``state in ('pending',
   'failed_transient')`` ordered by ``created_at``.
4. Wrap them in a SOAP envelope, submit via :mod:`aeat_client`.
5. Map every ``RespuestaLinea`` back to the originating record using
   ``IDFactura`` + ``CSV`` and update state, codes, timestamps.
6. Update ``settings.next_send_after`` from ``TiempoEsperaEnvio``.
7. On transport failure: mark records ``failed_transient`` and bump
   ``submission_attempt`` for exponential backoff.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.events import EventType, event_bus
from app.modules.billing.models import Invoice

from ..models import VerifactuCertificate, VerifactuRecord, VerifactuSettings
from . import aeat_client, encryption, error_messages, xml_builder
from .severity import severity_for

logger = logging.getLogger(__name__)

MAX_BATCH = 1000


async def _try_advisory_lock(db: AsyncSession, clinic_id) -> bool:
    """Acquire a session-scoped advisory lock keyed by clinic id."""

    result = await db.execute(
        text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"verifactu:{clinic_id}"},
    )
    return bool(result.scalar())


async def _active_certificate(db: AsyncSession, clinic_id) -> VerifactuCertificate | None:
    result = await db.execute(
        select(VerifactuCertificate).where(
            VerifactuCertificate.clinic_id == clinic_id,
            VerifactuCertificate.is_active.is_(True),
        )
    )
    return result.scalar_one_or_none()


async def _select_pending(db: AsyncSession, clinic_id, limit: int) -> list[VerifactuRecord]:
    result = await db.execute(
        select(VerifactuRecord)
        .where(
            VerifactuRecord.clinic_id == clinic_id,
            VerifactuRecord.state.in_(("pending", "failed_transient")),
        )
        .order_by(VerifactuRecord.created_at.asc())
        .limit(limit)
    )
    return list(result.scalars())


def _build_envelope(
    *,
    nif_emisor: str,
    nombre_razon_emisor: str,
    records: list[VerifactuRecord],
) -> str:
    return xml_builder.render_envelope(
        cabecera_obligado_nif=nif_emisor,
        cabecera_obligado_nombre=nombre_razon_emisor,
        registros_xml=[r.xml_payload for r in records if r.xml_payload],
    )


def _match_line(line: aeat_client.LineResponse, record: VerifactuRecord) -> bool:
    serie = line.id_factura.get("NumSerieFactura") or line.id_factura.get("NumSerieFacturaAnulada")
    if serie is None:
        return False
    return serie == record.serie_numero


# AEAT error 3000: "Registro de facturación duplicado".
_DUPLICATE = 3000
_ACCEPTED_DUPLICATE = {"Correcta": "accepted", "AceptadaConErrores": "accepted_with_errors"}


def _already_registered(line: aeat_client.LineResponse, record: VerifactuRecord) -> str | None:
    """State for a record AEAT took on an earlier send whose answer was lost.

    Only on a resend of the same XML (regenerating resets the counter): on a
    first send, a duplicate is another registration under our number.
    """
    if line.codigo_error != _DUPLICATE or record.submission_attempt < 2:
        return None
    return _ACCEPTED_DUPLICATE.get(line.estado_duplicado or "")


async def process_clinic(db: AsyncSession, clinic_id) -> int:
    """Drain pending records for a single clinic. Returns number processed."""

    if not await _try_advisory_lock(db, clinic_id):
        logger.debug("verifactu: clinic %s busy, skip", clinic_id)
        return 0

    settings_q = await db.execute(
        select(VerifactuSettings).where(VerifactuSettings.clinic_id == clinic_id)
    )
    settings = settings_q.scalar_one_or_none()
    if settings is None or not settings.enabled:
        return 0
    now = datetime.now(UTC)
    if settings.next_send_after is not None and now < settings.next_send_after:
        return 0

    cert = await _active_certificate(db, clinic_id)
    if cert is None:
        logger.warning("verifactu: clinic %s has no active certificate", clinic_id)
        return 0

    clinic_q = await db.execute(
        select(Clinic.tax_id, Clinic.legal_name, Clinic.name).where(Clinic.id == clinic_id)
    )
    clinic_row = clinic_q.first()
    if clinic_row is None or not (clinic_row[0] or "").strip():
        logger.warning("verifactu: clinic %s missing tax_id; cannot submit", clinic_id)
        return 0
    nif_emisor = clinic_row[0].strip().upper()
    nombre_razon_emisor = (clinic_row[1] or clinic_row[2] or "").strip()

    records = await _select_pending(db, clinic_id, MAX_BATCH)
    if not records:
        return 0

    for r in records:
        r.state = "sending"
        r.submission_attempt += 1
        r.last_attempt_at = now
    await db.flush()

    pfx_bytes = encryption.decrypt_bytes(cert.pfx_encrypted)
    pfx_password = encryption.decrypt_password(cert.password_encrypted)
    if pfx_bytes is None or pfx_password is None:
        logger.error("verifactu: clinic %s cert decryption failed", clinic_id)
        for r in records:
            r.state = "failed_transient"
        await db.flush()
        return 0

    envelope = _build_envelope(
        nif_emisor=nif_emisor,
        nombre_razon_emisor=nombre_razon_emisor,
        records=records,
    )

    try:
        response = await aeat_client.submit(
            environment=settings.environment,
            pfx_bytes=pfx_bytes,
            pfx_password=pfx_password,
            soap_envelope=envelope,
        )
    except aeat_client.AeatClientError as exc:
        logger.warning("verifactu: clinic %s transport error: %s", clinic_id, exc)
        # Surface the transport error to the user via the queue UI.
        # No AEAT response code is available here (the request never made
        # it past mTLS or returned non-2xx), so we only fill the
        # description and the raw response text when present. ``-1`` is
        # used as a sentinel marker so the UI can distinguish transport
        # failures from AEAT business rejections.
        message = str(exc)[:500]
        for r in records:
            r.state = "failed_transient"
            r.aeat_codigo_error = -1
            r.aeat_descripcion_error = message
        await db.flush()
        await db.commit()
        return 0
    finally:
        # Wipe in-memory secrets ASAP.
        del pfx_bytes
        del pfx_password

    settings.last_aeat_response_at = now
    if response.tiempo_espera_envio:
        settings.next_send_after = now + timedelta(seconds=response.tiempo_espera_envio)

    # Detect SOAP Fault responses (HTTP 200 + <env:Fault>). The
    # parse_response can't extract per-record lineas in that case, so
    # we lift the faultstring directly into ``aeat_descripcion_error``
    # for every record in the batch — otherwise the queue UI shows an
    # empty error and the user has no way to know what failed.
    fault_message: str | None = None
    if not response.lineas:
        try:
            from lxml import etree

            root = etree.fromstring(response.raw_xml.encode("utf-8"))
            fault_strings = root.xpath(".//*[local-name()='faultstring']/text()") or root.xpath(
                ".//*[local-name()='Reason']//text()"
            )
            if fault_strings:
                fault_message = str(fault_strings[0]).strip()[:500]
        except Exception:  # noqa: BLE001 — best-effort surfacing
            fault_message = None

    # Match responses to records.
    newly_rejected: list[VerifactuRecord] = []
    for r in records:
        line = next((ln for ln in response.lineas if _match_line(ln, r)), None)
        r.aeat_estado_envio = response.estado_envio
        r.aeat_response_xml = response.raw_xml
        if line is None:
            r.state = "failed_transient"
            if fault_message:
                r.aeat_codigo_error = -2
                r.aeat_descripcion_error = fault_message
            continue
        r.aeat_estado_registro = line.estado_registro
        r.aeat_codigo_error = line.codigo_error
        r.aeat_descripcion_error = line.descripcion_error
        r.aeat_csv = line.csv or response.csv
        r.aeat_timestamp_presentacion = response.timestamp_presentacion

        duplicate_state = _already_registered(line, r)
        if duplicate_state is not None:
            r.state = duplicate_state
            r.aeat_codigo_error = None
            r.aeat_descripcion_error = None
        elif line.estado_registro == "Correcto":
            r.state = "accepted"
        elif line.estado_registro == "AceptadoConErrores":
            r.state = "accepted_with_errors"
        elif line.estado_registro == "Incorrecto":
            r.state = "rejected"
            newly_rejected.append(r)
        else:
            r.state = "failed_transient"

        # Mirror state into Invoice.compliance_data so the invoice page
        # can render the banner / status without hitting the records API,
        # and so the generic compliance_severity filter on the billing
        # list endpoint sees a fresh value. Mirror for every terminal-ish
        # state, not just accepted — the badge/list want the truth even
        # for failed_transient + failed_validation.
        if r.state in (
            "accepted",
            "accepted_with_errors",
            "rejected",
            "failed_validation",
            "failed_transient",
        ):
            inv_q = await db.execute(select(Invoice).where(Invoice.id == r.invoice_id))
            inv = inv_q.scalar_one_or_none()
            if inv is not None:
                cd = dict(inv.compliance_data or {})
                es = dict(cd.get("ES") or {})
                es.update(
                    {
                        "csv": r.aeat_csv,
                        "submitted_at": (
                            r.aeat_timestamp_presentacion.isoformat()
                            if r.aeat_timestamp_presentacion
                            else None
                        ),
                        "state": r.state,
                        "error_code": r.aeat_codigo_error,
                        "error_message": r.aeat_descripcion_error,
                        "severity": severity_for(r.state, r.aeat_codigo_error),
                    }
                )
                cd["ES"] = es
                inv.compliance_data = cd

    await db.commit()

    # Notify subscribers (email handler in tasks.py) AFTER commit so the
    # rejected state is durable when handlers query the DB. ``publish``
    # awaits every subscriber to completion and swallows their errors.
    for r in newly_rejected:
        friendly = error_messages.friendly_error(r.aeat_codigo_error, r.aeat_descripcion_error)
        await event_bus.publish(
            EventType.VERIFACTU_RECORD_REJECTED,
            {
                "clinic_id": str(r.clinic_id),
                "invoice_id": str(r.invoice_id),
                "record_id": str(r.id),
                "serie_numero": r.serie_numero,
                "codigo_error": r.aeat_codigo_error,
                "descripcion_error": r.aeat_descripcion_error,
                "friendly_message": friendly["message"],
                "field": friendly["field"],
                "suggested_cta": friendly["suggested_cta"],
                "occurred_at": now.isoformat(),
            },
        )

    return len(records)


async def reap_stuck_sending(
    session_factory,
    *,
    threshold_minutes: int = 10,
) -> int:
    """Demote ``state='sending'`` records older than ``threshold_minutes`` to ``pending``.

    Records may be left in ``sending`` if a worker crashes mid-batch
    (between marking the rows and committing the AEAT response). The
    next 60 s tick won't pick them up because the selector only matches
    ``pending`` / ``failed_transient``. This bulk UPDATE rescues them.

    Returns the number of records demoted.
    """

    async with session_factory() as db:
        cutoff = datetime.now(UTC) - timedelta(minutes=threshold_minutes)
        stmt = (
            update(VerifactuRecord)
            .where(
                VerifactuRecord.state == "sending",
                VerifactuRecord.last_attempt_at.is_not(None),
                VerifactuRecord.last_attempt_at < cutoff,
            )
            .values(state="pending")
        )
        result = await db.execute(stmt)
        await db.commit()
        count = result.rowcount or 0
        if count:
            logger.info(
                "verifactu: reaped %d records stuck in 'sending' >%dm",
                count,
                threshold_minutes,
            )
        return count


async def process_all(session_factory) -> dict[str, int]:
    """Iterate clinics with ``enabled=True`` and process each."""

    async with session_factory() as db:
        clinics_q = await db.execute(
            select(VerifactuSettings.clinic_id).where(VerifactuSettings.enabled.is_(True))
        )
        clinic_ids = [row[0] for row in clinics_q.all()]

    counts: dict[str, int] = {}
    for cid in clinic_ids:
        async with session_factory() as db:
            try:
                counts[str(cid)] = await process_clinic(db, cid)
            except Exception as exc:  # noqa: BLE001
                logger.exception("verifactu: clinic %s process failed: %s", cid, exc)
                counts[str(cid)] = -1
    return counts
