"""Consents inbox (missing / pending / signed / revoked) and template-treatment links.

Synthetic data only. One definition drives the list, the counters and the badge:
every test that creates rows also checks the summary agrees with the list.
"""

from __future__ import annotations

import base64
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import event, select

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.rbac import invalidate_rbac_cache
from app.core.auth.service import create_access_token, hash_password
from app.core.patient_access import PatientAccessLog
from app.modules.agenda.models import Appointment
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.documents import DocumentsModule
from app.modules.documents.consent_inbox import match_catalog_items, normalize, resolve_period
from app.modules.documents.models import GeneratedDocument
from app.modules.patients.models import Patient

BASE = "/api/v1/documents"


def _signature() -> str:
    image = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    ImageDraw.Draw(image).line((2, 2, 35, 16), fill="black", width=2)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


async def make_link(client, headers, doc, purpose="sign"):
    response = await client.post(f"{BASE}/consents/{doc}/links?purpose={purpose}", headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]["token"]


async def sign(client, token, **fields):
    return await client.post(
        f"{BASE}/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={"signer_name": "Synthetic signer", "signature": _signature(), **fields},
    )


@pytest.fixture(autouse=True)
def synthetic_public_origin(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")


async def _item(db, clinic_id, code="ENDO-01", name="Endodoncia") -> TreatmentCatalogItem:
    category = TreatmentCategory(clinic_id=clinic_id, key=f"k{uuid4().hex[:6]}", names={"es": "C"})
    db.add(category)
    await db.flush()
    item = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=category.id,
        internal_code=code,
        names={"es": name},
        default_price=Decimal("100.00"),
        pricing_strategy="flat",
        treatment_scope="tooth",
    )
    db.add(item)
    await db.commit()
    return item


async def _professional(db, clinic_id, first="Marian") -> User:
    user = User(
        email=f"{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("TestPass1234"),
        first_name=first,
        last_name="Ejemplo",
        professional_id="28/1",
    )
    db.add(user)
    await db.flush()
    db.add(
        ClinicMembership(user_id=user.id, clinic_id=clinic_id, role="dentist", is_professional=True)
    )
    await db.commit()
    return user


async def _appointment(
    db, clinic_id, patient, professional, *, days=1, treatment="Endodoncia", status="scheduled"
) -> Appointment:
    start = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(
        days=days
    )
    appointment = Appointment(
        clinic_id=clinic_id,
        patient_id=patient.id if patient else None,
        professional_id=professional.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        treatment_type=treatment,
        status=status,
    )
    db.add(appointment)
    await db.commit()
    return appointment


