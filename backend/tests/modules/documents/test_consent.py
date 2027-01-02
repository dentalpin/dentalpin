"""Synthetic coverage for informed consent signing and retention."""

from __future__ import annotations

import base64
import hashlib
import io
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import delete, select

from app.config import settings
from app.core.auth.models import Clinic
from app.core.patient_access import PatientAccessLog
from app.modules.activity_journal.models import ActivityJournalEntry
from app.modules.documents.models import (
    ConsentEvidence,
    ConsentSigningLink,
    ConsentTemplate,
    GeneratedDocument,
)
from app.modules.patients.models import Patient


@pytest.fixture(autouse=True)
def synthetic_public_origin(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")


def signature() -> str:
    image = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    ImageDraw.Draw(image).line((2, 2, 35, 16), fill="black", width=2)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


async def _ensure_professional_id(client, auth_headers) -> str:
    pros = await client.get("/api/v1/auth/professionals", headers=auth_headers)
    if pros.status_code == 200 and pros.json()["data"]:
        return pros.json()["data"][0]["id"]
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    updated = await client.put(
        f"/api/v1/auth/users/{user_id}",
        headers=auth_headers,
        json={"is_professional": True},
    )
    assert updated.status_code == 200, updated.text
    return user_id


async def new_consent(client, auth_headers, patient):
    professional_id = await _ensure_professional_id(client, auth_headers)
    template = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Synthetic consent", "body": "Synthetic treatment text"},
    )
    assert template.status_code == 201, template.text
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "template_id": template.json()["data"]["id"],
            "patient_id": str(patient.id),
            "professional_id": professional_id,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]["id"]


async def make_link(client, headers, doc, purpose="sign"):
    response = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose={purpose}", headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["token"]


@pytest.mark.asyncio
async def test_consent_access_log_distinguishes_view_and_download(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    signed = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Synthetic patient",
            "relationship_to_patient": "patient",
            "signature": signature(),
        },
    )
    assert signed.status_code == 200, signed.text
    before = {row.id for row in (await db_session.execute(select(PatientAccessLog))).scalars()}
    status = await client.get(
        "/api/v1/documents/consents/signature-status",
        params={"patient_id": str(test_patient.id)},
        headers=auth_headers,
    )
    assert status.status_code == 200
    status_rows = (await db_session.execute(select(PatientAccessLog))).scalars().all()
    assert any(row.resource == "documents" and row.action == "view" for row in status_rows)
    # Views of the same resource are deduplicated within a ten-minute window.
    await db_session.execute(delete(PatientAccessLog))
    await db_session.commit()
    evidence = await client.get(f"/api/v1/documents/consents/{doc}/evidence", headers=auth_headers)
    download = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    assert evidence.status_code == download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment;")
    rows = [
        row
        for row in (await db_session.execute(select(PatientAccessLog))).scalars()
        if row.id not in before
    ]
    assert sorted((row.resource, row.action) for row in rows) == [
        ("document_pdf", "download"),
        ("documents", "view"),
    ]
    assert all(row.patient_id == test_patient.id for row in rows)


