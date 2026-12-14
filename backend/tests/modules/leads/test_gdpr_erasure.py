"""GDPR erasure: a converted lead's phone/email follow the patient's erasure.

The erasure blanks the patient's contact fields, then pulls every
registered contributor. A converted lead keeps its own copy of the phone
and email and points at the patient through ``patient_id``, so without a
``leads`` contributor ``GET /leads/{id}`` still shows what the run reported
as erased.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.erasure.registry import erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.leads import LeadsModule
from app.modules.leads.erasure import ERASED_PLACEHOLDER
from app.modules.leads.models import Lead
from app.modules.patients.models import Patient


@pytest_asyncio.fixture
async def leads_registered() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active module's contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(LeadsModule())
    yield
    erasure_registry.clear()


async def _lead(db: AsyncSession, clinic_id, *, patient_id=None, phone="+34666123456") -> Lead:
    lead = Lead(
        clinic_id=clinic_id,
        full_name="Test Patient",
        phone=phone,
        email="patient@test.com",
        motive="implant",
        status="converted" if patient_id else "new",
        patient_id=patient_id,
    )
    db.add(lead)
    await db.commit()
    return lead


async def _erase(db: AsyncSession, clinic: Clinic, patient: Patient, categories: list[str]):
    for cat in categories:
        await RetentionService.create(
            db, clinic.id, RetentionPolicyCreate(data_category=cat, retention_years=0)
        )
    return await ErasureService.execute(
        db, clinic.id, patient_id=patient.id, categories=categories, rationale="Art.17"
    )


@pytest.mark.asyncio
async def test_erasure_blanks_the_converted_leads_contacts(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, leads_registered: None
):
    lead = await _lead(db_session, test_clinic.id, patient_id=test_patient.id)
    # Same number, never converted: possibly someone else, so it stays.
    stranger = await _lead(db_session, test_clinic.id)

    result = await _erase(db_session, test_clinic, test_patient, ["email", "phone"])

    coverage = {c.scope: c.status for c in result.coverage}
    assert coverage.get("leads") == "erased"
    await db_session.refresh(lead)
    await db_session.refresh(stranger)
    assert (lead.phone, lead.email) == (ERASED_PLACEHOLDER, None)
    # The enquiry history stays: only the erased contact copies go.
    assert lead.full_name == "Test Patient"
    assert lead.status == "converted"
    assert lead.patient_id == test_patient.id
    assert (stranger.phone, stranger.email) == ("+34666123456", "patient@test.com")


@pytest.mark.asyncio
async def test_email_only_erasure_keeps_the_leads_phone(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, leads_registered: None
):
    lead = await _lead(db_session, test_clinic.id, patient_id=test_patient.id)

    result = await _erase(db_session, test_clinic, test_patient, ["email"])

    assert {c.scope: c.status for c in result.coverage}.get("leads") == "erased"
    await db_session.refresh(lead)
    assert (lead.phone, lead.email) == ("+34666123456", None)


@pytest.mark.asyncio
async def test_identity_only_erasure_is_not_applicable(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, leads_registered: None
):
    lead = await _lead(db_session, test_clinic.id, patient_id=test_patient.id)

    result = await _erase(db_session, test_clinic, test_patient, ["identity"])

    assert {c.scope: c.status for c in result.coverage}.get("leads") == "not_applicable"
    await db_session.refresh(lead)
    assert (lead.phone, lead.email) == ("+34666123456", "patient@test.com")


@pytest.mark.asyncio
async def test_erasure_without_a_policy_reports_retained(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, leads_registered: None
):
    lead = await _lead(db_session, test_clinic.id, patient_id=test_patient.id)

    # No retention policy: the run keeps both categories.
    result = await ErasureService.execute(
        db_session, test_clinic.id, patient_id=test_patient.id, categories=["phone"], rationale=None
    )

    assert {c.scope: c.status for c in result.coverage}.get("leads") == "retained"
    await db_session.refresh(lead)
    assert lead.phone == "+34666123456"
