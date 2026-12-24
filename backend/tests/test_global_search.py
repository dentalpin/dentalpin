"""Global record search (#1875): permissions, tenancy, accents, no leaks."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.core.search import SearchHit, SearchProvider, search_registry
from app.modules.agenda.models import Appointment
from app.modules.billing.models import Invoice
from app.modules.budget.models import Budget
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment

URL = "/api/v1/search"


def _headers(headers: dict, clinic: Clinic) -> dict:
    return {**headers, "X-Clinic-ID": str(clinic.id)}


async def _world(db: AsyncSession, clinic: Clinic) -> dict:
    """Two Rodríguez patients with records, plus one in another clinic."""
    user_id = (
        await db.execute(
            select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == clinic.id)
        )
    ).scalar_one()
    ana = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Ana",
        last_name="Rodríguez Gil",
        phone="612000111",
        date_of_birth=date(1984, 3, 2),
    )
    luis = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Luis", last_name="Rodríguez Pérez")
    pedro = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Pedro", last_name="Sanz")
    other_clinic = Clinic(id=uuid4(), name="Other", tax_id="B00000000", settings={})
    db.add(other_clinic)
    await db.flush()
    stranger = Patient(
        id=uuid4(), clinic_id=other_clinic.id, first_name="Eva", last_name="Rodríguez Ajena"
    )
    db.add_all([ana, luis, pedro, stranger])
    await db.flush()
    start = datetime.now(UTC) + timedelta(days=3)
    db.add(
        Appointment(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=ana.id,
            professional_id=user_id,
            start_time=start,
            end_time=start + timedelta(minutes=30),
            treatment_type="Secret treatment",
            status="scheduled",
        )
    )
    db.add(
        Budget(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=luis.id,
            budget_number="PRES-2026-0007",
            valid_from=date(2026, 12, 1),
            valid_until=date(2027, 1, 1),
            created_by=user_id,
            total=Decimal("640.00"),
        )
    )
    db.add(
        Invoice(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=ana.id,
            invoice_number="FAC-2026-0123",
            created_by=user_id,
            total=Decimal("85.00"),
        )
    )
    db.add(
        Payment(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=ana.id,
            amount=Decimal("85.00"),
            currency="EUR",
            method="cash",
            payment_date=date(2026, 12, 22),
            reference="BIZUM-ABC",
            recorded_by=user_id,
        )
    )
    await db.commit()
    return {"ana": ana, "luis": luis, "pedro": pedro, "stranger": stranger}


async def _search(client: AsyncClient, headers: dict, clinic: Clinic, q: str) -> dict:
    response = await client.post(URL, json={"q": q}, headers=_headers(headers, clinic))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return {g["key"]: g for g in response.json()["data"]["groups"]}


@pytest.mark.asyncio
async def test_surname_finds_records_grouped_by_type_without_accents(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    world = await _world(db_session, test_clinic)

    for q in ("rodriguez", "RODRÍGUEZ", "  rodriguez  "):
        groups = await _search(client, auth_headers, test_clinic, q)
        assert {h["title"] for h in groups["patients"]["hits"]} == {
            "Ana Rodríguez Gil",
            "Luis Rodríguez Pérez",
        }, q
        assert set(groups) == {"patients", "appointments", "budgets", "invoices", "payments"}

    groups = await _search(client, auth_headers, test_clinic, "rodriguez")
    ana_hit = next(h for h in groups["patients"]["hits"] if h["title"].startswith("Ana"))
    assert ana_hit["to"] == f"/patients/{world['ana'].id}"
    assert ana_hit["subtitle"] == "612000111 · 1984"
    assert groups["invoices"]["hits"][0]["subtitle"] == "FAC-2026-0123"
    assert groups["invoices"]["hits"][0]["to"].startswith("/invoices/")
    assert groups["budgets"]["hits"][0]["to"].startswith("/budgets/")
    assert groups["appointments"]["hits"][0]["to"].startswith("/appointments?date=")
    assert groups["payments"]["hits"][0]["to"] == f"/patients/{world['ana'].id}"


@pytest.mark.asyncio
async def test_document_number_and_payment_reference_are_found(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _world(db_session, test_clinic)

    groups = await _search(client, auth_headers, test_clinic, "fac-2026-0123")
    assert set(groups) == {"invoices"}
    groups = await _search(client, auth_headers, test_clinic, "bizum")
    assert set(groups) == {"payments"}


@pytest.mark.asyncio
async def test_other_clinics_records_never_appear(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _world(db_session, test_clinic)

    groups = await _search(client, auth_headers, test_clinic, "ajena")
    assert groups == {}


@pytest.mark.asyncio
async def test_only_providers_the_user_can_open_run(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _world(db_session, test_clinic)
    from app.core.search import router as search_router

    denied = {"billing.read", "payments.record.read"}

    async def fake_has_permission(db, clinic_id, role, permission):  # noqa: ANN001
        return permission not in denied

    monkeypatch.setattr(search_router, "has_permission_for", fake_has_permission)
    groups = await _search(client, auth_headers, test_clinic, "rodriguez")
    assert set(groups) == {"patients", "appointments", "budgets"}
    response = await client.post(
        URL, json={"q": "rodriguez"}, headers=_headers(auth_headers, test_clinic)
    )
    available = {a["key"] for a in response.json()["data"]["available"]}
    assert available == {"patients", "appointments", "budgets"}


@pytest.mark.asyncio
async def test_hits_carry_no_clinical_content(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _world(db_session, test_clinic)

    response = await client.post(
        URL, json={"q": "rodriguez"}, headers=_headers(auth_headers, test_clinic)
    )
    assert "Secret treatment" not in response.text
    assert "treatment" not in response.text.lower()


@pytest.mark.asyncio
async def test_short_or_blank_queries_return_nothing(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _world(db_session, test_clinic)

    for q in ("", "  ", "r"):
        assert await _search(client, auth_headers, test_clinic, q) == {}
    # A typed wildcard stays literal.
    assert await _search(client, auth_headers, test_clinic, "%%") == {}


@pytest.mark.asyncio
async def test_groups_are_capped_and_flag_more(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    for i in range(8):
        db_session.add(
            Patient(id=uuid4(), clinic_id=test_clinic.id, first_name=f"P{i}", last_name="Mora")
        )
    await db_session.commit()

    groups = await _search(client, auth_headers, test_clinic, "mora")
    assert len(groups["patients"]["hits"]) == 3
    assert groups["patients"]["has_more"] is True


@pytest.mark.asyncio
async def test_show_more_returns_one_group_with_more_hits(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
) -> None:
    for i in range(8):
        db_session.add(
            Patient(id=uuid4(), clinic_id=test_clinic.id, first_name=f"P{i}", last_name="Mora")
        )
    await db_session.commit()

    response = await client.post(
        URL, json={"q": "mora", "group": "patients"}, headers=_headers(auth_headers, test_clinic)
    )
    data = response.json()["data"]
    assert [g["key"] for g in data["groups"]] == ["patients"]
    assert len(data["groups"][0]["hits"]) == 8
    assert data["groups"][0]["has_more"] is False
    keys = {a["key"] for a in data["available"]}
    assert {"patients", "appointments", "budgets", "invoices", "payments"} <= keys

    other = await client.post(
        URL, json={"q": "mora", "group": "nope"}, headers=_headers(auth_headers, test_clinic)
    )
    assert other.json()["data"]["groups"] == []


@pytest.mark.asyncio
async def test_a_failing_provider_neither_breaks_the_rest_nor_logs_the_query(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _world(db_session, test_clinic)

    async def boom(db, clinic_id, query, limit):  # noqa: ANN001
        raise RuntimeError(f"database said no to {query}")

    async def fine(db, clinic_id, query, limit):  # noqa: ANN001
        return [SearchHit(id=uuid4(), title="Still here", to="/x")]

    search_registry._providers["zz_boom"] = SearchProvider(
        key="zz_boom", label="Boom", permission="patients.read", handler=boom, order=900
    )
    search_registry._providers["zz_fine"] = SearchProvider(
        key="zz_fine", label="Fine", permission="patients.read", handler=fine, order=901
    )
    try:
        with caplog.at_level(logging.DEBUG):
            groups = await _search(client, auth_headers, test_clinic, "secretword612")
        assert "zz_fine" in groups
        assert "secretword612" not in caplog.text
        assert "zz_boom" in caplog.text
    finally:
        search_registry._providers.pop("zz_boom", None)
        search_registry._providers.pop("zz_fine", None)


@pytest.mark.asyncio
async def test_search_requires_login(client: AsyncClient) -> None:
    response = await client.post(URL, json={"q": "rodriguez"})
    assert response.status_code in (401, 403)
