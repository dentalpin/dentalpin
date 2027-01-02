"""Names entered entirely in capitals are stored in name case.

``PatientService.create_patient`` / ``update_patient`` are the single write
path (forms, CSV, patient intake, online booking, lead conversion, agent
tools, importers), so one rule there covers all of them. Anything uncertain
is left exactly as typed; accents are never added.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patient_intake.service import tidied_contact
from app.modules.patients.names import normalize_person_name
from app.modules.patients.service import PatientService


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("GARCÍA LÓPEZ", "García López"),
        ("SMITH", "Smith"),
        ("MARIA DEL CARMEN", "Maria del Carmen"),  # particle lowercase, no accent invented
        ("DE LA CRUZ", "De la Cruz"),  # a particle that opens the name keeps its capital
        ("PUJOL I ROCA", "Pujol i Roca"),
        ("PÉREZ-REVERTE", "Pérez-Reverte"),
        ("O'BRIEN", "O'Brien"),
        ("D’ANGELO", "D’Angelo"),
        ("Mª LUISA", "Mª Luisa"),
        ("MCDONALD", "McDonald"),
        ("J.M. PEREZ", "J.M. Perez"),
        ("ANA MARIA II", "Ana Maria II"),
        ("ŁUKASZ", "Łukasz"),
    ],
)
def test_uppercase_names_are_tidied(raw: str, expected: str) -> None:
    assert normalize_person_name(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "García",  # already fine
        "García LÓPEZ",  # mixed: could be deliberate
        "McDonald",
        "JM",  # initials
        "NG",  # one or two letters
        "A",
        "VAN DER BERG",  # van/Van cannot be guessed
        "CLINICA DENTAL SL",  # not a person
        "ACME LTD",
        "ANA2",  # digits
        "SMITH & SONS",  # symbols
        "ИВАН",  # non-Latin script
        "李",
        "",
    ],
)
def test_uncertain_names_are_left_alone(raw: str) -> None:
    assert normalize_person_name(raw) == raw


def test_none_and_whitespace_survive() -> None:
    assert normalize_person_name(None) is None
    assert normalize_person_name("   ") == "   "
    assert normalize_person_name(" LOPEZ ") == " Lopez "


def test_tidied_contact_touches_only_names() -> None:
    contact = {"first_name": "ANA", "last_name": "GARCÍA", "national_id": "ABC", "phone": "600"}
    assert tidied_contact(contact) == {
        "first_name": "Ana",
        "last_name": "García",
        "national_id": "ABC",
        "phone": "600",
    }
    assert tidied_contact(None) is None
    assert tidied_contact({}) == {}


async def test_create_tidies_names(db_session: AsyncSession, test_clinic: Clinic) -> None:
    patient = await PatientService.create_patient(
        db_session, test_clinic.id, {"first_name": "ANA", "last_name": "GARCÍA LÓPEZ"}
    )
    assert (patient.first_name, patient.last_name) == ("Ana", "García López")


async def test_create_keeps_mixed_case_names(db_session: AsyncSession, test_clinic: Clinic) -> None:
    patient = await PatientService.create_patient(
        db_session, test_clinic.id, {"first_name": "Ana", "last_name": "McDONALD"}
    )
    assert (patient.first_name, patient.last_name) == ("Ana", "McDONALD")


async def test_update_tidies_a_new_uppercase_name(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    patient = await PatientService.create_patient(
        db_session, test_clinic.id, {"first_name": "Ana", "last_name": "Ruiz"}
    )
    await PatientService.update_patient(db_session, patient, {"last_name": "GARCÍA"})
    assert patient.last_name == "García"


async def test_update_respects_a_deliberate_case_change(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """Retyping the same name in capitals is a choice (an acronym): keep it."""
    patient = await PatientService.create_patient(
        db_session, test_clinic.id, {"first_name": "Ana", "last_name": "Ikea"}
    )
    await PatientService.update_patient(db_session, patient, {"last_name": "IKEA"})
    assert patient.last_name == "IKEA"


async def test_update_does_not_touch_an_unchanged_stored_name(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """An old all-caps record is not rewritten when another field is edited."""
    patient = await PatientService.create_patient(
        db_session, test_clinic.id, {"first_name": "Ana", "last_name": "Ruiz"}
    )
    patient.last_name = "GARCÍA"  # as an old import left it
    await db_session.flush()
    await PatientService.update_patient(
        db_session, patient, {"last_name": "GARCÍA", "phone": "600000000"}
    )
    assert patient.last_name == "GARCÍA"
    assert patient.phone == "600000000"
