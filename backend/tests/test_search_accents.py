"""Searches ignore case and diacritics (#1377).

``ILIKE`` never matched ``rodriguez`` against ``Rodríguez``. The patient
search and the lists that match a patient's name now compare through the
``search_fold`` SQL function.
"""

from __future__ import annotations

import re
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.text_search import SEARCH_FOLD_SQL
from app.modules.patients.models import Patient


async def _add_patients(db: AsyncSession, clinic: Clinic) -> None:
    for first, last in [
        ("Ana", "Rodríguez Gil"),
        ("Luis", "RODRÍGUEZ Pérez"),
        ("Pedro", "Rodrigo Sanz"),
        ("Marta", "García"),
        ("Jesús", "Núñez"),
        ("Łukasz", "Wójcik"),
    ]:
        db.add(Patient(id=uuid4(), clinic_id=clinic.id, first_name=first, last_name=last))
    await db.commit()


async def _names(client: AsyncClient, headers: dict, clinic: Clinic, search: str) -> set[str]:
    response = await client.get(
        "/api/v1/patients",
        params={"search": search},
        headers={**headers, "X-Clinic-ID": str(clinic.id)},
    )
    assert response.status_code == 200, response.text
    return {p["first_name"] for p in response.json()["data"]}


@pytest.mark.asyncio
async def test_patient_search_ignores_accents_and_case(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _add_patients(db_session, test_clinic)

    for query in ("rodriguez", "RODRIGUEZ", "Rodríguez", "RODRÍGUEZ"):
        assert await _names(client, auth_headers, test_clinic, query) == {"Ana", "Luis"}, query
    # A partial term folds too: "rodrí" is "rodri", which also starts "Rodrigo".
    assert await _names(client, auth_headers, test_clinic, "rodrí") == {"Ana", "Luis", "Pedro"}
    assert await _names(client, auth_headers, test_clinic, "garcia") == {"Marta"}
    assert await _names(client, auth_headers, test_clinic, "garcía") == {"Marta"}
    # Several terms, in either order, with and without accents.
    assert await _names(client, auth_headers, test_clinic, "ana rodriguez") == {"Ana"}
    assert await _names(client, auth_headers, test_clinic, "rodriguez luis") == {"Luis"}
    # "ñ" folds to "n" on both sides.
    for query in ("nunez", "núñez", "NUNEZ"):
        assert await _names(client, auth_headers, test_clinic, query) == {"Jesús"}, query
    assert await _names(client, auth_headers, test_clinic, "jesus") == {"Jesús"}
    # Other alphabets the unaccent extension covers.
    assert await _names(client, auth_headers, test_clinic, "lukasz") == {"Łukasz"}


@pytest.mark.asyncio
async def test_patient_search_literals_still_literal(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _add_patients(db_session, test_clinic)

    assert await _names(client, auth_headers, test_clinic, "%") == set()
    assert await _names(client, auth_headers, test_clinic, "r_driguez") == set()
    assert await _names(client, auth_headers, test_clinic, "rodr\\") == set()


@pytest.mark.asyncio
async def test_fold_function_handles_null_and_empty(db_session: AsyncSession) -> None:
    row = (await db_session.execute(text("SELECT search_fold(NULL), search_fold('')"))).one()
    assert row[0] is None
    assert row[1] == ""


@pytest.mark.asyncio
async def test_builtin_fallback_table_matches_the_extension(db_session: AsyncSession) -> None:
    """The ``translate()`` fallback folds every listed character like ``unaccent``."""
    src = re.search(r"fold_from text := '([^']*)'", SEARCH_FOLD_SQL)
    dst = re.search(r"fold_to text := '([^']*)'", SEARCH_FOLD_SQL)
    assert src and dst
    assert len(src.group(1)) == len(dst.group(1))
    ext = (
        await db_session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'unaccent'"))
    ).scalar()
    if not ext:
        pytest.skip("unaccent is not enabled here: only the fallback is in use")
    rows = (
        await db_session.execute(
            text(
                "SELECT c, search_fold(c), translate(lower(c), :src, :dst) "
                "FROM unnest(string_to_array(:chars, NULL)) AS c"
            ),
            {"src": src.group(1), "dst": dst.group(1), "chars": src.group(1)},
        )
    ).all()
    assert rows
    assert [r for r in rows if r[1] != r[2]] == []


@pytest.mark.asyncio
async def test_lists_that_match_patient_names_accept_accent_free_terms(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    """Invoice, payment and quote lists run the folded search without error."""
    from app.modules.billing.service import InvoiceService
    from app.modules.budget.service import BudgetService
    from app.modules.payments.service import PaymentService

    await _add_patients(db_session, test_clinic)
    invoices, total = await InvoiceService.list_invoices(
        db_session, test_clinic.id, search="rodriguez"
    )
    assert (invoices, total) == ([], 0)
    budgets, total = await BudgetService.list_budgets(
        db_session, test_clinic.id, search="rodriguez"
    )
    assert (budgets, total) == ([], 0)
    payments, total = await PaymentService.list(db_session, test_clinic.id, search="rodriguez")
    assert (payments, total) == ([], 0)


def test_migration_carries_the_same_sql_as_the_helper() -> None:
    """``pat_0005`` is a frozen copy: it must not drift from the helper."""
    from pathlib import Path

    migration = (
        Path(__file__).parents[1]
        / "app/modules/patients/migrations/versions/pat_0005_search_fold.py"
    ).read_text(encoding="utf-8")
    assert SEARCH_FOLD_SQL in migration
