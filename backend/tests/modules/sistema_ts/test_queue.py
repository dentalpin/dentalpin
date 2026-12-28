"""Worker: accepted / rejected / transport failure / credential pause."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.database import async_session_maker
from app.modules.sistema_ts.models import SistemaTsDocument, SistemaTsPatientOpposition
from app.modules.sistema_ts.services import submission_queue as q
from app.modules.sistema_ts.services import ts_client
from app.modules.sistema_ts.services.documents import queue_variazioni_for_patient

from ._fixtures import make_clinic, make_invoice, make_patient

OK = ts_client.TsResponse(esito=0, protocollo="15120210394302801", raw="<ok/>")
BAD = ts_client.TsResponse(
    esito=1,
    protocollo=None,
    messages=[{"codice": "E01", "descrizione": "CF non valido", "tipo": "E"}],
    raw="<bad/>",
)


@pytest.mark.asyncio
async def test_tick_syncs_and_sends(db_session, monkeypatch):
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()
    sent = []

    async def fake_send(xml, *, environment, username, password, timeout=30.0):
        sent.append((environment, username, password))
        return OK

    monkeypatch.setattr(ts_client, "send", fake_send)
    counters = await q.process_clinic(db_session, clinic.id)
    assert counters == {"queued": 1, "accepted": 1, "rejected": 0, "failed": 0}
    assert sent == [("test", "PROVAX00X00X000Y", "Salve123")]
    doc = (await db_session.execute(select(SistemaTsDocument))).scalar_one()
    assert (
        doc.state == "accepted"
        and doc.protocollo == "15120210394302801"
        and doc.request_xml
        and doc.response_xml == "<ok/>"
    )


@pytest.mark.asyncio
async def test_rejection_is_terminal_with_messages(db_session, monkeypatch):
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()

    async def fake_send(*a, **k):
        return BAD

    monkeypatch.setattr(ts_client, "send", fake_send)
    counters = await q.process_clinic(db_session, clinic.id)
    assert counters["rejected"] == 1
    doc = (await db_session.execute(select(SistemaTsDocument))).scalar_one()
    assert (
        doc.state == "rejected"
        and "E01" in doc.error_message
        and doc.messages[0]["codice"] == "E01"
    )


@pytest.mark.asyncio
async def test_transport_failure_backs_off_and_bad_credentials_pause(db_session, monkeypatch):
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()

    async def boom(*a, **k):
        raise ts_client.TsClientError("HTTP: timeout")

    monkeypatch.setattr(ts_client, "send", boom)
    counters = await q.process_clinic(db_session, clinic.id)
    assert counters["failed"] == 1
    doc = (await db_session.execute(select(SistemaTsDocument))).scalar_one()
    assert doc.state == "pending" and doc.attempts == 1 and doc.next_attempt_at is not None
    await db_session.refresh(settings)
    assert settings.next_send_after is None  # a timeout does not pause the clinic

    async def denied(*a, **k):
        raise ts_client.TsClientError("HTTP 401: credenziali Sistema TS rifiutate")

    doc.next_attempt_at = None
    await db_session.commit()
    monkeypatch.setattr(ts_client, "send", denied)
    await q.process_clinic(db_session, clinic.id)
    await db_session.refresh(settings)
    assert settings.next_send_after is not None and "credenziali" in settings.last_error


@pytest.mark.asyncio
async def test_disabled_clinic_is_inert(db_session, monkeypatch):
    clinic, user, settings = await make_clinic(db_session, enabled=False)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()

    async def never(*a, **k):
        raise AssertionError("must not send")

    monkeypatch.setattr(ts_client, "send", never)
    assert await q.process_clinic(db_session, clinic.id) == {
        "queued": 0,
        "accepted": 0,
        "rejected": 0,
        "failed": 0,
    }


@pytest.mark.asyncio
async def test_switch_to_production_files_what_the_test_service_accepted(db_session, monkeypatch):
    """A test acceptance is not a filing (#1792)."""
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    invoice = await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()
    sent = []

    async def fake_send(xml, *, environment, username, password, timeout=30.0):
        sent.append(environment)
        return OK

    monkeypatch.setattr(ts_client, "send", fake_send)
    await q.process_clinic(db_session, clinic.id)
    # A credit note of an invoice that production has not heard of yet waits.
    await make_invoice(
        db_session,
        clinic,
        user,
        patient,
        number="R/2026/0001",
        status="issued",
        lines=(("Visita", "-60.00", 0.0),),
        credit_note_for=invoice.id,
    )
    # Queued for the test service, still unsent at the switch: must not reach production.
    late = SistemaTsDocument(
        clinic_id=clinic.id,
        invoice_id=invoice.id,
        patient_id=patient.id,
        operation="variazione",
        p_iva="01234567897",
        data_emissione=invoice.issue_date,
        dispositivo="1",
        num_documento=invoice.invoice_number,
        total_amount=invoice.total,
        voci=[],
        state="pending",
        environment="test",
        created_at=datetime.now(UTC),
    )
    db_session.add(late)
    settings.environment = "prod"
    await db_session.commit()

    await q.process_clinic(db_session, clinic.id)
    await q.process_clinic(db_session, clinic.id)
    await q.process_clinic(db_session, clinic.id)  # nothing left: no duplicates
    assert sent == ["test", "prod", "prod"]
    rows = (
        await db_session.execute(
            select(
                SistemaTsDocument.operation, SistemaTsDocument.environment, SistemaTsDocument.state
            ).order_by(SistemaTsDocument.created_at)
        )
    ).all()
    assert [tuple(r) for r in rows] == [
        ("inserimento", "test", "accepted"),
        ("variazione", "test", "pending"),
        ("inserimento", "prod", "accepted"),
        ("rimborso", "prod", "accepted"),
    ]


@pytest.mark.asyncio
async def test_document_stuck_in_sending_is_sent_after_a_restart(db_session, monkeypatch):
    """The state is committed before the network call; a restart there stranded it (#1792)."""
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()

    class Killed(BaseException):
        pass

    async def killed(*a, **k):
        raise Killed

    monkeypatch.setattr(ts_client, "send", killed)
    with pytest.raises(Killed):
        await q.process_clinic(db_session, clinic.id)
    doc = (await db_session.execute(select(SistemaTsDocument))).scalar_one()
    assert doc.state == "sending"

    calls = []

    async def fake_send(*a, **k):
        calls.append(1)
        return OK

    monkeypatch.setattr(ts_client, "send", fake_send)
    # Just sent: another worker may still be waiting for the answer.
    await q.process_clinic(db_session, clinic.id)
    assert calls == []

    doc.sent_at = datetime.now(UTC) - timedelta(minutes=11)
    await db_session.commit()
    await q.process_clinic(db_session, clinic.id)
    await db_session.refresh(doc)
    assert calls == [1] and doc.state == "accepted" and doc.attempts == 2


def _already_present(code: str) -> ts_client.TsResponse:
    return ts_client.TsResponse(
        esito=1,
        protocollo=None,
        messages=[{"codice": code, "descrizione": "GIA' PRESENTE", "tipo": "E"}],
        raw="<dup/>",
    )


async def _filed_with_a_test_label(db_session, monkeypatch):
    """Earlier versions sent a document queued in test to production after the
    switch and left its ``test`` label (#1792)."""
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    invoice = await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()

    async def accept(*a, **k):
        return OK

    monkeypatch.setattr(ts_client, "send", accept)
    await q.process_clinic(db_session, clinic.id)
    settings.environment = "prod"
    await db_session.commit()

    async def production(xml, **k):
        if "inserimento" in xml.lower():
            return _already_present("S017")
        return OK

    monkeypatch.setattr(ts_client, "send", production)
    await q.process_clinic(db_session, clinic.id)
    return clinic, user, settings, patient, invoice


async def _production_states(db_session):
    rows = await db_session.execute(
        select(SistemaTsDocument.operation, SistemaTsDocument.state)
        .where(SistemaTsDocument.environment == "prod")
        .order_by(SistemaTsDocument.created_at)
    )
    return [tuple(r) for r in rows]


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["cancellazione", "rimborso", "variazione"])
async def test_a_document_already_filed_can_still_be_changed(db_session, monkeypatch, operation):
    clinic, user, settings, patient, invoice = await _filed_with_a_test_label(
        db_session, monkeypatch
    )
    assert await _production_states(db_session) == [("inserimento", "accepted_with_warnings")]
    doc = await db_session.scalar(
        select(SistemaTsDocument).where(SistemaTsDocument.environment == "prod")
    )
    assert doc.messages[0]["codice"] == "S017" and doc.error_message is None

    if operation == "cancellazione":
        invoice.status = "voided"
    elif operation == "rimborso":
        await make_invoice(
            db_session,
            clinic,
            user,
            patient,
            number="R/2026/0001",
            status="issued",
            lines=(("Visita", "-60.00", 0.0),),
            credit_note_for=invoice.id,
        )
    else:
        db_session.add(
            SistemaTsPatientOpposition(
                clinic_id=clinic.id, patient_id=patient.id, opposed_since=date(2026, 3, 6)
            )
        )
        await db_session.flush()
        assert await queue_variazioni_for_patient(db_session, settings, patient.id) == 1
    await db_session.commit()
    await q.process_clinic(db_session, clinic.id)
    assert (await _production_states(db_session))[1:] == [(operation, "accepted")]