@pytest.mark.asyncio
async def test_signed_pdf_immutable_representative_and_revocation(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    assert (await client.get("/api/v1/documents/public/consents/current")).status_code == 404
    public = await client.get(
        "/api/v1/documents/public/consents/current", headers={"Authorization": f"Bearer {token}"}
    )
    assert public.status_code == 200
    assert public.json()["data"]["text"] == "Synthetic treatment text"
    assert (
        await client.get("/api/v1/documents", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 401
    payload = {
        "signer_name": "Synthetic guardian",
        "relationship_to_patient": "guardian",
        "signer_id_document": "12345678z",
        "signature": signature(),
    }
    response = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )
    assert response.status_code == 200, response.text
    journal = (
        (
            await db_session.execute(
                select(ActivityJournalEntry).where(
                    ActivityJournalEntry.event_type == "document.generated",
                    ActivityJournalEntry.clinic_id == test_patient.clinic_id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(journal) == 1
    # The patient signed on a public link: no staff user acted, so the row is
    # unattributed rather than credited to the preparer (#1409).
    assert journal[0].actor_id is None
    assert journal[0].payload["authored_by"]
    assert "created_by" not in journal[0].payload
    assert (
        await client.post(
            "/api/v1/documents/public/consents/current/sign",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
    ).status_code in (404, 409)
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).status_code == 404
    assert (
        await client.patch(
            f"/api/v1/documents/{doc}", headers=auth_headers, json={"title": "Changed"}
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/documents/{doc}", headers=auth_headers)
    ).status_code == 409
    assert (
        await client.post(
            "/api/v1/documents/generate", headers=auth_headers, json={"document_id": doc}
        )
    ).status_code == 409
    pdf = await client.get(f"/api/v1/documents/{doc}/download", headers=auth_headers)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
    evidence = await client.get(f"/api/v1/documents/consents/{doc}/evidence", headers=auth_headers)
    original = evidence.json()["data"][0]
    assert original["relationship_to_patient"] == "guardian"
    assert original["signer_id_document"] == "12345678Z"
    assert original["sha256"] == hashlib.sha256(pdf.content).hexdigest()
    signed_download = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    assert signed_download.status_code == 200 and signed_download.content == pdf.content
    if shutil.which("pdftotext"):
        text = subprocess.run(
            ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
        ).stdout.decode()
        assert "Synthetic treatment text" in text
        assert "Synthetic guardian" in text
        assert "12345678Z" in text
    if shutil.which("pdfimages"):
        images = (
            subprocess.run(
                ["pdfimages", "-list", "-"], input=pdf.content, capture_output=True, check=True
            )
            .stdout.decode()
            .splitlines()
        )
        assert len(images) > 2, "signed PDF must contain the drawn signature image"
    revoke = await make_link(client, auth_headers, doc, "revoke")
    assert (
        await client.post(
            "/api/v1/documents/public/consents/current/sign",
            headers={"Authorization": f"Bearer {revoke}"},
            json=payload,
        )
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/documents/{doc}/download", headers=auth_headers)
    ).content == pdf.content
    rev_pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/revoke/download", headers=auth_headers
    )
    assert rev_pdf.status_code == 200 and rev_pdf.content != pdf.content
    evidence = (
        await client.get(f"/api/v1/documents/consents/{doc}/evidence", headers=auth_headers)
    ).json()["data"]
    assert {e["purpose"] for e in evidence} == {"sign", "revoke"}
    states = await client.get(
        "/api/v1/documents/consents/signature-status",
        headers=auth_headers,
        params={"patient_id": str(test_patient.id)},
    )
    assert next(item for item in states.json()["data"] if item["id"] == doc) == {
        "id": doc,
        "signed": True,
        "revoked": True,
        "deletable": False,
    }
    assert (
        next(e for e in evidence if e["purpose"] == "revoke")["sha256"]
        == hashlib.sha256(rev_pdf.content).hexdigest()
    )
    rows = (await db_session.execute(select(ConsentEvidence))).scalars().all()
    assert all(row.signed_at and row.user_agent and row.ip_address for row in rows)
    access = (await db_session.execute(select(PatientAccessLog))).scalars().all()
    assert any(
        row.patient_id == test_patient.id and row.resource == "documents" and row.action == "view"
        for row in access
    )
    assert (
        sum(
            row.patient_id == test_patient.id
            and row.resource == "document_pdf"
            and row.action == "download"
            for row in access
        )
        == 4
    )
    assert any(
        row.patient_id == test_patient.id
        and row.resource == "document_pdf"
        and row.action == "download"
        for row in access
    )


@pytest.mark.asyncio
async def test_expired_link_and_clinic_isolation(client, auth_headers, test_patient, db_session):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    link = (await db_session.execute(select(ConsentSigningLink))).scalar_one()
    link.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/documents/public/consents/current/sign",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "signer_name": "Synthetic",
                "relationship_to_patient": "patient",
                "signature": signature(),
            },
        )
    ).status_code == 404
    foreign = Clinic(id=uuid4(), name="Other synthetic clinic", tax_id="B87654321")
    db_session.add(foreign)
    await db_session.flush()
    patient = Patient(id=uuid4(), clinic_id=foreign.id, first_name="Foreign", last_name="Synthetic")
    db_session.add(patient)
    foreign_template = ConsentTemplate(
        id=uuid4(), clinic_id=foreign.id, title="Foreign", body="Foreign text"
    )
    db_session.add(foreign_template)
    await db_session.flush()
    foreign_doc = GeneratedDocument(
        id=uuid4(),
        clinic_id=foreign.id,
        patient_id=patient.id,
        document_type="informed_consent",
        title="Foreign",
        status="draft",
        content={"text": "Synthetic"},
    )
    db_session.add(foreign_doc)
    await db_session.commit()
    assert (
        await client.get(
            f"/api/v1/documents/consents/{foreign_doc.id}/evidence", headers=auth_headers
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/api/v1/documents/consents/{foreign_doc.id}/evidence/sign/download",
            headers=auth_headers,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/documents/consents/{foreign_doc.id}", headers=auth_headers)
    ).status_code == 404
    await db_session.refresh(foreign_doc)
    assert foreign_doc.status == "draft"
    status_for_foreign = await client.get(
        "/api/v1/documents/consents/signature-status",
        headers=auth_headers,
        params={"patient_id": str(patient.id)},
    )
    assert status_for_foreign.status_code == 404
    foreign_access = (
        (
            await db_session.execute(
                select(PatientAccessLog).where(PatientAccessLog.patient_id == patient.id)
            )
        )
        .scalars()
        .all()
    )
    assert not foreign_access
    template = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Synthetic", "body": "Synthetic"},
    )
    professional_id = await _ensure_professional_id(client, auth_headers)
    response = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "template_id": template.json()["data"]["id"],
            "patient_id": str(patient.id),
            "professional_id": professional_id,
        },
    )
    assert response.status_code == 404
    response = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "template_id": str(foreign_template.id),
            "patient_id": str(test_patient.id),
            "professional_id": professional_id,
        },
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_blank_signature_is_rejected_without_consuming_link(
    client, auth_headers, test_patient
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    image = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    blank = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    payload = {"signer_name": "Synthetic", "relationship_to_patient": "patient", "signature": blank}
    assert (
        await client.post(
            "/api/v1/documents/public/consents/current/sign",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
    ).status_code == 422
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_competing_links_can_sign_only_once(client, auth_headers, test_patient, db_session):
    import asyncio

    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import settings
    from app.database import get_db
    from app.main import app

    doc = await new_consent(client, auth_headers, test_patient)
    first = await make_link(client, auth_headers, doc)
    second = await make_link(client, auth_headers, doc)
    await db_session.commit()
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    old_override = app.dependency_overrides[get_db]

    async def per_request_db():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = per_request_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            payload = {
                "signer_name": "Synthetic patient",
                "relationship_to_patient": "patient",
                "signature": signature(),
            }
            responses = await asyncio.gather(
                *[
                    ac.post(
                        "/api/v1/documents/public/consents/current/sign",
                        headers={"Authorization": f"Bearer {token}"},
                        json=payload,
                    )
                    for token in (first, second)
                ]
            )
        assert sorted(r.status_code for r in responses) == [200, 409]
    finally:
        app.dependency_overrides[get_db] = old_override
        await engine.dispose()


@pytest.mark.asyncio
async def test_changed_pdf_is_not_served(client, auth_headers, test_patient, db_session):
    from app.modules.documents.service import _documents_root

    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Synthetic",
            "relationship_to_patient": "patient",
            "signature": signature(),
        },
    )
    assert response.status_code == 200
    evidence = (await db_session.execute(select(ConsentEvidence))).scalar_one()
    target = _documents_root() / str(evidence.clinic_id) / f"consent-{evidence.id}.pdf"
    target.write_bytes(b"%PDF-synthetic-changed")
    assert (
        await client.get(f"/api/v1/documents/{doc}/download", headers=auth_headers)
    ).status_code == 409
    assert (
        await client.get(
            f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
        )
    ).status_code == 409


