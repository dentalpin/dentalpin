"""Intake from senders other than the website form (#1548).

A phone assistant, a chat or a call centre holds the same intake key as the
clinic's website. Three things change for them and are pinned here: the email
is optional, the sender may declare a ``source`` (which the recall note and
the lead card show), and an ``external_ref`` makes a retry safe — the same
reference never creates a second lead, and the answer never changes (D12).
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.leads.models import LEAD_SOURCES, Lead, LeadSettings
from app.modules.leads.recall_routing import _IDENTITY_LABELS, _SOURCE_IDENTITY_LABELS
from app.modules.leads.service import LeadIntakeKeyService, LeadIntakeService, LeadService
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall

from .conftest import make_clinic, make_patient

INTAKE = "/api/v1/leads/public/intake"
LEADS = "/api/v1/leads/"
ACK = {"data": {"received": True}, "message": None}

# What a phone assistant sends: no email, the channel, and its own reference
# for this enquiry. A motive from a short administrative list and no free-text
# note, as agreed in #1548 — nothing clinical travels on this path.
CALL = {
    "full_name": "Lucía Prieto",
    "phone": "+34 655 444 333",
    "motive": "Pedir cita",
    "availability_days": ["mon", "tue"],
    "availability_slot": "afternoon",
    "source": "phone",
    "external_ref": "call-2026-12-22-0001",
}


async def _mint_key(db: AsyncSession, clinic_id) -> str:
    _, plaintext = await LeadIntakeKeyService.rotate(db, clinic_id)
    await db.commit()
    return plaintext


async def _leads(db: AsyncSession, clinic_id) -> list[Lead]:
    return list((await db.execute(select(Lead).where(Lead.clinic_id == clinic_id))).scalars())


async def _recalls(db: AsyncSession, patient_id) -> list[Recall]:
    return list((await db.execute(select(Recall).where(Recall.patient_id == patient_id))).scalars())


async def _day_count(db: AsyncSession, clinic_id) -> int:
    row = (
        await db.execute(select(LeadSettings).where(LeadSettings.clinic_id == clinic_id))
    ).scalar_one()
    await db.refresh(row)
    return int(row.day_count)


# ---------------------------------------------------------------------------
# Email optional, source and reference stored
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_without_email_becomes_a_lead_with_its_source(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, auth_headers: dict
):
    key = await _mint_key(db_session, test_clinic.id)

    response = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})

    assert response.status_code == 201, response.text
    assert response.json() == ACK
    leads = await _leads(db_session, test_clinic.id)
    assert len(leads) == 1
    assert leads[0].email is None
    assert leads[0].source == "phone"
    assert leads[0].external_ref == CALL["external_ref"]
    assert leads[0].availability_days == ["mon", "tue"]

    # The front desk sees where it came from; the sender's reference is
    # plumbing and stays out of the staff payload.
    listed = (await client.get(LEADS, headers=auth_headers)).json()["data"]
    assert listed[0]["source"] == "phone"
    assert listed[0]["email"] is None
    assert "external_ref" not in listed[0]


@pytest.mark.asyncio
async def test_the_website_form_contract_is_unchanged(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, auth_headers: dict
):
    """A website that sends what it always sent gets what it always got."""
    key = await _mint_key(db_session, test_clinic.id)
    web = {k: v for k, v in CALL.items() if k not in ("source", "external_ref")}
    web["email"] = "lucia@example.com"

    first = await client.post(INTAKE, json=web, headers={"X-Lead-Key": key})
    # No reference means no dedupe: a form posted twice is two enquiries,
    # exactly as before.
    second = await client.post(INTAKE, json=web, headers={"X-Lead-Key": key})

    assert first.status_code == second.status_code == 201
    leads = await _leads(db_session, test_clinic.id)
    assert len(leads) == 2
    assert {lead.source for lead in leads} == {None}
    assert {lead.external_ref for lead in leads} == {None}

    # A lead typed in by the front desk states no source either.
    manual = await client.post(
        LEADS,
        json={"full_name": "Ana Gil", "phone": "611222333", "motive": "Revisión"},
        headers=auth_headers,
    )
    assert manual.status_code == 201, manual.text
    assert manual.json()["data"]["lead"]["source"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("source", "fax"),  # not in LEAD_SOURCES
        ("source", ""),
        ("external_ref", ""),
        ("external_ref", "x" * 65),
        ("external_ref", "call 1"),  # no spaces: it travels in logs and URLs
        ("email", "not-an-email"),  # optional is not "anything goes"
    ],
)
async def test_bad_source_reference_or_email_is_422(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, field: str, value: str
):
    key = await _mint_key(db_session, test_clinic.id)

    response = await client.post(INTAKE, json={**CALL, field: value}, headers={"X-Lead-Key": key})

    assert response.status_code == 422
    assert await _leads(db_session, test_clinic.id) == []


def test_every_source_is_accepted_by_the_schema():
    """The schema Literal and the documented tuple must not drift."""
    from app.modules.leads.schemas import LeadIntakeCreate

    for source in LEAD_SOURCES:
        assert LeadIntakeCreate(**{**CALL, "source": source}).source == source


# ---------------------------------------------------------------------------
# Retries
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_retry_with_the_same_reference_creates_nothing(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic
):
    key = await _mint_key(db_session, test_clinic.id)

    first = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})
    retry = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})
    # Even with other data: the reference says it is the same enquiry, the
    # first delivery stands, and the answer does not turn into an oracle.
    changed = await client.post(
        INTAKE,
        json={**CALL, "full_name": "Otra Persona", "motive": "Otra cosa"},
        headers={"X-Lead-Key": key},
    )

    assert first.status_code == retry.status_code == changed.status_code == 201
    assert first.content == retry.content == changed.content
    leads = await _leads(db_session, test_clinic.id)
    assert len(leads) == 1
    assert leads[0].full_name == CALL["full_name"]
    assert leads[0].motive == CALL["motive"]
    # Every attempt still counts against the daily cap: the gauge measures
    # what reached the endpoint, not what was written.
    assert await _day_count(db_session, test_clinic.id) == 3


@pytest.mark.asyncio
async def test_a_reference_is_unique_per_clinic_not_globally(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic
):
    other = await make_clinic(db_session)
    key = await _mint_key(db_session, test_clinic.id)
    other_key = await _mint_key(db_session, other.id)

    mine = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})
    theirs = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": other_key})

    assert mine.status_code == theirs.status_code == 201
    assert len(await _leads(db_session, test_clinic.id)) == 1
    assert len(await _leads(db_session, other.id)) == 1


@pytest.mark.asyncio
async def test_a_retry_after_conversion_does_not_queue_a_call_back(
    db_session: AsyncSession, test_clinic: Clinic
):
    """The reference is checked before the patient match.

    Once the lead is a patient, the same phone *matches* — so a late retry
    that went to the match first would queue a "call today" for somebody the
    clinic has already spoken to and registered.
    """
    created = await LeadIntakeService.route(db_session, test_clinic.id, CALL, recommended_by=None)
    assert created.lead is not None
    _, patient = await LeadService.convert(
        db_session,
        test_clinic.id,
        created.lead,
        {"first_name": "Lucía", "last_name": "Prieto", "phone": CALL["phone"]},
    )
    await db_session.commit()

    retry = await LeadIntakeService.route(db_session, test_clinic.id, CALL, recommended_by=None)
    await db_session.commit()

    assert retry.outcome == "already_received"
    assert retry.lead is not None and retry.lead.id == created.lead.id
    assert len(await _leads(db_session, test_clinic.id)) == 1
    assert await _recalls(db_session, patient.id) == []


@pytest.mark.asyncio
async def test_two_deliveries_racing_on_one_reference_leave_one_lead(
    client: AsyncClient,
    db_session: AsyncSession,
    test_clinic: Clinic,
    monkeypatch: pytest.MonkeyPatch,
):
    """Both pass the lookup; the unique index decides; the loser is a retry.

    Simulated by blinding the first lookup of the second delivery — which is
    what a concurrent transaction that has not committed yet looks like. The
    loser must answer 201 like any retry (never a 500), and its attempt must
    still be counted: the savepoint keeps the daily counter alive.
    """
    key = await _mint_key(db_session, test_clinic.id)
    assert (await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})).status_code == 201

    real_lookup = LeadService.get_by_external_ref
    calls = {"n": 0}

    async def blind_once(db, clinic_id, external_ref):
        calls["n"] += 1
        if calls["n"] == 1:
            return None
        return await real_lookup(db, clinic_id, external_ref)

    monkeypatch.setattr(LeadService, "get_by_external_ref", staticmethod(blind_once))

    loser = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})

    assert loser.status_code == 201, loser.text
    assert loser.json() == ACK
    assert calls["n"] == 2  # blinded once, then found the winner's row
    assert len(await _leads(db_session, test_clinic.id)) == 1
    assert await _day_count(db_session, test_clinic.id) == 2


# ---------------------------------------------------------------------------
# Known patient: the call-back, its note and the identical answer
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_call_from_a_patient_queues_one_call_back_however_often_it_is_retried(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic
):
    """A matched enquiry writes no lead, so there is no row to hold the
    reference: the retry is absorbed by the recall dedupe instead — same
    recall, and the identical note block is not appended twice."""
    patient = await make_patient(db_session, test_clinic.id, phone="655444333", email=None)
    key = await _mint_key(db_session, test_clinic.id)

    first = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})
    retry = await client.post(INTAKE, json=CALL, headers={"X-Lead-Key": key})

    assert first.status_code == retry.status_code == 201
    # D12 holds for a caller too: same body as for somebody new.
    assert first.json() == retry.json() == ACK
    assert await _leads(db_session, test_clinic.id) == []
    recalls = await _recalls(db_session, patient.id)
    assert len(recalls) == 1
    note = recalls[0].reason_note or ""
    assert "---" not in note
    assert note.count(CALL["motive"]) == 1


@pytest.mark.asyncio
async def test_the_note_names_the_channel_the_enquiry_came_by(
    db_session: AsyncSession, test_clinic: Clinic
):
    """ "Web form" on a phone call would send the front desk looking for a
    form that does not exist. No email was given, so none is printed."""
    patient = await make_patient(db_session, test_clinic.id, phone="655444333", email=None)
    test_clinic.settings = {**(test_clinic.settings or {}), "communication_language": "en"}
    await db_session.commit()

    await LeadIntakeService.route(db_session, test_clinic.id, CALL, recommended_by=None)
    await db_session.commit()

    note = (await _recalls(db_session, patient.id))[0].reason_note or ""
    assert note.startswith("Phone — submitted as: Lucía Prieto · +34 655 444 333\n\n")
    assert "Web form" not in note
    assert "None" not in note
    assert CALL["motive"] in note


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source,label",
    [
        (None, "Formulario web — enviado como"),
        ("web", "Formulario web — enviado como"),
        ("phone", "Teléfono — enviado como"),
        ("chat", "Chat — enviado como"),
        ("other", "Otro canal — enviado como"),
    ],
)
async def test_each_source_has_its_label_and_no_source_keeps_the_old_one(
    db_session: AsyncSession, test_clinic: Clinic, source: str | None, label: str
):
    patient = await make_patient(db_session, test_clinic.id, phone="655444333", email=None)
    enquiry = {**CALL, "source": source, "external_ref": None}

    await LeadIntakeService.route(db_session, test_clinic.id, enquiry, recommended_by=None)
    await db_session.commit()

    note = (await _recalls(db_session, patient.id))[0].reason_note or ""
    assert note.startswith(f"{label}: Lucía Prieto")


def test_source_labels_cover_every_source_and_every_host_locale():
    """Same guard as the web-form label: a new locale, or a new source, must
    not silently fall back inside a stored note."""
    from app.core.pdf_locales import PDF_LOCALES

    assert set(_SOURCE_IDENTITY_LABELS) == set(LEAD_SOURCES) - {"web"}
    for source, labels in _SOURCE_IDENTITY_LABELS.items():
        assert set(labels) == set(PDF_LOCALES), source
        assert all(label.strip() for label in labels.values()), source
        # Only the channel differs from the web-form label of that language.
        for locale, label in labels.items():
            tail = _IDENTITY_LABELS[locale].split(" — ", 1)[1]
            assert label.endswith(f" — {tail}"), (source, locale)


# ---------------------------------------------------------------------------
# Erasure
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_erasure_also_drops_the_senders_reference(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    """The reference points at a record of the person outside DentalPin."""
    from app.modules.leads.erasure import LeadsErasureContributor

    lead = Lead(
        clinic_id=test_clinic.id,
        full_name="Test Patient",
        phone="+34666123456",
        motive="implant",
        status="converted",
        patient_id=test_patient.id,
        source="phone",
        external_ref="call-77",
    )
    db_session.add(lead)
    await db_session.commit()

    coverage = await LeadsErasureContributor().erase(
        test_clinic.id, test_patient.id, ["phone"], [], db_session
    )
    await db_session.commit()
    await db_session.refresh(lead)

    assert coverage.status == "erased"
    assert lead.external_ref is None
    # Where it came from is not personal data and the history keeps it.
    assert lead.source == "phone"
