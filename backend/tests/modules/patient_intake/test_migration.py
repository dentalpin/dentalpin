"""Verify the intake branch installs and rolls back independently."""

import asyncio
import subprocess
from pathlib import Path

import asyncpg
import pytest

from app.config import settings

pytestmark = pytest.mark.alembic_roundtrip
BACKEND_ROOT = Path(__file__).resolve().parents[3]
INTAKE_TABLES = {
    "patient_intake_form_versions",
    "patient_intake_submissions",
    "patient_intake_consent_provenance",
}


def migrate(*args):
    subprocess.run(["alembic", *args], cwd=BACKEND_ROOT, check=True)


async def schema_state():
    conn = await asyncpg.connect(settings.DATABASE_URL.replace("+asyncpg", ""))
    try:
        tables = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        columns = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND ("
            "(table_name = 'notification_preferences' AND column_name = 'verified_consents') OR "
            "(table_name = 'clinic_notification_settings' AND column_name = 'care_without_consent'))"
        )
        heads = await conn.fetch("SELECT version_num FROM alembic_version")
        return (
            {row["tablename"] for row in tables},
            {row["column_name"] for row in columns},
            {row["version_num"] for row in heads},
        )
    finally:
        await conn.close()


def test_intake_migration_branch_round_trip():
    migrate("upgrade", "patient_intake@head")
    tables, _, _ = asyncio.run(schema_state())
    assert {*INTAKE_TABLES, "patients"} <= tables

    migrate("upgrade", "heads")
    installed, consent_columns, heads = asyncio.run(schema_state())
    assert "patient_consents" in installed
    assert "verified_consents" in consent_columns
    migrate("downgrade", "patient_intake@-2")
    remaining, remaining_columns, _ = asyncio.run(schema_state())
    assert remaining == installed - INTAKE_TABLES
    assert remaining_columns == consent_columns

    migrate("upgrade", "patient_intake@head")
    assert asyncio.run(schema_state()) == (installed, consent_columns, heads)


def test_notifications_verified_consent_revision_round_trips_independently():
    migrate("upgrade", "heads")
    tables, consent_columns, heads = asyncio.run(schema_state())
    assert consent_columns == {"verified_consents", "care_without_consent"}
    assert INTAKE_TABLES <= tables
    assert "notif_0010" in heads

    migrate("downgrade", "notif_0010@-1")
    assert asyncio.run(schema_state()) == (
        tables,
        {"verified_consents"},
        (heads - {"notif_0010"}) | {"notif_0009"},
    )
    migrate("downgrade", "notif_0009@-1")
    # notif_0008 is not a stored head: online_booking's ob_0003 depends on it.
    assert asyncio.run(schema_state()) == (tables, set(), heads - {"notif_0010"})

    migrate("upgrade", "notif_0010")
    assert asyncio.run(schema_state()) == (tables, consent_columns, heads)
