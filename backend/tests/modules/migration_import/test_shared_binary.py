"""One file attached twice in the source reaches every attachment (#1786)."""

from __future__ import annotations

import hashlib
from io import BytesIO
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from app.modules.media.models import Document
from app.modules.migration_import.binaries.ingest import ingest_binary
from app.modules.migration_import.models import FileStaging, ImportJob
from app.modules.patients.models import Patient
from tests.modules.migration_import.test_appointment_notes_routing import _bootstrap, _ctx

BODY = b"%PDF-1.4 the same consent form"
SHA = hashlib.sha256(BODY).hexdigest()


class _MemoryStorage:
    async def store(self, data, path):  # noqa: ARG002
        return path


@pytest_asyncio.fixture
async def shared_file(db_session, monkeypatch):
    """Two staging rows with one hash; ``map_patient`` maps a row's parent."""
    monkeypatch.setattr("app.modules.media.service.get_storage_backend", lambda: _MemoryStorage())
    clinic, admin, *_ = await _bootstrap(db_session)
    ctx = await _ctx(db_session, clinic.id, admin.id)
    job = await db_session.get(ImportJob, ctx.job_id)
    parents = [str(uuid4()), str(uuid4())]
    for n, parent in enumerate(parents):
        db_session.add(
            FileStaging(
                clinic_id=clinic.id,
                job_id=job.id,
                canonical_uuid=str(uuid4()),
                parent_entity_type="patient_document",
                parent_canonical_uuid=parent,
                relative_path=f"docs/consent-{n}.pdf",
                sha256=SHA,
                mime_hint="application/pdf",
            )
        )

    async def map_patient(n: int) -> Patient:
        patient = Patient(id=uuid4(), clinic_id=clinic.id, first_name=f"P{n}", last_name="Test")
        db_session.add(patient)
        await db_session.flush()
        await ctx.resolver.set(
            entity_type="patient_document",
            canonical_uuid=parents[n],
            source_system="gesden",
            dentalpin_table="patients",
            dentalpin_id=patient.id,
        )
        await db_session.commit()
        return patient

    async def upload() -> dict:
        return await ingest_binary(
            db_session, job=job, file=UploadFile(BytesIO(BODY)), claimed_sha256=SHA
        )

    async def owners() -> list:
        return list((await db_session.execute(select(Document.patient_id))).scalars())

    return map_patient, upload, owners


@pytest.mark.asyncio
async def test_every_patient_gets_the_file_once(shared_file) -> None:
    map_patient, upload, owners = shared_file
    patients = {(await map_patient(0)).id, (await map_patient(1)).id}

    assert (await upload())["status"] == "received"
    # The agent uploads the same bytes again for the second attachment.
    assert (await upload())["status"] == "already_received"

    stored = await owners()
    assert len(stored) == 2
    assert set(stored) == patients


@pytest.mark.asyncio
async def test_retry_only_attaches_what_was_missing(shared_file, db_session) -> None:
    map_patient, upload, owners = shared_file
    first = (await map_patient(0)).id

    with pytest.raises(HTTPException) as exc:
        await upload()
    assert exc.value.status_code == 409
    await db_session.rollback()  # what the request's session does
    assert await owners() == [first]

    second = (await map_patient(1)).id
    assert (await upload())["status"] == "received"
    assert sorted(await owners()) == sorted([first, second])