@pytest.mark.asyncio
async def test_unsigned_consent_can_be_regenerated_and_edited_with_links_invalidated(
    client, auth_headers, test_patient
):
    doc = await new_consent(client, auth_headers, test_patient)
    first = await make_link(client, auth_headers, doc)
    second = await make_link(client, auth_headers, doc)
    statuses = await client.get(
        "/api/v1/documents/consents/signature-status",
        headers=auth_headers,
        params={"patient_id": str(test_patient.id)},
    )
    assert statuses.status_code == 200
    assert {row["id"]: row["signed"] for row in statuses.json()["data"]}[doc] is False
    # Generation without a signature is a preview and must not lock the consent.
    for _ in range(2):
        generated = await client.post(
            "/api/v1/documents/generate", headers=auth_headers, json={"document_id": doc}
        )
        assert generated.status_code == 200, generated.text
    preview = await client.get(f"/api/v1/documents/{doc}/download", headers=auth_headers)
    assert preview.status_code == 200 and preview.content.startswith(b"%PDF-")
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {first}"},
        )
    ).status_code == 200
    # Invalid content must not invalidate the existing link.
    invalid = await client.patch(
        f"/api/v1/documents/{doc}",
        headers=auth_headers,
        json={"content": {"text": "Synthetic", "signature": "https://invalid.example/"}},
    )
    assert invalid.status_code == 422
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {first}"},
        )
    ).status_code == 200
    edited = await client.patch(
        f"/api/v1/documents/{doc}",
        headers=auth_headers,
        json={"title": "Updated consent", "content": {"text": "Updated synthetic text"}},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["status"] == "draft"
    assert (
        await client.get(f"/api/v1/documents/{doc}/download", headers=auth_headers)
    ).status_code == 409
    payload = {
        "signer_name": "Synthetic patient",
        "relationship_to_patient": "patient",
        "signature": signature(),
    }
    for token in (first, second):
        headers = {"Authorization": f"Bearer {token}"}
        assert (
            await client.get("/api/v1/documents/public/consents/current", headers=headers)
        ).status_code == 404
        assert (
            await client.post(
                "/api/v1/documents/public/consents/current/sign", headers=headers, json=payload
            )
        ).status_code == 404
    fresh = await make_link(client, auth_headers, doc)
    data = await client.get(
        "/api/v1/documents/public/consents/current", headers={"Authorization": f"Bearer {fresh}"}
    )
    assert data.json()["data"]["text"] == "Updated synthetic text"
    assert (
        await client.post(
            "/api/v1/documents/public/consents/current/sign",
            headers={"Authorization": f"Bearer {fresh}"},
            json=payload,
        )
    ).status_code == 200
    statuses = await client.get(
        "/api/v1/documents/consents/signature-status",
        headers=auth_headers,
        params={"patient_id": str(test_patient.id)},
    )
    assert {row["id"]: row["signed"] for row in statuses.json()["data"]}[doc] is True
    for method, path, kwargs in [
        ("patch", f"/api/v1/documents/{doc}", {"json": {"title": "Another title"}}),
        ("delete", f"/api/v1/documents/{doc}", {}),
        ("post", "/api/v1/documents/generate", {"json": {"document_id": doc}}),
    ]:
        assert (
            await getattr(client, method)(path, headers=auth_headers, **kwargs)
        ).status_code == 409


@pytest.mark.asyncio
async def test_archiving_unsigned_consent_invalidates_links_and_disallows_new_ones(
    client, auth_headers, test_patient
):
    for archive_via_patch in (False, True):
        doc = await new_consent(client, auth_headers, test_patient)
        token = await make_link(client, auth_headers, doc)
        if archive_via_patch:
            result = await client.patch(
                f"/api/v1/documents/{doc}", headers=auth_headers, json={"status": "archived"}
            )
            assert result.status_code == 200
        else:
            assert (
                await client.delete(f"/api/v1/documents/{doc}", headers=auth_headers)
            ).status_code == 204
        assert (
            await client.get(
                "/api/v1/documents/public/consents/current",
                headers={"Authorization": f"Bearer {token}"},
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/v1/documents/consents/{doc}/links?purpose=sign", headers=auth_headers
            )
        ).status_code == 409
        generated = await client.post(
            "/api/v1/documents/generate", headers=auth_headers, json={"document_id": doc}
        )
        assert generated.status_code == 200
        assert generated.json()["data"]["status"] == "archived"
        assert (
            await client.get(
                "/api/v1/documents/public/consents/current",
                headers={"Authorization": f"Bearer {token}"},
            )
        ).status_code == 404


@pytest.mark.asyncio
async def test_signed_evidence_blocks_changes_even_if_status_is_draft(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    result = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Synthetic",
            "relationship_to_patient": "patient",
            "signature": signature(),
        },
    )
    assert result.status_code == 200
    row = (
        await db_session.execute(select(GeneratedDocument).where(GeneratedDocument.id == UUID(doc)))
    ).scalar_one()
    row.status = "draft"
    row.file_path = None
    await db_session.flush()
    assert (
        await client.delete(f"/api/v1/documents/consents/{doc}", headers=auth_headers)
    ).status_code == 409
    assert (
        await client.patch(
            f"/api/v1/documents/{doc}", headers=auth_headers, json={"title": "Changed"}
        )
    ).status_code == 409
    assert (
        await client.delete(f"/api/v1/documents/{doc}", headers=auth_headers)
    ).status_code == 409
    assert (
        await client.post(
            "/api/v1/documents/generate", headers=auth_headers, json={"document_id": doc}
        )
    ).status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["edit", "delete"])