@pytest.mark.asyncio
@pytest.mark.parametrize("opposed", [True, False])
async def test_a_filed_copy_is_corrected_when_the_patient_is_opposed(
    db_session, monkeypatch, opposed
):
    """The copy already filed may be from before the opposition."""
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    if opposed:
        db_session.add(
            SistemaTsPatientOpposition(
                clinic_id=clinic.id, patient_id=patient.id, opposed_since=date(2026, 3, 6)
            )
        )
    settings.environment = "prod"
    await db_session.commit()

    async def production(xml, **k):
        return _already_present("S017") if "inserimento" in xml.lower() else OK

    monkeypatch.setattr(ts_client, "send", production)
    for _ in range(3):
        await q.process_clinic(db_session, clinic.id)
    assert await _production_states(db_session) == [
        ("inserimento", "accepted_with_warnings"),
        *([("variazione", "accepted")] if opposed else []),
    ]


@pytest.mark.parametrize(
    ("operation", "codes", "state"),
    [
        ("inserimento", ["S017"], "accepted_with_warnings"),
        ("rimborso", ["S023"], "accepted_with_warnings"),
        ("inserimento", ["S017", "S012"], "rejected"),
        ("variazione", ["S017"], "rejected"),
        ("inserimento", ["S023"], "rejected"),
        ("inserimento", [], "rejected"),
    ],
)
def test_only_already_present_alone_counts_as_filed(operation, codes, state):
    doc = SistemaTsDocument(operation=operation)
    messages = [{"codice": c, "descrizione": "x", "tipo": "E"} for c in codes]
    assert q._apply_response(doc, ts_client.TsResponse(1, None, messages, "<x/>")) == state


