"""Searches ignore case and diacritics (#1377).

``ILIKE`` never matched ``rodriguez`` against ``Rodríguez``. The patient
search and the lists that match a patient's name now compare through the
``search_fold`` SQL function.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.core.text_search import SEARCH_FOLD_SQL, fold_contains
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

    for query in ("%", "r_driguez", "rodr\\", "％", "r＿driguez", "rodr＼"):
        assert await _names(client, auth_headers, test_clinic, query) == set(), query


@pytest.mark.asyncio
@pytest.mark.parametrize("term", ["%", "_", "\\", "％", "＿", "＼"])
async def test_fold_contains_matches_only_literal_characters(
    db_session: AsyncSession, test_clinic: Clinic, term: str
) -> None:
    for name in ("A%B", "A_B", "A\\B", "A％B", "A＿B", "A＼B", "AXB", "AB"):
        db_session.add(Patient(clinic_id=test_clinic.id, first_name=name, last_name="Test"))
    await db_session.flush()
    has_unaccent = await db_session.scalar(select(func.search_fold("％"))) == "%"
    matches = await db_session.scalars(
        select(Patient.first_name).where(
            Patient.clinic_id == test_clinic.id, fold_contains(Patient.first_name, term)
        )
    )
    expected = {f"A{term}B"}
    if has_unaccent:
        for literal, wide in (("%", "％"), ("_", "＿"), ("\\", "＼")):
            if term in (literal, wide):
                expected = {f"A{literal}B", f"A{wide}B"}
    assert set(matches) == expected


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
    from app.modules.billing.models import Invoice
    from app.modules.billing.service import InvoiceService
    from app.modules.budget.models import Budget
    from app.modules.budget.service import BudgetService
    from app.modules.payments.models import Payment
    from app.modules.payments.service import PaymentService
    from app.modules.treatment_plan.models import TreatmentPlan
    from app.modules.treatment_plan.service import TreatmentPlanService

    clinic_id = test_clinic.id
    user_id = await db_session.scalar(
        select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == clinic_id)
    )
    patient = Patient(clinic_id=clinic_id, first_name="Ana", last_name="Rodríguez")
    db_session.add(patient)
    await db_session.flush()
    invoice = Invoice(
        clinic_id=clinic_id,
        patient_id=patient.id,
        created_by=user_id,
        invoice_number="FAC-001",
        total=Decimal("85.00"),
    )
    budget = Budget(
        clinic_id=clinic_id,
        patient_id=patient.id,
        created_by=user_id,
        budget_number="PRES-001",
        total=Decimal("85.00"),
        valid_from=date(2026, 12, 1),
        valid_until=date(2027, 1, 1),
    )
    payment = Payment(
        clinic_id=clinic_id,
        patient_id=patient.id,
        recorded_by=user_id,
        amount=Decimal("85.00"),
        currency="EUR",
        method="cash",
        payment_date=date(2026, 12, 22),
    )
    plan = TreatmentPlan(
        clinic_id=clinic_id,
        patient_id=patient.id,
        created_by=user_id,
        plan_number="PLAN-001",
        title="Revisión",
    )
    db_session.add_all([invoice, budget, payment, plan])
    await db_session.commit()

    for list_records, record in (
        (InvoiceService.list_invoices, invoice),
        (BudgetService.list_budgets, budget),
        (PaymentService.list, payment),
        (TreatmentPlanService.list, plan),
    ):
        rows, total = await list_records(db_session, clinic_id, search="rodriguez")
        assert total == 1
        assert [row.id for row in rows] == [record.id]
        assert await list_records(db_session, clinic_id, search="rodrigo") == ([], 0)


@pytest.mark.asyncio
async def test_contact_and_supplier_search_match_accented_names(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    from app.modules.contacts.service import ContactService
    from app.modules.suppliers.schemas import SupplierCreate
    from app.modules.suppliers.service import SupplierService

    contact, supplier = await SupplierService.create_supplier(
        db_session, test_clinic.id, SupplierCreate(name="María Muñoz")
    )
    assert await ContactService.list_contacts(db_session, test_clinic.id, search="munoz") == (
        [contact],
        1,
    )
    assert await SupplierService.list_suppliers(db_session, test_clinic.id, search="maria") == (
        [(contact, supplier)],
        1,
    )


def test_migration_carries_the_same_sql_as_the_helper() -> None:
    """``pat_0005`` is a frozen copy: it must not drift from the helper."""
    from pathlib import Path

    migration = (
        Path(__file__).parents[1]
        / "app/modules/patients/migrations/versions/pat_0005_search_fold.py"
    ).read_text(encoding="utf-8")
    assert SEARCH_FOLD_SQL in migration