async def test_draft_changes_and_sign_are_serialized(
    client, auth_headers, test_patient, db_session, operation
):
    import asyncio

    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import settings
    from app.database import get_db
    from app.main import app

    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    await db_session.commit()
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    old_override = app.dependency_overrides[get_db]

    async def per_request_db():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = per_request_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            change = (
                ac.delete(f"/api/v1/documents/consents/{doc}", headers=auth_headers)
                if operation == "delete"
                else ac.patch(
                    f"/api/v1/documents/{doc}",
                    headers=auth_headers,
                    json={"content": {"text": "Edited synthetic text"}},
                )
            )
            changed, signed = await asyncio.gather(
                change,
                ac.post(
                    "/api/v1/documents/public/consents/current/sign",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "signer_name": "Synthetic",
                        "relationship_to_patient": "patient",
                        "signature": signature(),
                    },
                ),
            )
        if signed.status_code == 200:
            assert changed.status_code == 409
        else:
            assert changed.status_code == (204 if operation == "delete" else 200)
            assert signed.status_code in (404, 409)
        db_session.expire_all()
        current = (
            await db_session.execute(
                select(GeneratedDocument).where(GeneratedDocument.id == UUID(doc))
            )
        ).scalar_one()
        if signed.status_code == 200:
            assert current.status == "generated"
            assert current.content["text"] == "Synthetic treatment text"
        elif operation == "delete":
            assert current.status == "deleted"
        else:
            assert current.content["text"] == "Edited synthetic text"
    finally:
        app.dependency_overrides[get_db] = old_override
        await engine.dispose()


@pytest.mark.asyncio
async def test_racing_public_view_does_not_show_edited_text(
    client, auth_headers, test_patient, db_session, monkeypatch
):
    import asyncio

    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import settings
    from app.database import get_db
    from app.main import app
    from app.modules.documents import consent_service as consent_module
    from app.modules.documents.service import DocumentService

    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    clinic_id = test_patient.clinic_id
    await db_session.commit()
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    old_override = app.dependency_overrides[get_db]
    link_loaded = asyncio.Event()
    original_link = consent_module._link

    async def observed_link(db, token):
        link = await original_link(db, token)
        link_loaded.set()
        return link

    async def per_request_db():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    monkeypatch.setattr(consent_module, "_link", observed_link)
    app.dependency_overrides[get_db] = per_request_db
    try:
        async with (
            factory() as editing,
            AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac,
        ):
            await editing.execute(
                select(GeneratedDocument).where(GeneratedDocument.id == UUID(doc)).with_for_update()
            )
            view = asyncio.create_task(
                ac.get(
                    "/api/v1/documents/public/consents/current",
                    headers={"Authorization": f"Bearer {token}"},
                )
            )
            await asyncio.wait_for(link_loaded.wait(), timeout=5)
            await DocumentService.update_document(
                editing, clinic_id, UUID(doc), content={"text": "Updated synthetic text"}
            )
            await editing.commit()
            response = await asyncio.wait_for(view, timeout=10)
            assert response.status_code == 404
            assert "Updated synthetic text" not in response.text
    finally:
        app.dependency_overrides[get_db] = old_override
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "heading", "guardian", "revocation"),
    [
        (
            "es",
            "Consentimiento informado",
            "Tutor legal",
            "El firmante revoca el consentimiento anterior.",
        ),
        ("en", "Informed consent", "Legal guardian", "The signer revokes the prior consent."),
    ],
)
async def test_signed_pdf_uses_link_locale_and_clinic_time(
    client, auth_headers, test_patient, db_session, locale, heading, guardian, revocation
):
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is required to verify rendered PDF text")
    clinic = await db_session.get(Clinic, test_patient.clinic_id)
    clinic.timezone = "America/New_York"
    clinic.settings = {**(clinic.settings or {}), "communication_language": locale}
    await db_session.commit()
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    link = (await db_session.execute(select(ConsentSigningLink))).scalar_one()
    assert link.locale == locale
    clinic.settings = {
        **clinic.settings,
        "communication_language": "en" if locale == "es" else "es",
    }
    await db_session.commit()
    response = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Synthetic guardian",
            "relationship_to_patient": "guardian",
            "signer_id_document": "12345678z",
            "signature": signature(),
        },
    )
    assert response.status_code == 200, response.text
    evidence = (await db_session.execute(select(ConsentEvidence))).scalar_one()
    from zoneinfo import ZoneInfo

    local_time = evidence.signed_at.astimezone(ZoneInfo("America/New_York")).strftime(
        "%d/%m/%Y %H:%M %Z"
    )
    pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    text = subprocess.run(
        ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
    ).stdout.decode()
    assert heading in text and guardian in text and local_time in text
    assert "· guardian ·" not in text
    clinic.settings = {**clinic.settings, "communication_language": locale}
    await db_session.commit()
    revoke_token = await make_link(client, auth_headers, doc, "revoke")
    revoked = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {revoke_token}"},
        json={
            "signer_name": "Synthetic guardian",
            "relationship_to_patient": "guardian",
            "signer_id_document": "12345678z",
            "signature": signature(),
        },
    )
    assert revoked.status_code == 200, revoked.text
    pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/revoke/download", headers=auth_headers
    )
    text = subprocess.run(
        ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
    ).stdout.decode()
    assert revocation in " ".join(text.split())


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["hu", "de", "zh-CN"])
async def test_signed_pdf_signature_time_follows_link_locale(
    client, auth_headers, test_patient, db_session, locale
):
    """The signature line uses the locale's date order like the rest of the PDF."""
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is required to verify rendered PDF text")
    from zoneinfo import ZoneInfo

    from app.core.pdf_locales import format_pdf_datetime

    clinic = await db_session.get(Clinic, test_patient.clinic_id)
    clinic.timezone = "America/New_York"
    clinic.settings = {**(clinic.settings or {}), "communication_language": locale}
    await db_session.commit()
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Synthetic patient",
            "relationship_to_patient": "patient",
            "signature": signature(),
        },
    )
    assert response.status_code == 200, response.text
    evidence = (await db_session.execute(select(ConsentEvidence))).scalar_one()
    local = evidence.signed_at.astimezone(ZoneInfo("America/New_York"))
    pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    text = subprocess.run(
        ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
    ).stdout.decode()
    assert f"{format_pdf_datetime(local, locale)} {local.strftime('%Z')}" in text
    assert local.strftime("%d/%m/%Y") not in text


