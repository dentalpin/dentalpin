"""GDPR erasure: the patient's number on their call log follows the erasure.

Each call row stores the far-end number (``from_number`` inbound,
``to_number`` outbound) next to the matched ``patient_id``. Without a
``telephony`` contributor ``GET /telephony/calls`` still lists a number
the erasure reported as erased. Rows are anonymised, not deleted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.email.encryption import encrypt_password
from app.core.erasure.registry import erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.patients.models import Patient
from app.modules.telephony import TelephonyModule
from app.modules.telephony.erasure import ERASED_PLACEHOLDER
from app.modules.telephony.models import TelephonySettings
from app.modules.telephony.service import TelephonyService

CLINIC_LINE = "+34910000000"


@pytest_asyncio.fixture
async def telephony_registered() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active module's contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(TelephonyModule())
    yield
    erasure_registry.clear()


async def _calls(db: AsyncSession, clinic_id):
    """One inbound and one outbound call with the patient, via the ingest path."""
    settings = TelephonySettings(
        clinic_id=clinic_id,
        signing_secret_encrypted=encrypt_password("tel_secret"),
        default_country="ES",
        is_active=True,
    )
    db.add(settings)
    await db.flush()
    inbound = await TelephonyService.ingest_event(
        db,
        settings,
        {
            "event": "call.ringing",
            "call_id": "in-1",
            "direction": "inbound",
            "from_number": "+34666123456",
            "to_number": CLINIC_LINE,
        },
    )
    outbound = await TelephonyService.ingest_event(
        db,
        settings,
        {
            "event": "call.ringing",
            "call_id": "out-1",
            "direction": "outbound",
            "from_number": CLINIC_LINE,
            "to_number": "666 12 34 56",
        },
    )
    await db.commit()
    return inbound, outbound


async def _erase(db: AsyncSession, clinic: Clinic, patient: Patient, categories: list[str]):
    for cat in categories:
        await RetentionService.create(
            db, clinic.id, RetentionPolicyCreate(data_category=cat, retention_years=0)
        )
    return await ErasureService.execute(
        db, clinic.id, patient_id=patient.id, categories=categories, rationale="Art.17"
    )


@pytest.mark.asyncio
async def test_phone_erasure_anonymises_the_patients_call_log(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    telephony_registered: None,
):
    inbound, outbound = await _calls(db_session, test_clinic.id)
    assert inbound.patient_id == outbound.patient_id == test_patient.id

    result = await _erase(db_session, test_clinic, test_patient, ["phone"])

    assert {c.scope: c.status for c in result.coverage}.get("telephony") == "erased"
    await db_session.refresh(inbound)
    await db_session.refresh(outbound)
    # The patient's end is replaced; the clinic's own line stays.
    assert (inbound.from_number, inbound.to_number) == (ERASED_PLACEHOLDER, CLINIC_LINE)
    assert (outbound.from_number, outbound.to_number) == (CLINIC_LINE, ERASED_PLACEHOLDER)
    # Anonymised, not deleted: the call still happened.
    assert inbound.status == "ringing"
    assert inbound.patient_id == test_patient.id


@pytest.mark.asyncio
async def test_email_only_erasure_leaves_the_call_log(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    telephony_registered: None,
):
    inbound, _ = await _calls(db_session, test_clinic.id)

    result = await _erase(db_session, test_clinic, test_patient, ["email"])

    assert {c.scope: c.status for c in result.coverage}.get("telephony") == "not_applicable"
    await db_session.refresh(inbound)
    assert inbound.from_number == "+34666123456"


@pytest.mark.asyncio
async def test_erasure_leaves_other_callers_alone(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    telephony_registered: None,
):
    settings = TelephonySettings(
        clinic_id=test_clinic.id,
        signing_secret_encrypted=encrypt_password("tel_secret"),
        default_country="ES",
        is_active=True,
    )
    db_session.add(settings)
    await db_session.flush()
    unknown = await TelephonyService.ingest_event(
        db_session,
        settings,
        {"event": "call.ringing", "call_id": "x-1", "from_number": "+34999888777"},
    )
    await db_session.commit()

    await _erase(db_session, test_clinic, test_patient, ["phone"])

    await db_session.refresh(unknown)
    assert unknown.from_number == "+34999888777"
