"""Names typed in capitals on the intake form are reviewed and applied in name case."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import ClinicMembership
from app.modules.patient_intake import service
from app.modules.patient_intake.schemas import AdministrativeReview, ClinicalReview, SignedAnswers
from app.modules.patients.models import Patient
from app.modules.patients_clinical.service import PatientsClinicalService as Clinical

from .test_intake import CONTACT, definition


def answers(first, last, allergy):
    return SignedAnswers.model_validate(
        {
            "contact": {**CONTACT, "first_name": first, "last_name": last},
            "health": {"context": {"is_smoker": False}, "allergies": [{"name": allergy}]},
            "acknowledged_notice": True,
            "choices": dict.fromkeys(service.PURPOSES, False),
        }
    )


async def _signed(db, clinic, user_id, patient, data, form=None):
    form = form or await service.publish_form(db, clinic.id, user_id, definition())
    intake = await service.issue(db, clinic, patient.id, form.id, user_id, None)
    await service.record_signed_submission(db, clinic.id, intake.id, data, datetime.now(UTC))
    return intake


@pytest.fixture
async def user_id(db_session, test_clinic):
    member = await db_session.scalar(
        select(ClinicMembership).where(ClinicMembership.clinic_id == test_clinic.id)
    )
    return member.user_id


async def test_two_patients_in_a_row_with_uppercase_names(db_session, test_clinic, user_id):
    """Both reviews apply (names tidied) and both clinical reviews still accept their own data."""
    db = db_session
    first = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="Old", last_name="One")
    second = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="Old", last_name="Two")
    db.add_all([first, second])
    await db.commit()
    form = await service.publish_form(db, test_clinic.id, user_id, definition())
    a = await _signed(db, test_clinic, user_id, first, answers("ANA", "GARCÍA LÓPEZ", "A1"), form)
    b = await _signed(db, test_clinic, user_id, second, answers("BEA", "RUIZ", "B1"), form)

    for intake, patient, name in (
        (a, first, ("Ana", "García López")),
        (b, second, ("Bea", "Ruiz")),
    ):
        await service.review_admin(
            db,
            test_clinic.id,
            intake.id,
            user_id,
            AdministrativeReview(fields={"first_name", "last_name"}),
        )
        assert (patient.first_name, patient.last_name) == name
        await service.review_clinical(
            db,
            test_clinic.id,
            intake.id,
            user_id,
            ClinicalReview(fields={"is_smoker"}, allergies={0: "medium"}),
        )
        assert len(await Clinical.list_allergies(db, test_clinic.id, patient.id)) == 1


async def test_uppercase_answer_equal_to_stored_name_is_not_a_change(
    db_session, test_clinic, user_id
):
    """ "GARCÍA" typed on the form vs "García" on the record: nothing to apply."""
    db = db_session
    patient = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="Ana", last_name="García")
    db.add(patient)
    await db.commit()
    intake = await _signed(db, test_clinic, user_id, patient, answers("ANA", "GARCÍA", "A1"))
    before = patient.updated_at
    await service.review_admin(
        db,
        test_clinic.id,
        intake.id,
        user_id,
        AdministrativeReview(fields={"first_name", "last_name"}),
    )
    assert (patient.first_name, patient.last_name) == ("Ana", "García")
    assert patient.updated_at == before
    assert service.tidied_contact({"first_name": "ANA", "last_name": "GARCÍA"}) == {
        "first_name": "Ana",
        "last_name": "García",
    }
