"""A refund imports whatever its canonical UUID sorts as (#1449).

Positive payments and refunds (negative ``PagoCli``) share the DPMF
``payment`` table, which is read ``ORDER BY canonical_uuid``. A refund
resolves its original through ``EntityMapping``, so when its UUID sorted
first the original was not mapped yet and the refund was dropped with
``payment.refund_unmappable``. The pipeline now runs every positive
payment before any refund. This test builds a real DPMF file and runs
the whole ``_run_pipeline`` with the same data in both UUID orders.
"""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import User
from app.modules.migration_import.models import ImportJob, ImportWarning
from app.modules.migration_import.service import ImportJobService
from app.modules.payments.models import Payment, Refund

_LOW = "aaaaaaaa-0000-4000-8000-000000000000"
_HIGH = "bbbbbbbb-0000-4000-8000-000000000000"

_Row = tuple[str, str, dict[str, Any]]


def _build_dpmf(path: Path, entities: dict[str, list[_Row]]) -> None:
    """Write a minimal spec-compliant DPMF (same layout as test_dpmf_reader)."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA user_version = 1")
        conn.execute("CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "CREATE TABLE _entities (entity_type TEXT PRIMARY KEY, row_count INTEGER NOT NULL, "
            "schema_version TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE _files (canonical_uuid TEXT PRIMARY KEY, parent_entity_type TEXT NOT NULL, "
            "parent_canonical_uuid TEXT NOT NULL, relative_path TEXT NOT NULL, "
            "declared_size_bytes INTEGER, sha256 TEXT, mime_hint TEXT)"
        )
        conn.execute(
            "CREATE TABLE _warnings (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, "
            "source_id TEXT, severity TEXT NOT NULL, code TEXT NOT NULL, message TEXT NOT NULL, "
            "raw_data TEXT)"
        )
        meta = {
            "format_version": "0.1.0",
            "source_system": "gesden",
            "source_adapter_version": "0.0.1",
            "exporter_tool": "dental-bridge",
            "exporter_version": "0.1.0",
            "exported_at": "2026-05-17T00:00:00Z",
            "tenant_label": "test",
            "source_schema_fingerprint": "sha256:test",
            "integrity_hash_algo": "sha256",
            "integrity_hash": "PENDING",
        }
        conn.executemany("INSERT INTO _meta (key, value) VALUES (?, ?)", list(meta.items()))
        for entity_type, rows in entities.items():
            conn.execute(
                f'CREATE TABLE "{entity_type}" (canonical_uuid TEXT PRIMARY KEY, '
                "source_id TEXT NOT NULL, source_system TEXT NOT NULL, payload TEXT NOT NULL, "
                "raw_source_data TEXT NOT NULL, extracted_at TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO _entities VALUES (?, ?, ?)", (entity_type, len(rows), "0.1.0")
            )
            for canonical_uuid, source_id, payload in rows:
                conn.execute(
                    f'INSERT INTO "{entity_type}" VALUES (?, ?, ?, ?, ?, ?)',
                    (
                        canonical_uuid,
                        source_id,
                        "gesden",
                        json.dumps(payload),
                        "{}",
                        "2026-05-17T00:00:00Z",
                    ),
                )
        conn.commit()
    finally:
        conn.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payment_uuid", "refund_uuid"),
    [(_LOW, _HIGH), (_HIGH, _LOW)],
    ids=["payment_sorts_first", "refund_sorts_first"],
)
async def test_refund_imports_in_either_uuid_order(
    db_session, test_clinic, tmp_path: Path, payment_uuid: str, refund_uuid: str
) -> None:
    admin_id = (
        await db_session.execute(select(User.id).where(User.email == "test@example.com"))
    ).scalar_one()
    patient_uuid = str(uuid4())
    client_uuid = str(uuid4())
    path = tmp_path / "refund_order.dpm"
    _build_dpmf(
        path,
        {
            "patient": [(patient_uuid, "10", {"given_name": "Ana", "family_name": "Lopez"})],
            "patient_client_link": [
                (str(uuid4()), "l1", {"patient_uuid": patient_uuid, "client_uuid": client_uuid})
            ],
            "payment": [
                (
                    payment_uuid,
                    "pay1",
                    {
                        "client_uuid": client_uuid,
                        "amount": "100.00",
                        "payment_kind": 1,
                        "paid_on": "2024-03-01",
                    },
                ),
                (
                    refund_uuid,
                    "pay2",
                    {
                        "client_uuid": client_uuid,
                        "amount": "-100.00",
                        "payment_kind": 1,
                        "paid_on": "2024-03-05",
                        "related_payment_uuid": payment_uuid,
                    },
                ),
            ],
        },
    )
    job = ImportJob(
        clinic_id=test_clinic.id,
        created_by=admin_id,
        status="executing",
        original_filename="refund_order.dpm",
        file_path=str(path),
        file_size=path.stat().st_size,
    )
    db_session.add(job)
    await db_session.commit()

    await ImportJobService._run_pipeline(db_session, job, passphrase=None)

    codes = (
        (await db_session.execute(select(ImportWarning.code).where(ImportWarning.job_id == job.id)))
        .scalars()
        .all()
    )
    assert "payment.refund_unmappable" not in codes

    payments = (
        (await db_session.execute(select(Payment).where(Payment.clinic_id == test_clinic.id)))
        .scalars()
        .all()
    )
    refunds = (
        (await db_session.execute(select(Refund).where(Refund.clinic_id == test_clinic.id)))
        .scalars()
        .all()
    )
    assert [p.amount for p in payments] == [Decimal("100.00")]
    assert [(r.payment_id, r.amount) for r in refunds] == [(payments[0].id, Decimal("100.00"))]
    # Every row counted once even though refunds run in a second pass.
    await db_session.refresh(job)
    assert job.processed_entities == 4