async def _template(client, headers, title="Consentimiento de endodoncia", **extra) -> str:
    response = await client.post(
        f"{BASE}/consent-templates",
        headers=headers,
        json={"title": title, "body": "Texto de prueba", **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _link(client, headers, template_id, *items) -> None:
    response = await client.put(
        f"{BASE}/consent-templates/{template_id}/treatments",
        headers=headers,
        json={"catalog_item_ids": [str(i.id) for i in items]},
    )
    assert response.status_code == 200, response.text


async def _inbox(client, headers, status, **params):
    response = await client.get(
        f"{BASE}/consents/inbox", headers=headers, params={"status": status, **params}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _summary(client, headers, **params):
    response = await client.get(f"{BASE}/consents/inbox/summary", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _setup(client, auth_headers, db, clinic, patient):
    """Template linked to «Endodoncia» and a professional; returns (template_id, item, pro)."""
    pro = await _professional(db, clinic.id)
    item = await _item(db, clinic.id)
    template_id = await _template(client, auth_headers)
    await _link(client, auth_headers, template_id, item)
    return template_id, item, pro


async def _consent_for(client, headers, patient, template_id, professional) -> str:
    created = await client.post(
        f"{BASE}/consents",
        headers=headers,
        json={
            "patient_id": str(patient.id),
            "template_id": template_id,
            "professional_id": str(professional.id),
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]["id"]


def test_normalize_and_match_ignore_case_accents_and_spaces():
    item = uuid4()
    index = {normalize("Endodoncia"): {item}}
    assert normalize("  ENDODÓNCIA  ") == "endodoncia"
    assert match_catalog_items([], " endodóncia ", index) == {item}
    assert match_catalog_items([], "Limpieza", index) == set()
    other = uuid4()
    assert match_catalog_items([other], None, index) == {other}


async def test_missing_row_for_appointment_with_linked_treatment(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    await _appointment(db_session, test_clinic.id, test_patient, pro, treatment="  ENDODÓNCIA ")
    page = await _inbox(client, auth_headers, "missing")
    assert page["total"] == 1
    row = page["data"][0]
    assert row["template"]["id"] == template_id
    assert row["treatment"]["name"] == "Endodoncia"
    assert row["professional"]["name"] == "Marian Ejemplo"
    assert row["patient"]["id"] == str(test_patient.id)
    assert (await _summary(client, auth_headers))["missing"] == 1


async def test_signature_removes_missing_and_revocation_brings_it_back(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    await _appointment(db_session, test_clinic.id, test_patient, pro)
    doc = await _consent_for(client, auth_headers, test_patient, template_id, pro)

    # A pending draft leaves "missing" and shows up under "pending".
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0
    pending = await _inbox(client, auth_headers, "pending")
    assert [r["document"]["id"] for r in pending["data"]] == [doc]
    assert pending["data"][0]["document"]["link_state"] == "none"
    token = await make_link(client, auth_headers, doc)
    assert (await _inbox(client, auth_headers, "pending"))["data"][0]["document"][
        "link_state"
    ] == "valid"

    assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0
    assert (await _inbox(client, auth_headers, "pending"))["total"] == 0
    signed = await _inbox(client, auth_headers, "signed")
    assert signed["total"] == 1 and signed["data"][0]["document"]["id"] == doc
    assert signed["data"][0]["template"]["title"] == "Consentimiento de endodoncia"

    revoke = await make_link(client, auth_headers, doc, "revoke")
    assert (await sign(client, revoke, relationship_to_patient="patient")).status_code == 200
    assert (await _inbox(client, auth_headers, "signed"))["total"] == 0
    assert (await _inbox(client, auth_headers, "revoked"))["total"] == 1
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 1
    counts = await _summary(client, auth_headers)
    assert counts == {"missing": 1, "pending": 0, "signed": 0, "revoked": 1}


async def test_rows_that_must_not_exist(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    await _appointment(db_session, test_clinic.id, test_patient, pro, status="cancelled")
    await _appointment(db_session, test_clinic.id, None, pro)  # no patient
    await _appointment(db_session, test_clinic.id, test_patient, pro, treatment="Limpieza")
    await _appointment(db_session, test_clinic.id, test_patient, pro, treatment=None)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0

    await _appointment(db_session, test_clinic.id, test_patient, pro, days=2)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 1
    # Archived template: links stay but nothing is missing.
    await client.post(f"{BASE}/consent-templates/{template_id}/archive", headers=auth_headers)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0
    await client.post(f"{BASE}/consent-templates/{template_id}/unarchive", headers=auth_headers)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 1
    # Unlinked template: never missing.
    await _link(client, auth_headers, template_id)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0
    # Only "treatment" templates generate rows.
    other = await _template(client, auth_headers, "Protección de datos", purpose="data_protection")
    await _link(client, auth_headers, other, item)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0


async def test_period_filters_search_and_pagination(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    other_pro = await _professional(db_session, test_clinic.id, "Lucía")
    other_patient = Patient(
        clinic_id=test_clinic.id, first_name="Zoe", last_name="Sintética", status="active"
    )
    db_session.add(other_patient)
    await db_session.commit()
    await _appointment(db_session, test_clinic.id, test_patient, pro, days=1)
    await _appointment(db_session, test_clinic.id, other_patient, other_pro, days=3)
    await _appointment(db_session, test_clinic.id, test_patient, pro, days=20)  # outside default
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 2
    assert (await _summary(client, auth_headers))["missing"] == 2
    wide = await _inbox(
        client, auth_headers, "missing", to=str((datetime.now(UTC) + timedelta(days=30)).date())
    )
    assert wide["total"] == 3
    assert (await _inbox(client, auth_headers, "missing", q="zoe sint"))["total"] == 1
    assert (await _summary(client, auth_headers, q="zoe"))["missing"] == 1
    by_pro = await _inbox(client, auth_headers, "missing", professional_id=str(other_pro.id))
    assert [r["patient"]["name"] for r in by_pro["data"]] == ["Zoe Sintética"]
    first = await _inbox(client, auth_headers, "missing", page=1, page_size=1)
    second = await _inbox(client, auth_headers, "missing", page=2, page_size=1)
    assert first["total"] == second["total"] == 2
    assert first["data"][0]["key"] != second["data"][0]["key"]
    bad = await client.get(
        f"{BASE}/consents/inbox",
        headers=auth_headers,
        params={"status": "missing", "from": "2026-01-10", "to": "2026-01-01"},
    )
    assert bad.status_code == 422


async def test_template_links_roundtrip_counts_and_isolation(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    got = await client.get(
        f"{BASE}/consent-templates/{template_id}/treatments", headers=auth_headers
    )
    assert got.json()["data"] == [{"id": str(item.id), "name": "Endodoncia"}]
    await _consent_for(client, auth_headers, test_patient, template_id, pro)
    listing = (await client.get(f"{BASE}/consent-templates", headers=auth_headers)).json()["data"]
    row = next(t for t in listing if t["id"] == template_id)
    assert row["purpose"] == "treatment" and row["consents_count"] == 1
    assert row["treatments"][0]["name"] == "Endodoncia"

    other = Clinic(name="Otra clínica", tax_id="B00000000", timezone="UTC", settings={})
    db_session.add(other)
    await db_session.commit()
    foreign = await _item(db_session, other.id, "X-1", "Ajena")
    bad = await client.put(
        f"{BASE}/consent-templates/{template_id}/treatments",
        headers=auth_headers,
        json={"catalog_item_ids": [str(foreign.id)]},
    )
    assert bad.status_code == 422
    assert (
        await client.get(f"{BASE}/consent-templates/{template_id}/treatments", headers=auth_headers)
    ).json()["data"]
    missing_tpl = await client.get(
        f"{BASE}/consent-templates/{uuid4()}/treatments", headers=auth_headers
    )
    assert missing_tpl.status_code == 404
    purpose = await client.put(
        f"{BASE}/consent-templates/{template_id}",
        headers=auth_headers,
        json={"title": "T", "body": "B", "purpose": "whatsapp"},
    )
    assert purpose.json()["data"]["purpose"] == "whatsapp"
    invalid = await client.post(
        f"{BASE}/consent-templates",
        headers=auth_headers,
        json={"title": "T", "body": "B", "purpose": "x"},
    )
    assert invalid.status_code == 422


async def test_inbox_is_scoped_to_the_clinic(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    other = Clinic(name="Otra clínica", tax_id="B00000000", timezone="UTC", settings={})
    db_session.add(other)
    await db_session.flush()
    foreign_patient = Patient(
        clinic_id=other.id, first_name="Ajena", last_name="Otra", status="active"
    )
    db_session.add(foreign_patient)
    await db_session.commit()
    foreign_pro = await _professional(db_session, other.id, "Ajeno")
    await _appointment(db_session, other.id, foreign_patient, foreign_pro)
    assert (await _inbox(client, auth_headers, "missing"))["total"] == 0
    assert (await _summary(client, auth_headers))["missing"] == 0


async def test_preview_is_for_unsigned_drafts_and_marks_blanks(
    client, auth_headers, test_clinic, test_patient, db_session
):
    pro = await _professional(db_session, test_clinic.id)
    tpl = await client.post(
        f"{BASE}/consent-templates",
        headers=auth_headers,
        json={
            "title": "Endo",
            "body": "Pieza(s): {{ treatment_teeth }}\n\nPaciente {{ patient_name }}",
        },
    )
    doc = await _consent_for(client, auth_headers, test_patient, tpl.json()["data"]["id"], pro)
    preview = await client.get(f"{BASE}/consents/{doc}/preview", headers=auth_headers)
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    assert '<span class="consent-blank">————</span>' in data["body_html"]
    assert data["blank_count"] == 1 and data["missing_variables"] == ["treatment_teeth"]
    assert data["strip"]["professional_name"] == "Marian Ejemplo"
    # The stored text is untouched.
    stored = (
        await db_session.execute(select(GeneratedDocument).where(GeneratedDocument.id == doc))
    ).scalar_one()
    assert "consent-blank" not in stored.content["text"]

    token = await make_link(client, auth_headers, doc)
    assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
    assert (
        await client.get(f"{BASE}/consents/{doc}/preview", headers=auth_headers)
    ).status_code == 409
    assert (
        await client.get(f"{BASE}/consents/{uuid4()}/preview", headers=auth_headers)
    ).status_code == 404


async def test_inbox_needs_documents_read(client, test_clinic, db_session):
    user = User(
        email=f"{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("TestPass1234"),
        first_name="Sin",
        last_name="Permisos",
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ClinicMembership(user_id=user.id, clinic_id=test_clinic.id, role="receptionist"))
    await db_session.commit()
    invalidate_rbac_cache()
    headers = {
        "Authorization": f"Bearer {create_access_token(user.id, token_version=user.token_version)}"
    }
    assert (await client.get(f"{BASE}/consents/inbox", headers=headers)).status_code == 403
    assert (await client.get(f"{BASE}/consents/inbox/summary", headers=headers)).status_code == 403


async def test_inbox_query_count_does_not_grow_with_rows(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    for i in range(12):
        patient = Patient(
            clinic_id=test_clinic.id, first_name=f"P{i}", last_name="Sint", status="active"
        )
        db_session.add(patient)
        await db_session.flush()
        await _appointment(db_session, test_clinic.id, patient, pro, days=1 + i % 5)
    statements: list[str] = []

    from app.database import engine

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        page = await _inbox(client, auth_headers, "missing", page_size=100)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert page["total"] == 12
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) < 20, len(selects)


async def test_period_edges_follow_the_clinic_timezone(
    client, auth_headers, test_clinic, test_patient, db_session
):
    from datetime import time
    from zoneinfo import ZoneInfo

    template_id, item, pro = await _setup(
        client, auth_headers, db_session, test_clinic, test_patient
    )
    clinic = await db_session.get(Clinic, test_clinic.id)
    clinic.timezone = "Pacific/Kiritimati"  # UTC+14: its "today" is often tomorrow in UTC
    await db_session.commit()
    zone = ZoneInfo("Pacific/Kiritimati")
    today = datetime.now(zone).date()
    last_inside = datetime.combine(today + timedelta(days=7), time(23, 30), tzinfo=zone)
    first_outside = datetime.combine(today + timedelta(days=8), time(0, 30), tzinfo=zone)
    for start in (last_inside, first_outside):
        db_session.add(
            Appointment(
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                professional_id=pro.id,
                start_time=start,
                end_time=start + timedelta(minutes=30),
                treatment_type="Endodoncia",
                status="scheduled",
            )
        )
    await db_session.commit()
    page = await _inbox(client, auth_headers, "missing")
    assert page["total"] == 1
    assert page["data"][0]["appointment"]["start"].startswith(
        last_inside.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")
    )
    assert (await _summary(client, auth_headers))["missing"] == 1


async def test_templates_can_be_ordered_and_new_ones_go_last(client, auth_headers, test_clinic):
    ids = []
    for title in ("Zeta", "Alfa", "Beta"):
        r = await client.post(
            f"{BASE}/consent-templates", headers=auth_headers, json={"title": title, "body": "x"}
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["data"]["id"])

    async def titles():
        data = (await client.get(f"{BASE}/consent-templates", headers=auth_headers)).json()["data"]
        return [t["title"] for t in data]

    # Created in this order, listed in this order (not alphabetical).
    assert await titles() == ["Zeta", "Alfa", "Beta"]
    moved = await client.put(
        f"{BASE}/consent-templates/order",
        headers=auth_headers,
        json={"ids": [ids[2], ids[0]]},
    )
    assert moved.status_code == 200
    assert await titles() == ["Beta", "Zeta", "Alfa"]
    bad = await client.put(
        f"{BASE}/consent-templates/order",
        headers=auth_headers,
        json={"ids": [ids[0], "00000000-0000-0000-0000-000000000000"]},
    )
    assert bad.status_code == 422


async def test_only_treatment_consents_need_and_carry_a_practitioner(
    client, auth_headers, test_clinic, test_patient
):
    treatment = await client.post(
        f"{BASE}/consent-templates",
        headers=auth_headers,
        json={"title": "Endodoncia", "body": "x", "purpose": "treatment"},
    )
    whatsapp = await client.post(
        f"{BASE}/consent-templates",
        headers=auth_headers,
        json={"title": "WhatsApp", "body": "Texto", "purpose": "whatsapp"},
    )
    body = {"patient_id": str(test_patient.id)}
    refused = await client.post(
        f"{BASE}/consents",
        headers=auth_headers,
        json={**body, "template_id": treatment.json()["data"]["id"]},
    )
    assert refused.status_code == 422
    made = await client.post(
        f"{BASE}/consents",
        headers=auth_headers,
        json={**body, "template_id": whatsapp.json()["data"]["id"]},
    )
    assert made.status_code == 201, made.text
    assert made.json()["data"]["professional_id"] is None
    link = await client.post(
        f"{BASE}/consents/{made.json()['data']['id']}/links?purpose=sign", headers=auth_headers
    )
    token = link.json()["data"]["token"]
    pub = await client.get(
        f"{BASE}/public/consents/current", headers={"Authorization": f"Bearer {token}"}
    )
    assert "professional" not in pub.json()["data"]


async def test_single_sided_past_to_or_future_from_anchors_period_without_422(
    client, auth_headers, test_clinic, test_patient, db_session
):
    await _setup(client, auth_headers, db_session, test_clinic, test_patient)
    past_to = str((datetime.now(UTC) - timedelta(days=60)).date())
    future_from = str((datetime.now(UTC) + timedelta(days=60)).date())

    for params in ({"to": past_to}, {"from": future_from}):
        summary_res = await client.get(
            f"{BASE}/consents/inbox/summary", headers=auth_headers, params=params
        )
        assert summary_res.status_code == 200, summary_res.text
        for status in ("missing", "pending", "signed", "revoked"):
            inbox_res = await client.get(
                f"{BASE}/consents/inbox",
                headers=auth_headers,
                params={"status": status, **params},
            )
            assert inbox_res.status_code == 200, inbox_res.text

    # Unit check on resolve_period anchoring for both bounds.
    from datetime import date

    today = date(2026, 12, 20)
    past = resolve_period(UTC, today, None, date(2026, 10, 15), default_back=30)
    assert past.date_from == date(2026, 9, 15) and past.date_to == date(2026, 10, 15)
    future = resolve_period(UTC, today, date(2027, 2, 1), None, default_forward=7)
    assert future.date_from == date(2027, 2, 1) and future.date_to == date(2027, 2, 8)


async def test_pending_inbox_includes_non_treatment_purposes(
    client, auth_headers, test_clinic, test_patient
):
    dp_tpl = await _template(client, auth_headers, "Protección de datos", purpose="data_protection")
    wa_tpl = await _template(client, auth_headers, "Comunicaciones WhatsApp", purpose="whatsapp")
    for tpl_id in (dp_tpl, wa_tpl):
        made = await client.post(
            f"{BASE}/consents",
            headers=auth_headers,
            json={"patient_id": str(test_patient.id), "template_id": tpl_id},
        )
        assert made.status_code == 201, made.text

    pending = await _inbox(client, auth_headers, "pending")
    purposes = {row["document"]["purpose"] for row in pending["data"]}
    assert purposes == {"data_protection", "whatsapp"}
    assert pending["total"] == 2
    assert (await _summary(client, auth_headers))["pending"] == 2


async def test_inbox_patient_search_is_accent_insensitive_and_escapes_wildcards(
    client, auth_headers, test_clinic, test_patient, db_session
):
    template_id, _, pro = await _setup(client, auth_headers, db_session, test_clinic, test_patient)
    accented = Patient(
        clinic_id=test_clinic.id, first_name="Sofía", last_name="Rodríguez", status="active"
    )
    db_session.add(accented)
    await db_session.commit()
    await _appointment(db_session, test_clinic.id, accented, pro, days=1)

    found = await _inbox(client, auth_headers, "missing", q="sofia rodriguez")
    assert found["total"] == 1
    assert found["data"][0]["patient"]["name"] == "Sofía Rodríguez"
    assert (await _summary(client, auth_headers, q="rodriguez"))["missing"] == 1
    # Literal % must not act as a SQL LIKE wildcard.
    assert (await _inbox(client, auth_headers, "missing", q="%"))["total"] == 0


async def test_preview_records_patient_access_and_manifest_declares_treatment_plan(
    client, auth_headers, test_clinic, test_patient, db_session
):
    assert "treatment_plan" in DocumentsModule.manifest["depends"]
    tpl = await _template(client, auth_headers, "WhatsApp", purpose="whatsapp")
    made = await client.post(
        f"{BASE}/consents",
        headers=auth_headers,
        json={"patient_id": str(test_patient.id), "template_id": tpl},
    )
    doc_id = made.json()["data"]["id"]
    before = {row.id for row in (await db_session.execute(select(PatientAccessLog))).scalars()}

    res = await client.get(f"{BASE}/consents/{doc_id}/preview", headers=auth_headers)
    assert res.status_code == 200, res.text

    after = (await db_session.execute(select(PatientAccessLog))).scalars().all()
    new_rows = [row for row in after if row.id not in before]
    assert any(
        row.patient_id == test_patient.id and row.resource == "documents" and row.action == "view"
        for row in new_rows
    )