@pytest.mark.parametrize("esito", [0, 2, 1])
def test_an_accepted_document_drops_the_error_of_an_earlier_attempt(esito):
    doc = SistemaTsDocument(operation="inserimento", error_message="HTTP: timeout")
    messages = [{"codice": "S017", "descrizione": "x", "tipo": "E"}] if esito == 1 else []
    state = q._apply_response(doc, ts_client.TsResponse(esito, None, messages, "<x/>"))
    assert state.startswith("accepted") and doc.error_message is None


def _opposition(clinic, patient):
    return SistemaTsPatientOpposition(
        clinic_id=clinic.id, patient_id=patient.id, opposed_since=date(2026, 3, 10)
    )


async def _documents(db_session):
    return (
        (await db_session.execute(select(SistemaTsDocument).order_by(SistemaTsDocument.created_at)))
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_opposition_recorded_after_a_rejection_applies_to_the_retry(db_session, monkeypatch):
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    await db_session.commit()
    sent = []
    answers = [BAD, OK, OK]

    async def fake_send(xml, **kwargs):
        sent.append(xml)
        return answers.pop(0)

    monkeypatch.setattr(ts_client, "send", fake_send)
    await q.process_clinic(db_session, clinic.id)
    assert "cfCittadino" in sent[0]

    opposition = _opposition(clinic, patient)
    db_session.add(opposition)
    (doc,) = await _documents(db_session)
    doc.state = "pending"
    await db_session.commit()
    await q.process_clinic(db_session, clinic.id)
    assert "cfCittadino" not in sent[1]
    assert "<doc:flagOpposizione>1</doc:flagOpposizione>" in sent[1]
    assert [(d.operation, d.flag_opposizione) for d in await _documents(db_session)] == [
        ("inserimento", True)
    ]

    # Revoked, then recorded again before the variazione goes out.
    opposition.revoked_at = date(2026, 3, 11)
    await db_session.flush()
    assert await queue_variazioni_for_patient(db_session, settings, patient.id) == 1
    opposition.revoked_at = None
    await db_session.flush()
    assert await queue_variazioni_for_patient(db_session, settings, patient.id) == 0
    await db_session.commit()
    await q.process_clinic(db_session, clinic.id)
    assert "cfCittadino" not in sent[2]


@pytest.mark.asyncio
async def test_a_filed_document_with_another_opposition_gets_one_variazione(
    db_session, monkeypatch
):
    clinic, user, settings = await make_clinic(db_session)
    patient = await make_patient(db_session, clinic)
    await make_invoice(db_session, clinic, user, patient)
    clinic_id, patient_id = clinic.id, patient.id
    await db_session.commit()
    sent = []
    answers = [OK, BAD]

    async def fake_send(xml, **kwargs):
        sent.append(xml)
        if len(sent) == 1:  # reception records the opposition during the send
            async with async_session_maker() as other:
                other.add(_opposition(clinic, patient))
                assert await queue_variazioni_for_patient(other, settings, patient_id) == 0
                await other.commit()
        return answers.pop(0)

    monkeypatch.setattr(ts_client, "send", fake_send)
    await q.process_clinic(db_session, clinic_id)
    (first,) = await _documents(db_session)
    assert (first.state, first.flag_opposizione) == ("accepted", False)
    assert "cfCittadino" in sent[0]

    assert (await q.process_clinic(db_session, clinic_id))["queued"] == 1
    first, correction = await _documents(db_session)
    assert (correction.operation, correction.refers_to_id) == ("variazione", first.id)
    assert "cfCittadino" not in sent[1]

    # Refused: it waits for staff instead of being queued again on every tick.
    assert correction.state == "rejected"
    assert (await q.process_clinic(db_session, clinic_id))["queued"] == 0

    correction.state = "accepted"
    await db_session.commit()
    assert (await q.process_clinic(db_session, clinic_id))["queued"] == 0