@pytest.mark.asyncio
async def test_signing_link_validates_explicit_locale(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    response = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose=sign&locale=en", headers=auth_headers
    )
    assert response.status_code == 201
    link = (await db_session.execute(select(ConsentSigningLink))).scalar_one()
    assert link.locale == "en"
    public = await client.get(
        "/api/v1/documents/public/consents/current",
        headers={"Authorization": f"Bearer {response.json()['data']['token']}"},
    )
    assert public.json()["data"]["locale"] == "en"  # the tablet page renders in it
    invalid = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose=sign&locale=xx", headers=auth_headers
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_link_returns_matching_fragment_url_and_png(
    client, auth_headers, test_patient, monkeypatch
):
    from app.modules.documents import consent_service

    seen = []
    real = consent_service._signing_qr

    def capture(url):
        seen.append(url)
        return real(url)

    monkeypatch.setattr(consent_service, "_signing_qr", capture)
    doc = await new_consent(client, auth_headers, test_patient)
    response = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose=sign", headers=auth_headers
    )
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    assert data["url"] == f"https://clinic.example/p/consent#{data['token']}"
    assert seen == [data["url"]]
    prefix = "data:image/png;base64,"
    assert data["qr_data_url"].startswith(prefix)
    image = Image.open(io.BytesIO(base64.b64decode(data["qr_data_url"][len(prefix) :])))
    assert image.format == "PNG" and image.width == image.height and image.width > 100


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_origin", ["", "not-an-origin", "https://[invalid"])
async def test_link_requires_configured_public_origin(
    client, auth_headers, test_patient, monkeypatch, invalid_origin
):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", invalid_origin)
    doc = await new_consent(client, auth_headers, test_patient)
    response = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose=sign", headers=auth_headers
    )
    assert response.status_code == 422


# --- Template archive (soft is_active) ------------------------------------


