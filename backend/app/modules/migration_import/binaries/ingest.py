"""Receiver for the sync-agent upload flow.

The external agent (lives in dental-bridge) walks the clinic's image
root, computes sha256 for each file, and POSTs every binary to
``/api/v1/migration_import/jobs/{id}/binaries`` along with the sha256
in a form field. We:

1. Read the uploaded body and verify its sha256 matches the claim
   (the agent could be buggy or compromised — never trust the form).
2. Look up every :class:`FileStaging` row by ``(job_id, sha256)``; a file
   attached twice in the source has one row per attachment.
3. Resolve the owning patient of each via :class:`EntityMapping`.
4. Hand off to :class:`media.DocumentService.create_document` so the
   bytes live in the storage backend, get a thumbnail, etc.
5. Flip ``FileStaging.status`` to ``received`` and store the document id.

Returning a 404 is the agent's signal to retry later (e.g. the
``patient_document`` mapping hadn't been written yet when the binary
arrived). The agent is expected to back off + retry.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..events import publish_binary_resolved
from ..mappers.document import DOCUMENT_ENTITY_TYPE
from ..models import EntityMapping, FileStaging, ImportJob

logger = logging.getLogger(__name__)


async def ingest_binary(
    db: AsyncSession,
    *,
    job: ImportJob,
    file: UploadFile,
    claimed_sha256: str,
) -> dict[str, Any]:
    """Receive one binary from the sync agent. See module docstring."""
    body = await file.read()
    actual_sha = hashlib.sha256(body).hexdigest()
    if actual_sha != claimed_sha256.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"sha256 mismatch: claimed={claimed_sha256} actual={actual_sha}",
        )

    stagings = await _find_stagings(db, job_id=job.id, sha256=actual_sha)
    if not stagings:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no FileStaging row for sha256={actual_sha} in job {job.id}",
        )
    pending = [row for row in stagings if row.status != "received"]
    if not pending:
        return {
            "staging_id": str(stagings[0].id),
            "document_id": str(stagings[0].resolved_document_id),
            "status": "already_received",
        }

    stored: list[tuple[FileStaging, Any]] = []
    for staging in pending:
        patient_id = await _resolve_patient_for_staging(db, staging=staging)
        if patient_id is None:
            continue
        document = await _store_document(
            db, job=job, staging=staging, patient_id=patient_id, body=body
        )
        stored.append((staging, document))

    for staging, document in stored:
        await publish_binary_resolved(job.id, staging.id, document.id)

    if len(stored) < len(pending):
        # Agent should retry: the patient_document mapping likely hasn't
        # been written yet (execute pipeline still running). Keep what was
        # stored; the retry skips it and only attaches the rest.
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="parent patient not yet mapped — retry once execute completes",
        )

    staging, document = stored[0]
    return {
        "staging_id": str(staging.id),
        "document_id": str(document.id),
        "status": "received",
    }


async def _store_document(
    db: AsyncSession, *, job: ImportJob, staging: FileStaging, patient_id: Any, body: bytes
) -> Any:
    """Attach the file to one patient and mark its staging row received."""
    # Late import keeps the module loadable when media isn't installed
    # (e.g. uninstall test of media; though we depend on it so this is
    # mostly defensive). Mime/document_type come from the staging hint.
    from app.modules.media.service import DocumentService

    title = staging.relative_path.rsplit("/", 1)[-1] or "documento importado"

    document = await DocumentService.create_document(
        db=db,
        clinic_id=staging.clinic_id,
        patient_id=patient_id,
        user_id=job.created_by,
        file_data=body,
        original_filename=title,
        mime_type=staging.mime_hint or "application/octet-stream",
        document_type="imported",
        title=title,
        description=f"Importado dental-bridge (job {job.id})",
    )

    staging.status = "received"
    staging.resolved_document_id = document.id
    staging.received_at = datetime.now(UTC)
    await db.flush()
    return document


async def _find_stagings(db: AsyncSession, *, job_id: Any, sha256: str) -> list[FileStaging]:
    """Every manifest entry with this content: one file can belong to two
    patients, or twice to the same one.

    The rows are locked because the agent then uploads the same bytes once
    per entry, and two uploads at the same time would both store them.
    """
    result = await db.execute(
        select(FileStaging)
        .where(
            FileStaging.job_id == job_id,
            FileStaging.sha256 == sha256,
        )
        .order_by(FileStaging.canonical_uuid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


async def _resolve_patient_for_staging(db: AsyncSession, *, staging: FileStaging) -> Any | None:
    """Walk the parent chain to find the owning patient_id.

    Today only ``patient_document`` parents resolve through the
    document mapper, which writes the entity mapping with
    ``dentalpin_table='patients'`` (and ``dentalpin_id=<patient.id>``).
    Other parent entity types (consent, prescription, ...) need their
    own mappers + this resolver branch.
    """
    if staging.parent_entity_type != DOCUMENT_ENTITY_TYPE:
        return None
    result = await db.execute(
        select(EntityMapping.dentalpin_id).where(
            EntityMapping.clinic_id == staging.clinic_id,
            EntityMapping.entity_type == DOCUMENT_ENTITY_TYPE,
            EntityMapping.source_canonical_uuid == staging.parent_canonical_uuid,
        )
    )
    return result.scalar_one_or_none()
