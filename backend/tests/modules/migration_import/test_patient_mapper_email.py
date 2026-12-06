"""PatientMapper — source emails go through the patients API validator (#1448).

``PatientService.create_patient`` does not validate, so a legacy address
such as ``juan@hotmail`` used to land in the row as-is. ``PatientUpdate``
validates ``email`` as ``EmailStr`` and the edit modal always sends it
back, so every later save of that patient answered 422.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic, User
from app.modules.migration_import.mappers.base import MapperContext, MappingResolver
from app.modules.migration_import.mappers.patient import PatientMapper
from app.modules.migration_import.models import ImportJob, ImportWarning
from app.modules.patients.models import Patient
from app.modules.patients.schemas import PatientUpdate


class _ClientHandle:
    """Minimal DPMF handle exposing ``client`` rows to the mapper."""

    def __init__(self, clients: dict[str, dict]) -> None:
        self._clients = clients

    def entity_counts(self) -> dict[str, int]:
        return {"client": len(self._clients)}

    def entity_iter(self, entity_type: str):
        assert entity_type == "client"
        for sid, payload in self._clients.items():
            yield (str(uuid4()), sid, "client", json.dumps(payload), None, None)


async def _import_patient(db_session, payload, *, raw=None, clients=None):
    clinic = Clinic(id=uuid4(), name="C", tax_id=f"B{uuid4().hex[:8]}")
    admin = User(
        id=uuid4(),
        email=f"admin-{uuid4().hex[:8]}@test.local",
        password_hash="x",
        first_name="A",
        last_name="A",
    )
    db_session.add_all([clinic, admin])
    await db_session.flush()
    job = ImportJob(
        clinic_id=clinic.id,
        created_by=admin.id,
        status="executing",
        original_filename="t.dpm",
        file_path="/tmp/t.dpm",
        file_size=0,
    )
    db_session.add(job)
    await db_session.flush()
    ctx = MapperContext(
        db=db_session,
        clinic_id=clinic.id,
        job_id=job.id,
        resolver=MappingResolver(db=db_session, clinic_id=clinic.id, job_id=job.id),
        import_fiscal_compliance=False,
        created_by=admin.id,
        handle=_ClientHandle(clients) if clients is not None else None,
    )
    patient_id = await PatientMapper().apply(
        ctx,
        entity_type="patient",
        payload={"given_name": "Juan", "family_name": "Pérez", **payload},
        raw=raw or {},
        canonical_uuid=str(uuid4()),
        source_id="10",
        source_system="gesden",
    )
    await db_session.flush()
    patient = (
        await db_session.execute(select(Patient).where(Patient.id == patient_id))
    ).scalar_one()
    warnings = (
        (
            await db_session.execute(
                select(ImportWarning).where(
                    ImportWarning.job_id == job.id,
                    ImportWarning.code == "patient.invalid_email",
                )
            )
        )
        .scalars()
        .all()
    )
    return patient, warnings


@pytest.mark.asyncio
async def test_invalid_patient_email_is_not_stored_and_warns(db_session) -> None:
    patient, warnings = await _import_patient(db_session, {"email": "juan@hotmail"})

    assert patient.email is None
    # The record stays editable: the edit modal sends the stored email back.
    PatientUpdate(email=patient.email, first_name=patient.first_name)
    assert len(warnings) == 1
    assert warnings[0].entity_type == "patient"
    assert warnings[0].source_id == "10"
    assert "juan@hotmail" in warnings[0].message


@pytest.mark.asyncio
async def test_valid_patient_email_is_stored_without_warning(db_session) -> None:
    patient, warnings = await _import_patient(db_session, {"email": " juan@example.com "})

    assert patient.email == "juan@example.com"
    assert warnings == []


@pytest.mark.asyncio
async def test_invalid_patient_email_falls_back_to_valid_client_email(db_session) -> None:
    patient, warnings = await _import_patient(
        db_session,
        {"email": "no tiene"},
        raw={"IdCliPac": 7},
        clients={"7": {"email": "juan@example.com"}},
    )

    assert patient.email == "juan@example.com"
    assert len(warnings) == 1
    assert "no tiene" in warnings[0].message


@pytest.mark.asyncio
async def test_invalid_client_fallback_email_is_not_stored(db_session) -> None:
    # Patient record has no email; the client mirror holds two addresses
    # in one field. Same text on both records warns only once.
    patient, warnings = await _import_patient(
        db_session,
        {},
        raw={"IdCliPac": 7},
        clients={"7": {"email": "a@example.com; b@example.com"}},
    )
    assert patient.email is None
    assert len(warnings) == 1

    patient, warnings = await _import_patient(
        db_session,
        {"email": "juan@hotmail"},
        raw={"IdCliPac": 8},
        clients={"8": {"email": "juan@hotmail"}},
    )
    assert patient.email is None
    assert len(warnings) == 1


@pytest.mark.asyncio
async def test_patient_import_preserves_address_and_distinct_secondary_phones(db_session) -> None:
    patient, _ = await _import_patient(
        db_session,
        {
            "given_name": "Test",
            "family_name": "Patient",
            "address_street": "Fictional 1",
            "address_postal_code": "28099",
            "address_city": "Fictional city",
            "address_province": "Fictional province",
            "address_country": "ES",
            "mobile_phone": "600000001",
            "phone": "900000001",
            "phone_secondary": "900000002",
            "other_phone": "+34900000001",
        },
    )
    assert patient.address == {
        "street": "Fictional 1",
        "postal_code": "28099",
        "city": "Fictional city",
        "province": "Fictional province",
        "country": "ES",
    }
    assert patient.phone == "600000001"
    assert patient.secondary_phones == [
        {"number": "900000001", "label": "Teléfono"},
        {"number": "900000002", "label": "Secundario"},
    ]
    validated = PatientUpdate(secondary_phones=patient.secondary_phones)
    assert len(validated.secondary_phones) == 2
