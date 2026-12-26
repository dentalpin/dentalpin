"""Tablet link: request, view, sign, review. Synthetic data only."""

import base64
import io
from datetime import date

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select

from app.config import settings
from app.modules.patient_intake.models import Intake

BASE = "/api/v1/patient_intake"


def signature() -> str:
    img = Image.new("RGBA", (200, 80), (255, 255, 255, 0))
    ImageDraw.Draw(img).line((10, 60, 100, 10, 190, 60), fill=(0, 0, 0, 255), width=4)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def answers(**contact):
    return {
        "contact": {"first_name": "Lucia", "last_name": "Ejemplo Prueba", **contact},
        "health": {
            "context": {"is_on_anticoagulants": True},
            "allergies": [{"name": "Penicilina", "type": "medication"}],
            "diseases": [
                {"name": "Hipertensión", "type": "cardiovascular", "treatment": "Enalapril"}
            ],
            "medications": [{"name": "Enalapril"}],
            "extras": {"mouthguard": False, "periodic_checkups": True},
        },
        "acknowledged_notice": True,
    }


@pytest.fixture
async def staff(client, auth_headers, test_clinic, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")
    return {**auth_headers, "X-Clinic-Id": str(test_clinic.id)}


async def test_full_flow_from_request_to_review(client, staff, test_patient, db_session):
    # No form yet: asking for data explains it instead of failing silently.
    missing = await client.post(
        f"{BASE}/intakes/request", headers=staff, json={"patient_id": str(test_patient.id)}
    )
    assert missing.status_code == 409
    assert (await client.post(f"{BASE}/forms/default", headers=staff, json={})).status_code == 201
    assert (await client.post(f"{BASE}/forms/default", headers=staff, json={})).status_code == 409

    issued = await client.post(
        f"{BASE}/intakes/request", headers=staff, json={"patient_id": str(test_patient.id)}
    )
    assert issued.status_code == 201, issued.text
    data = issued.json()["data"]
    assert data["url"].startswith("https://clinic.example/p/intake#")
    assert data["qr_data_url"].startswith("data:image/png;base64,")
    token = data["url"].split("#", 1)[1]
    bearer = {"Authorization": f"Bearer {token}"}

    view = await client.get(f"{BASE}/public/intakes/current", headers=bearer)
    assert view.status_code == 200
    shown = view.json()["data"]
    # A first visit shows only the minimal record, never the rest of the file.
    assert shown["prefill"] == {
        "first_name": "Test",
        "last_name": "Patient",
        "phone": test_patient.phone,
    }
    assert "email" not in shown["prefill"]
    assert (await client.get(f"{BASE}/public/intakes/current")).status_code == 404

    body = {
        "answers": answers(email="lucia@example.com", date_of_birth="1991-04-12"),
        "signer_name": "Lucia Ejemplo Prueba",
        "signature": signature(),
    }
    blank = await client.post(
        f"{BASE}/public/intakes/current/submit",
        headers=bearer,
        json={**body, "signature": "data:image/png;base64,AAAA"},
    )
    assert blank.status_code == 422
    done = await client.post(f"{BASE}/public/intakes/current/submit", headers=bearer, json=body)
    assert done.status_code == 200, done.text
    # The link works once.
    assert (
        await client.post(f"{BASE}/public/intakes/current/submit", headers=bearer, json=body)
    ).status_code == 404
    assert (await client.get(f"{BASE}/public/intakes/current", headers=bearer)).status_code == 404

    # Nothing reached the record yet.
    await db_session.refresh(test_patient)
    assert test_patient.email == "patient@test.com"
    intake = await db_session.scalar(select(Intake).where(Intake.id == data["id"]))
    assert intake.evidence["signer_name"] == "Lucia Ejemplo Prueba"
    assert intake.answers["choices"] == {}

    pending = await client.get(f"{BASE}/pending/admin", headers=staff)
    assert [row["patient_name"] for row in pending.json()["data"]] == ["Test Patient"]
    detail = (await client.get(f"{BASE}/intakes/{data['id']}/admin", headers=staff)).json()["data"]
    assert detail["current"]["email"] == "patient@test.com"
    assert detail["contact"]["email"] == "lucia@example.com"
    assert "signature" not in str(detail["evidence"])

    applied = await client.post(
        f"{BASE}/intakes/{data['id']}/admin",
        headers=staff,
        json={"fields": ["email", "date_of_birth"]},
    )
    assert applied.status_code == 204, applied.text
    await db_session.refresh(test_patient)
    assert test_patient.email == "lucia@example.com"
    assert test_patient.date_of_birth == date(1991, 4, 12)
    assert test_patient.first_name == "Test"  # not selected: untouched
    assert (await client.get(f"{BASE}/pending/admin", headers=staff)).json()["data"] == []

    clinical = await client.get(f"{BASE}/pending/clinical", headers=staff)
    assert len(clinical.json()["data"]) == 1
    reviewed = await client.post(
        f"{BASE}/intakes/{data['id']}/clinical",
        headers=staff,
        json={
            "fields": ["is_on_anticoagulants"],
            "allergies": {"0": "critical"},
            "diseases": {"0": {"is_controlled": True, "is_critical": False}},
        },
    )
    assert reviewed.status_code == 204, reviewed.text
    from app.modules.patients_clinical.service import PatientsClinicalService as Clinical

    diseases = await Clinical.list_systemic_diseases(
        db_session, test_patient.clinic_id, test_patient.id
    )
    assert [(d.name, d.medications, d.type) for d in diseases] == [
        ("Hipertensión", "Enalapril", "cardiovascular")
    ]


async def test_minor_needs_a_verified_representative(client, staff, test_patient, db_session):
    await client.post(f"{BASE}/forms/default", headers=staff, json={})
    test_patient.date_of_birth = date(2018, 2, 3)
    await db_session.commit()
    refused = await client.post(
        f"{BASE}/intakes/request", headers=staff, json={"patient_id": str(test_patient.id)}
    )
    assert refused.status_code == 422
    issued = await client.post(
        f"{BASE}/intakes/request",
        headers=staff,
        json={
            "patient_id": str(test_patient.id),
            "verified_representative": {"name": "Elena Prueba Ejemplo", "relationship": "guardian"},
        },
    )
    token = issued.json()["data"]["url"].split("#", 1)[1]
    bearer = {"Authorization": f"Bearer {token}"}
    body = {"answers": answers(), "signer_name": "Otra Persona", "signature": signature()}
    wrong = await client.post(f"{BASE}/public/intakes/current/submit", headers=bearer, json=body)
    assert wrong.status_code == 422
    body["signer_name"] = "elena prueba ejemplo"
    ok = await client.post(f"{BASE}/public/intakes/current/submit", headers=bearer, json=body)
    assert ok.status_code == 200


async def test_update_mode_shows_the_current_record(client, staff, test_patient):
    await client.post(f"{BASE}/forms/default", headers=staff, json={})
    issued = await client.post(
        f"{BASE}/intakes/request",
        headers=staff,
        json={"patient_id": str(test_patient.id), "mode": "update"},
    )
    token = issued.json()["data"]["url"].split("#", 1)[1]
    view = await client.get(
        f"{BASE}/public/intakes/current", headers={"Authorization": f"Bearer {token}"}
    )
    assert view.json()["data"]["prefill"]["email"] == "patient@test.com"


def test_default_privacy_notice_uses_clinic_data_and_asks_no_consent():
    from types import SimpleNamespace

    from app.modules.patient_intake.defaults import clinic_identity, privacy_notice_es

    clinic = SimpleNamespace(
        name="Clinica Ejemplo",
        tax_id="B00000000",
        address={"street": "Calle Ejemplo 1", "postal_code": "28000", "city": "Madrid"},
        email="privacidad@example.com",
        settings={},
    )
    controller, contact = clinic_identity(clinic)
    assert (
        controller
        == "Clinica Ejemplo, NIF B00000000, con domicilio en Calle Ejemplo 1, 28000 Madrid"
    )
    assert contact == "privacidad@example.com"
    notice = privacy_notice_es(controller, contact, "dpd@example.com")
    assert "Responsable del tratamiento: Clinica Ejemplo" in notice
    assert "Delegado de protección de datos: dpd@example.com" in notice
    assert "9.2.h" in notice and "consentimiento" not in notice.lower()


async def test_default_form_suggestion_and_custom_identity(client, staff):
    suggestion = await client.get(f"{BASE}/forms/default-suggestion", headers=staff)
    assert suggestion.status_code == 200
    assert suggestion.json()["data"].keys() == {"controller", "contact", "dpo"}
    body = {
        "controller": "Responsable de prueba, NIF X",
        "contact": "a@example.com",
        "dpo": "d@example.com",
    }
    assert (await client.post(f"{BASE}/forms/default", headers=staff, json=body)).status_code == 201
    forms = (await client.get(f"{BASE}/forms", headers=staff)).json()["data"]
    assert forms and forms[0]["locale"] == "es"


async def _submit(client, staff, patient_id, body):
    await client.post(f"{BASE}/forms/default", headers=staff, json={})
    issued = await client.post(
        f"{BASE}/intakes/request", headers=staff, json={"patient_id": str(patient_id)}
    )
    assert issued.status_code == 201, issued.text
    data = issued.json()["data"]
    token = data["url"].split("#", 1)[1]
    done = await client.post(
        f"{BASE}/public/intakes/current/submit",
        headers={"Authorization": f"Bearer {token}"},
        json=body,
    )
    assert done.status_code == 200, done.text
    return data["id"]


async def test_profession_and_address_travel_to_review_and_record(
    client, staff, test_patient, db_session
):
    contact = {
        "profession": "Disenadora",
        "address": {"street": "Calle Ejemplo 1", "postal_code": "28000", "city": "Madrid"},
    }
    body = {
        "answers": answers(**contact),
        "signer_name": "Lucia Ejemplo Prueba",
        "signature": signature(),
    }
    intake_id = await _submit(client, staff, test_patient.id, body)
    detail = (await client.get(f"{BASE}/intakes/{intake_id}/admin", headers=staff)).json()["data"]
    assert detail["contact"]["profession"] == "Disenadora"
    assert detail["contact"]["address"]["street"] == "Calle Ejemplo 1"
    applied = await client.post(
        f"{BASE}/intakes/{intake_id}/admin",
        headers=staff,
        json={"fields": ["profession", "address"]},
    )
    assert applied.status_code == 204, applied.text
    await db_session.refresh(test_patient)
    assert test_patient.profession == "Disenadora"
    assert test_patient.address["street"] == "Calle Ejemplo 1"
    assert test_patient.address["city"] == "Madrid"


async def test_review_without_changes_can_be_closed(client, staff, test_patient):
    body = {"answers": answers(), "signer_name": "Lucia", "signature": signature()}
    body["answers"]["health"] = {"extras": {"answered_no": ["Asma"]}}
    intake_id = await _submit(client, staff, test_patient.id, body)
    closed = await client.post(
        f"{BASE}/intakes/{intake_id}/admin", headers=staff, json={"fields": []}
    )
    assert closed.status_code == 204, closed.text
    closed = await client.post(
        f"{BASE}/intakes/{intake_id}/clinical", headers=staff, json={"fields": []}
    )
    assert closed.status_code == 204, closed.text
    for scope in ("admin", "clinical"):
        pending = await client.get(f"{BASE}/pending/{scope}", headers=staff)
        assert pending.json()["data"] == []


async def test_discard_only_the_pending_part(client, staff, test_patient, db_session):
    body = {"answers": answers(), "signer_name": "Lucia", "signature": signature()}
    intake_id = await _submit(client, staff, test_patient.id, body)
    # Reception accepts the contact half; the doctor then discards only health.
    assert (
        await client.post(f"{BASE}/intakes/{intake_id}/admin", headers=staff, json={"fields": []})
    ).status_code == 204
    dropped = await client.post(f"{BASE}/intakes/{intake_id}/discard-clinical", headers=staff)
    assert dropped.status_code == 204, dropped.text
    intake = await db_session.scalar(select(Intake).where(Intake.id == intake_id))
    await db_session.refresh(intake)
    assert intake.discarded_at is None
    assert intake.administrative_review.get("discarded") is None
    assert intake.clinical_review["discarded"] is True
    # A part that was already reviewed cannot be discarded.
    again = await client.post(f"{BASE}/intakes/{intake_id}/discard", headers=staff)
    assert again.status_code == 409

    # Health accepted first: reception can still discard its own half.
    second = await _submit(client, staff, test_patient.id, body)
    assert (
        await client.post(f"{BASE}/intakes/{second}/clinical", headers=staff, json={"fields": []})
    ).status_code == 204
    assert (await client.post(f"{BASE}/intakes/{second}/discard", headers=staff)).status_code == 204
    other = await db_session.scalar(select(Intake).where(Intake.id == second))
    await db_session.refresh(other)
    assert other.discarded_at is None
    assert other.administrative_review["discarded"] is True
    assert other.clinical_review.get("discarded") is None

    # An untouched submission is dropped whole by reception.
    third = await _submit(client, staff, test_patient.id, body)
    assert (await client.post(f"{BASE}/intakes/{third}/discard", headers=staff)).status_code == 204
    gone = await db_session.scalar(select(Intake).where(Intake.id == third))
    await db_session.refresh(gone)
    assert gone.discarded_at is not None