async def make_template(client, headers, title="Archivable template"):
    response = await client.post(
        "/api/v1/documents/consent-templates",
        headers=headers,
        json={"title": title, "body": "Synthetic body"},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def template_ids(client, headers, include_archived=False):
    url = "/api/v1/documents/consent-templates"
    if include_archived:
        url += "?include_archived=true"
    response = await client.get(url, headers=headers)
    assert response.status_code == 200, response.text
    return {t["id"]: t for t in response.json()["data"]}


@pytest.mark.asyncio
async def test_template_archive_unarchive_and_list_filter(client, auth_headers, test_patient):
    template = await make_template(client, auth_headers)
    assert template["is_active"] is True
    base = f"/api/v1/documents/consent-templates/{template['id']}"

    archived = await client.post(f"{base}/archive", headers=auth_headers)
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["is_active"] is False
    # Idempotent.
    assert (await client.post(f"{base}/archive", headers=auth_headers)).status_code == 200

    assert template["id"] not in await template_ids(client, auth_headers)
    with_archived = await template_ids(client, auth_headers, include_archived=True)
    assert with_archived[template["id"]]["is_active"] is False

    restored = await client.post(f"{base}/unarchive", headers=auth_headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["data"]["is_active"] is True
    assert template["id"] in await template_ids(client, auth_headers)


@pytest.mark.asyncio
async def test_archived_template_is_refused_for_new_consents_but_can_be_restored(
    client, auth_headers, test_patient
):
    professional_id = await _ensure_professional_id(client, auth_headers)
    template = await make_template(client, auth_headers)
    base = f"/api/v1/documents/consent-templates/{template['id']}"
    payload = {
        "template_id": template["id"],
        "patient_id": str(test_patient.id),
        "professional_id": professional_id,
    }
    await client.post(f"{base}/archive", headers=auth_headers)

    refused = await client.post("/api/v1/documents/consents", headers=auth_headers, json=payload)
    assert refused.status_code == 409, refused.text

    await client.post(f"{base}/unarchive", headers=auth_headers)
    created = await client.post("/api/v1/documents/consents", headers=auth_headers, json=payload)
    assert created.status_code == 201, created.text


@pytest.mark.asyncio
async def test_consent_from_archived_template_stays_readable_and_signable(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    template = (await db_session.execute(select(ConsentTemplate))).scalar_one()
    await client.post(
        f"/api/v1/documents/consent-templates/{template.id}/archive", headers=auth_headers
    )

    status = await client.get(
        f"/api/v1/documents/consents/signature-status?patient_id={test_patient.id}",
        headers=auth_headers,
    )
    assert status.status_code == 200
    assert [row["id"] for row in status.json()["data"]] == [doc]
    assert (await client.get(f"/api/v1/documents/{doc}", headers=auth_headers)).status_code == 200

    token = await make_link(client, auth_headers, doc)
    bearer = {"Authorization": f"Bearer {token}"}
    assert (
        await client.get("/api/v1/documents/public/consents/current", headers=bearer)
    ).status_code == 200
    signed = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers=bearer,
        json={
            "signer_name": "Synthetic patient",
            "relationship_to_patient": "patient",
            "signature": signature(),
        },
    )
    assert signed.status_code in (200, 201), signed.text
    evidence = await client.get(f"/api/v1/documents/consents/{doc}/evidence", headers=auth_headers)
    assert evidence.status_code == 200
    # Revocation still works after the source template was archived.
    revoke = await client.post(
        f"/api/v1/documents/consents/{doc}/links?purpose=revoke", headers=auth_headers
    )
    assert revoke.status_code == 201, revoke.text


@pytest.mark.asyncio
async def test_template_archive_is_clinic_scoped(client, auth_headers, test_patient, db_session):
    foreign = Clinic(id=uuid4(), name="Other synthetic clinic", tax_id="B87654322")
    db_session.add(foreign)
    await db_session.flush()
    foreign_template = ConsentTemplate(
        id=uuid4(), clinic_id=foreign.id, title="Foreign", body="Foreign text"
    )
    db_session.add(foreign_template)
    await db_session.commit()
    base = f"/api/v1/documents/consent-templates/{foreign_template.id}"

    for action in ("archive", "unarchive"):
        response = await client.post(f"{base}/{action}", headers=auth_headers)
        assert response.status_code == 404, response.text
    await db_session.refresh(foreign_template)
    assert foreign_template.is_active is True
    assert str(foreign_template.id) not in await template_ids(
        client, auth_headers, include_archived=True
    )


@pytest.mark.asyncio
async def test_template_archive_requires_write_permission(
    client, auth_headers, test_patient, db_session
):
    from app.core.auth.models import ClinicMembership

    template = await make_template(client, auth_headers)
    membership = (
        await db_session.execute(
            select(ClinicMembership).where(ClinicMembership.clinic_id == test_patient.clinic_id)
        )
    ).scalar_one()
    membership.role = "assistant"  # documents.read only
    await db_session.commit()

    base = f"/api/v1/documents/consent-templates/{template['id']}"
    assert (await client.post(f"{base}/archive", headers=auth_headers)).status_code == 403
    assert (await client.post(f"{base}/unarchive", headers=auth_headers)).status_code == 403
    assert (
        await client.get("/api/v1/documents/consent-templates", headers=auth_headers)
    ).status_code == 200


async def sign(client, token, **fields):
    return await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={"signer_name": "Synthetic signer", "signature": signature(), **fields},
    )


async def evidence_rows(db_session):
    return (await db_session.execute(select(ConsentEvidence))).scalars().all()


@pytest.mark.asyncio
async def test_patient_can_sign_without_id_document(client, auth_headers, test_patient, db_session):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await sign(client, token, relationship_to_patient="patient")
    assert response.status_code == 200, response.text
    assert [e.signer_id_document for e in await evidence_rows(db_session)] == [None]
    listed = await client.get(f"/api/v1/documents/consents/{doc}/evidence", headers=auth_headers)
    assert listed.json()["data"][0]["signer_id_document"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("  12345678z ", "12345678Z"),
        ("1234 5678 z", "12345678Z"),
        ("x-1234.567/a", "X-1234.567/A"),
        ("   ", None),
        ("１２３４５６７８ｚ", "12345678Z"),
        ("１２３　４５", "12345"),
        ("\u0661\u0662\u0663", "123"),  # Arabic-Indic digits (Arabic iOS number pad)
        ("\u06f1\u06f2\u06f3", "123"),  # Extended Arabic-Indic (Persian) digits
        ("\u0967\u0968\u0969\u096a", "1234"),  # Devanagari digits
        ("12345678\u200bz", "12345678Z"),  # zero-width space from a paste
        ("x\u00ad1234567l", "X1234567L"),  # soft hyphen
        ("x\u20111234567\u2013l", "X-1234567-L"),  # non-breaking hyphen and en dash
    ],
)
async def test_patient_id_document_is_normalised_and_optional(
    client, auth_headers, test_patient, db_session, sent, stored
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await sign(client, token, relationship_to_patient="patient", signer_id_document=sent)
    assert response.status_code == 200, response.text
    assert [e.signer_id_document for e in await evidence_rows(db_session)] == [stored]


@pytest.mark.asyncio
@pytest.mark.parametrize("relationship", ["guardian", "representative"])
@pytest.mark.parametrize("fields", [{}, {"signer_id_document": None}, {"signer_id_document": "  "}])
async def test_guardian_or_representative_requires_id_document(
    client, auth_headers, test_patient, db_session, relationship, fields
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await sign(client, token, relationship_to_patient=relationship, **fields)
    assert response.status_code == 422, response.text
    assert await evidence_rows(db_session) == []
    # The link was not consumed by the rejected attempt.
    retry = await sign(
        client, token, relationship_to_patient=relationship, signer_id_document="y1234567x"
    )
    assert retry.status_code == 200, retry.text
    assert [e.signer_id_document for e in await evidence_rows(db_session)] == ["Y1234567X"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [
        "12345678Z!",
        "A" * 33,
        "<b>1</b>",
        "12_34",
        "12345678Ñ",  # non-ASCII letter
        "12345678\u0410",  # Cyrillic A, a Latin look-alike
        "STRA\u00dfE1",  # sharp s must not fold to "SS"
    ],
)
async def test_id_document_rejects_bad_characters_or_length(
    client, auth_headers, test_patient, db_session, value
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await sign(
        client, token, relationship_to_patient="patient", signer_id_document=value
    )
    assert response.status_code == 422, response.text
    assert await evidence_rows(db_session) == []


@pytest.mark.asyncio
async def test_revocation_applies_the_same_id_document_rule(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
    revoke = await make_link(client, auth_headers, doc, "revoke")
    missing = await sign(client, revoke, relationship_to_patient="representative")
    assert missing.status_code == 422, missing.text
    ok = await sign(
        client, revoke, relationship_to_patient="representative", signer_id_document="b-123"
    )
    assert ok.status_code == 200, ok.text
    by_purpose = {e.purpose: e.signer_id_document for e in await evidence_rows(db_session)}
    assert by_purpose == {"sign": None, "revoke": "B-123"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "label"), [("es", "Documento de identidad"), ("en", "ID document")]
)
async def test_signed_pdf_prints_id_document(
    client, auth_headers, test_patient, db_session, locale, label
):
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is required to verify rendered PDF text")
    clinic = await db_session.get(Clinic, test_patient.clinic_id)
    clinic.settings = {**(clinic.settings or {}), "communication_language": locale}
    await db_session.commit()
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    response = await sign(
        client,
        token,
        signer_name="Synthetic guardian",
        relationship_to_patient="guardian",
        signer_id_document="x1234567l",
    )
    assert response.status_code == 200, response.text
    pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    text = " ".join(
        subprocess.run(
            ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
        )
        .stdout.decode()
        .split()
    )
    assert "Synthetic guardian · " in text and f"{label}: X1234567L" in text
    evidence = (await db_session.execute(select(ConsentEvidence))).scalar_one()
    assert evidence.sha256 == hashlib.sha256(pdf.content).hexdigest()


@pytest.mark.asyncio
async def test_pdf_without_id_document_omits_the_label(
    client, auth_headers, test_patient, db_session
):
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is required to verify rendered PDF text")
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
    pdf = await client.get(
        f"/api/v1/documents/consents/{doc}/evidence/sign/download", headers=auth_headers
    )
    text = subprocess.run(
        ["pdftotext", "-raw", "-", "-"], input=pdf.content, capture_output=True, check=True
    ).stdout.decode()
    assert "ID document" not in text and "Documento de identidad" not in text


@pytest.mark.asyncio
async def test_delete_draft_hides_it_and_audits_actor_and_time(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    base = "/api/v1/documents"
    url = f"{base}/consents/{doc}"
    before = datetime.now(UTC)
    result = await client.delete(url, headers=auth_headers)
    assert result.status_code == 204 and not result.content
    after = datetime.now(UTC)
    for path in (base, f"{base}/consents/signature-status"):
        response = await client.get(
            path, headers=auth_headers, params={"patient_id": str(test_patient.id)}
        )
        assert response.status_code == 200 and response.json()["data"] == []
    assert (await client.get(f"{base}/{doc}", headers=auth_headers)).status_code == 404
    assert (await client.delete(url, headers=auth_headers)).status_code == 404
    assert (
        await client.patch(f"{base}/{doc}", headers=auth_headers, json={"status": "draft"})
    ).status_code == 404
    row = await db_session.get(GeneratedDocument, UUID(doc))
    assert row.status == "deleted"
    entry = (
        await db_session.execute(
            select(ActivityJournalEntry).where(
                ActivityJournalEntry.event_type == "document.consent_deleted"
            )
        )
    ).scalar_one()
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert str(entry.actor_id) == me.json()["data"]["user"]["id"] == row.content["deleted_by"]
    assert entry.clinic_id == test_patient.clinic_id
    assert entry.source_entity_id == UUID(doc)
    assert before <= entry.occurred_at <= after
    assert entry.occurred_at.isoformat() == row.content["deleted_at"]
    assert set(entry.payload) == {
        "clinic_id",
        "patient_id",
        "document_id",
        "actor_id",
        "occurred_at",
    }


@pytest.mark.asyncio
async def test_delete_pending_consent_invalidates_all_links(
    client, auth_headers, test_patient, db_session
):
    doc = await new_consent(client, auth_headers, test_patient)
    tokens = [await make_link(client, auth_headers, doc) for _ in range(2)]
    url = f"/api/v1/documents/consents/{doc}"
    status = await client.get(
        "/api/v1/documents/consents/signature-status",
        params={"patient_id": str(test_patient.id)},
        headers=auth_headers,
    )
    assert status.json()["data"][0]["deletable"] is True
    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    links = (await db_session.scalars(select(ConsentSigningLink))).all()
    assert len(links) == len(tokens) and all(link.used_at for link in links)
    for token in tokens:
        view = await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert view.status_code == 404
        assert (await sign(client, token, relationship_to_patient="patient")).status_code == 404
    assert (await client.post(f"{url}/links?purpose=sign", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_delete_consent_requires_write(client, auth_headers, test_patient, db_session):
    from app.core.auth.models import ClinicMembership

    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    membership = await db_session.scalar(
        select(ClinicMembership).where(ClinicMembership.clinic_id == test_patient.clinic_id)
    )
    membership.role = "assistant"
    await db_session.commit()
    assert (
        await client.delete(f"/api/v1/documents/consents/{doc}", headers=auth_headers)
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).status_code == 200


@pytest.mark.asyncio
async def test_delete_rejects_signed_and_revoked_consent(client, auth_headers, test_patient):
    doc = await new_consent(client, auth_headers, test_patient)
    url = f"/api/v1/documents/consents/{doc}"
    for purpose in ("sign", "revoke"):
        token = await make_link(client, auth_headers, doc, purpose)
        assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
        assert (await client.delete(url, headers=auth_headers)).status_code == 409
        pdf = await client.get(f"{url}/evidence/{purpose}/download", headers=auth_headers)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_delete_allows_preview_and_archived_unsigned_consents(
    client, auth_headers, test_patient
):
    """Any consent without signature or revocation evidence can be deleted."""
    from app.modules.documents.service import _documents_root

    base = "/api/v1/documents"
    doc = await new_consent(client, auth_headers, test_patient)
    preview = await client.post(f"{base}/generate", headers=auth_headers, json={"document_id": doc})
    assert preview.status_code == 200
    states = await client.get(
        f"{base}/consents/signature-status",
        params={"patient_id": str(test_patient.id)},
        headers=auth_headers,
    )
    assert states.json()["data"][0]["deletable"] is True
    assert (await client.delete(f"{base}/consents/{doc}", headers=auth_headers)).status_code == 204
    assert not list(_documents_root().glob(f"*/{doc}.pdf"))
    # Already deleted: gone for everyone.
    assert (await client.delete(f"{base}/consents/{doc}", headers=auth_headers)).status_code == 404

    archived = await new_consent(client, auth_headers, test_patient)
    assert (await client.delete(f"{base}/{archived}", headers=auth_headers)).status_code == 204
    states = await client.get(
        f"{base}/consents/signature-status",
        params={"patient_id": str(test_patient.id)},
        headers=auth_headers,
    )
    assert next(i for i in states.json()["data"] if i["id"] == archived)["deletable"] is True
    assert (
        await client.delete(f"{base}/consents/{archived}", headers=auth_headers)
    ).status_code == 204


@pytest.mark.asyncio
async def test_delete_kills_the_pending_link_and_keeps_signed_ones(
    client, auth_headers, test_patient
):
    base = "/api/v1/documents"
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc, "sign")
    assert (await client.delete(f"{base}/consents/{doc}", headers=auth_headers)).status_code == 204
    pub = await client.get(
        f"{base}/public/consents/current", headers={"Authorization": f"Bearer {token}"}
    )
    assert pub.status_code == 404
    signed = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, signed, "sign")
    assert (await sign(client, token, relationship_to_patient="patient")).status_code == 200
    assert (
        await client.delete(f"{base}/consents/{signed}", headers=auth_headers)
    ).status_code == 409


@pytest.mark.asyncio
async def test_public_consent_shows_patient_id_birth_and_signer_proposal(
    client, auth_headers, test_patient, db_session
):
    from datetime import date

    test_patient.national_id = "1234 5678 z"
    test_patient.national_id_type = "dni"
    test_patient.date_of_birth = date(1980, 3, 5)
    await db_session.commit()
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    data = (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()["data"]
    assert data["patient_id_document"] == "DNI 1234 5678 z"
    assert data["patient_birth"]
    assert data["signer_id_proposal"] == "12345678Z"


@pytest.mark.asyncio
async def test_public_consent_without_id_or_birth_and_invalid_id_has_no_proposal(
    client, auth_headers, test_patient, db_session
):
    test_patient.national_id = None
    test_patient.date_of_birth = None
    await db_session.commit()
    doc = await new_consent(client, auth_headers, test_patient)
    token = await make_link(client, auth_headers, doc)
    data = (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()["data"]
    assert data["patient_id_document"] == ""
    assert data["patient_birth"] == ""
    assert data["signer_id_proposal"] is None
    test_patient.national_id = "bad id ß!"
    await db_session.commit()
    doc2 = await new_consent(client, auth_headers, test_patient)
    token2 = await make_link(client, auth_headers, doc2)
    data2 = (
        await client.get(
            "/api/v1/documents/public/consents/current",
            headers={"Authorization": f"Bearer {token2}"},
        )
    ).json()["data"]
    assert data2["signer_id_proposal"] is None
