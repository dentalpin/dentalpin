"""Production reports use the same signed earned entries as the payments summary."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.seed_rbac import seed_rbac
from app.core.auth.service import create_access_token
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.odontogram.models import ToothRecord, Treatment, TreatmentTooth
from app.modules.patients.models import Patient
from app.modules.payments.events import on_session_completed, on_treatment_performed
from app.modules.payments.models import PatientEarnedEntry, Payment, Refund

ENDPOINT = "/api/v1/reports/payments/production-by-professional"
SUMMARY = "/api/v1/payments/reports/by-professional"
DATES = {"date_from": "2026-01-14", "date_to": "2026-01-15"}
START = datetime(2026, 1, 14, 6, tzinfo=UTC)
LAST_MINUTE = datetime(2026, 1, 16, 5, 59, tzinfo=UTC)


async def _member(db: AsyncSession, clinic_id: UUID, name: str, role: str) -> User:
    user = User(
        email=f"{uuid4()}@example.test", password_hash="x", first_name=name, last_name="Demo"
    )
    db.add(user)
    await db.flush()
    db.add(ClinicMembership(clinic_id=clinic_id, user_id=user.id, role=role))
    return user


def _headers(user: User) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {create_access_token(user.id, token_version=user.token_version)}"
    }


@pytest_asyncio.fixture
async def production(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> tuple[User, User, Treatment, BudgetItem]:
    db = db_session
    test_clinic.timezone = "America/Mexico_City"
    test_patient.first_name = "Paciente"
    test_patient.last_name = "Sintético"
    test_patient.national_id = "DEMO-ID"
    first = await _member(db, test_clinic.id, "=Primera", "dentist")
    second = await _member(db, test_clinic.id, "Segundo", "dentist")
    category = TreatmentCategory(clinic_id=test_clinic.id, key="demo", names={"es": "Demo"})
    db.add(category)
    await db.flush()
    catalog = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=category.id,
        internal_code="DEMO",
        names={"es": "@Restauración", "en": "Restoration"},
    )
    db.add(catalog)
    await db.flush()
    treatment = Treatment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        catalog_item_id=catalog.id,
        clinical_type="filling",
        scope="multi_tooth",
        status="performed",
        recorded_at=START,
    )
    budget = Budget(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        budget_number="SYNTH-01",
        valid_from=date(2026, 1, 1),
        status="accepted",
        created_by=first.id,
        global_discount_type="percentage",
        global_discount_value=Decimal("10"),
    )
    db.add_all([treatment, budget])
    await db.flush()
    line = BudgetItem(
        clinic_id=test_clinic.id,
        budget_id=budget.id,
        catalog_item_id=catalog.id,
        treatment_id=treatment.id,
        unit_price=Decimal("100"),
        line_subtotal=Decimal("100"),
        discount_type="absolute",
        discount_value=Decimal("20"),
        line_discount=Decimal("20"),
        line_total=Decimal("80"),
    )
    db.add(line)
    for number in (26, 25):
        tooth = ToothRecord(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            tooth_number=number,
            tooth_type="permanent",
        )
        db.add(tooth)
        await db.flush()
        db.add(
            TreatmentTooth(treatment_id=treatment.id, tooth_record_id=tooth.id, tooth_number=number)
        )
    await db.flush()
    common = {
        "clinic_id": test_clinic.id,
        "patient_id": test_patient.id,
        "catalog_item_id": catalog.id,
    }
    await on_treatment_performed(
        {
            **common,
            "treatment_id": treatment.id,
            "performed_by": first.id,
            "performed_at": START,
            "unit_price": "100.00",
        },
        db=db,
    )
    session_treatment = uuid4()
    for at, amount, description in (
        (LAST_MINUTE, "35.20", "Segunda sesión"),
        (datetime(2026, 1, 15, 5, 59, tzinfo=UTC), "20.30", "+Primera sesión"),
    ):
        await on_session_completed(
            {
                **common,
                "session_id": uuid4(),
                "treatment_id": session_treatment,
                "completed_by": second.id,
                "occurred_at": at,
                "amount": amount,
                "label": description,
            },
            db=db,
        )

    for at, amount, professional_id in (
        (START, "-12.75", first.id),
        (LAST_MINUTE, "5.00", None),
        (datetime(2026, 1, 14, 5, 59, tzinfo=UTC), "200.00", first.id),
        (datetime(2026, 1, 16, 6, tzinfo=UTC), "300.00", first.id),
    ):
        db.add(
            PatientEarnedEntry(
                **common,
                treatment_id=uuid4(),
                professional_id=professional_id,
                performed_at=at,
                amount=Decimal(amount),
                source_event="odontogram.treatment.performed",
            )
        )
    payment = Payment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        amount=Decimal("100"),
        currency="EUR",
        payment_date=START.date(),
        method="cash",
        recorded_by=first.id,
    )
    db.add(payment)
    await db.flush()
    db.add(
        Refund(
            clinic_id=test_clinic.id,
            payment_id=payment.id,
            amount=Decimal("6"),
            method="cash",
            reason_code="error",
            refunded_at=START,
            refunded_by=first.id,
        )
    )
    await db.commit()
    return first, second, treatment, line


@pytest.mark.asyncio
async def test_production_totals_and_details(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_patient: Patient,
    production: tuple[User, User, Treatment, BudgetItem],
):
    first, second, _, _ = production
    response = await client.get(ENDPOINT, headers=auth_headers, params=DATES)
    assert response.status_code == 200, response.text
    report = response.json()["data"]
    assert report["total"] == "119.75"
    assert len(report["professionals"]) == 3
    groups = {g["professional_id"]: g for g in report["professionals"]}
    dentist = groups[str(first.id)]
    assert dentist["professional_name"] == "=Primera Demo"
    assert dentist["total"] == "59.25"
    assert [item["total"] for item in dentist["treatments"]] == ["59.25"]
    discounted = next(e for e in dentist["entries"] if e["amount"] == "72.00")
    assert discounted["teeth"] == [25, 26]
    assert discounted["patient_name"] == "Paciente Sintético"
    assert discounted["patient_reference"] == str(test_patient.id)
    assert any(e["amount"] == "-12.75" for e in dentist["entries"])
    other = groups[str(second.id)]
    assert [
        (e["performed_date"], e["session_description"], e["amount"]) for e in other["entries"]
    ] == [
        ("2026-01-14", "+Primera sesión", "20.30"),
        ("2026-01-15", "Segunda sesión", "35.20"),
    ]
    assert [item["total"] for item in other["treatments"]] == ["55.50"]
    assert groups[None]["total"] == "5.00"

    summary = await client.get(SUMMARY, headers=auth_headers, params=DATES)
    assert summary.status_code == 200
    assert {g["professional_id"]: (g["total"], len(g["entries"])) for g in groups.values()} == {
        r["professional_id"]: (r["total_earned"], r["count"]) for r in summary.json()["data"]
    }


@pytest.mark.asyncio
async def test_filters_and_safe_csv(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_patient: Patient,
    production: tuple[User, User, Treatment, BudgetItem],
):
    first, _, _, _ = production
    for filter_value, expected in (
        ("unassigned", "5.00"),
        (str(first.id), "59.25"),
        (str(uuid4()), "0"),
    ):
        result = await client.get(
            ENDPOINT, headers=auth_headers, params={**DATES, "professional_id": filter_value}
        )
        assert result.status_code == 200
        assert result.json()["data"]["total"] == expected
    for params in (
        {"professional_id": "invalid"},
        {"date_to": "2026-01-01"},
        {"format": "pdf"},
        {"sort": "unknown"},
        {"order": "unknown"},
    ):
        result = await client.get(ENDPOINT, headers=auth_headers, params={**DATES, **params})
        assert result.status_code == 422

    response = await client.get(
        ENDPOINT,
        headers=auth_headers,
        params={**DATES, "format": "csv", "separator": ";", "decimal_separator": ","},
    )
    assert response.status_code == 200
    assert response.headers["content-disposition"].endswith('2026-01-14_2026-01-15.csv"')
    assert response.headers["cache-control"] == "no-store"
    rows = list(csv.DictReader(io.StringIO(response.text), delimiter=";"))
    assert len(rows) == 5
    assert list(rows[0]) == [
        "professional_id",
        "professional",
        "date",
        "patient_reference",
        "treatment",
        "session",
        "teeth",
        "amount",
    ]
    assert {r["patient_reference"] for r in rows} == {str(test_patient.id)}
    assert "'=Primera Demo" in {r["professional"] for r in rows}
    assert "'@Restauración" in {r["treatment"] for r in rows}
    assert "'+Primera sesión" in {r["session"] for r in rows}
    assert {r["amount"] for r in rows} == {"72,00", "-12,75", "20,30", "35,20", "5,00"}
    for private in (
        test_patient.full_name,
        test_patient.national_id,
        test_patient.phone,
        test_patient.email,
    ):
        assert private not in response.text

    only_unassigned = await client.get(
        ENDPOINT,
        headers=auth_headers,
        params={**DATES, "format": "csv", "professional_id": "unassigned"},
    )
    [row] = list(csv.DictReader(io.StringIO(only_unassigned.text)))
    assert row["professional_id"] == "unassigned"
    assert row["amount"] == "5.00"


@pytest.mark.asyncio
async def test_production_read_permission(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "RBAC_FROM_DB", True)
    await seed_rbac(db_session)
    role = await client.post(
        "/api/v1/roles",
        headers=auth_headers,
        json={"name": "production-reader", "permissions": ["reports.production.read"]},
    )
    assert role.status_code == 201, role.text
    reader = await _member(db_session, test_clinic.id, "Reader", "production-reader")
    denied = [
        await _member(db_session, test_clinic.id, name, name)
        for name in ("dentist", "assistant", "receptionist")
    ]
    await db_session.commit()
    for export_format in ("json", "csv"):
        params = {**DATES, "format": export_format}
        for headers in (auth_headers, _headers(reader)):
            assert (await client.get(ENDPOINT, headers=headers, params=params)).status_code == 200
        for member in denied:
            assert (
                await client.get(ENDPOINT, headers=_headers(member), params=params)
            ).status_code == 403


@pytest.mark.asyncio
async def test_report_is_clinic_scoped(
    db_session: AsyncSession,
    client: AsyncClient,
    test_patient: Patient,
    production: tuple[User, User, Treatment, BudgetItem],
):
    first, _, treatment, line = production
    other_clinic = Clinic(name="Otra clínica sintética", tax_id="SYNTH-B")
    db_session.add(other_clinic)
    await db_session.flush()
    admin = await _member(db_session, other_clinic.id, "Admin", "admin")
    await db_session.commit()
    response = await client.get(
        ENDPOINT, headers=_headers(admin), params={**DATES, "sort": "patient"}
    )
    assert response.status_code == 200
    assert response.json()["data"]["professionals"] == []

    # A legacy ledger reference can lack a same-clinic source. Keep its amount
    # without leaking any identifying detail or teeth from another clinic.
    db_session.add(
        PatientEarnedEntry(
            clinic_id=other_clinic.id,
            patient_id=test_patient.id,
            professional_id=first.id,
            treatment_id=treatment.id,
            catalog_item_id=line.catalog_item_id,
            source_session_id=uuid4(),
            performed_at=START,
            amount=Decimal("1"),
            source_event="legacy",
        )
    )
    await db_session.commit()
    response = await client.get(
        ENDPOINT, headers=_headers(admin), params={**DATES, "sort": "patient"}
    )
    [group] = response.json()["data"]["professionals"]
    assert group["professional_name"] is None
    [entry] = group["entries"]
    assert entry["patient_name"] is None
    assert entry["patient_reference"] is None
    assert entry["treatment_name"] is None
    assert entry["teeth"] == []


@pytest.mark.asyncio
async def test_production_row_sorting(
    db_session: AsyncSession,
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
):
    first = await _member(db_session, test_clinic.id, "Alba", "dentist")
    second = await _member(db_session, test_clinic.id, "Bruno", "dentist")
    foreign = Clinic(name="Demo externo", tax_id="SYNTH-EXT")
    db_session.add(foreign)
    await db_session.flush()
    beatriz = Patient(clinic_id=test_clinic.id, first_name="Beatriz", last_name="avila")
    missing = Patient(clinic_id=foreign.id, first_name="Demo", last_name="Externo")
    early_alvaro = Patient(clinic_id=test_clinic.id, first_name="alvaro", last_name="avila")
    late_alvaro = Patient(clinic_id=test_clinic.id, first_name="ÁLVARO", last_name="Ávila")
    ana = Patient(clinic_id=test_clinic.id, first_name="Ana", last_name="BERNAL")
    db_session.add_all([beatriz, missing, early_alvaro, late_alvaro, ana])
    await db_session.flush()
    for number, patient, professional, hour, amount, description in (
        (1, beatriz, first, 0, "-8", "Demo B"),
        (2, missing, first, 0, "64", "Demo B"),
        (4, early_alvaro, first, 1, "25", "Demo C"),
        (3, early_alvaro, first, 1, "25", "Demo A"),
        (5, late_alvaro, first, 2, "25", "Demo A"),
        (6, ana, first, 3, "100", "Demo C"),
        (7, ana, second, 0, "200", "Demo A"),
        (8, ana, None, 0, "300", "Demo A"),
    ):
        db_session.add(
            PatientEarnedEntry(
                id=UUID(int=number),
                clinic_id=test_clinic.id,
                patient_id=patient.id,
                professional_id=professional.id if professional else None,
                treatment_id=uuid4(),
                source_session_id=uuid4(),
                performed_at=START + timedelta(hours=hour),
                amount=Decimal(amount),
                description=description,
                source_event="treatment_plan.item_session_completed",
            )
        )
    await db_session.commit()

    default = await client.get(ENDPOINT, headers=auth_headers, params=DATES)
    assert default.status_code == 200
    baseline = default.json()["data"]
    assert baseline["total"] == "731.00"
    assert [group["professional_id"] for group in baseline["professionals"]] == [
        str(first.id),
        str(second.id),
        None,
    ]
    assert [item["treatment_name"] for item in baseline["professionals"][0]["treatments"]] == [
        "Demo B",
        "Demo A",
        "Demo C",
    ]

    for query, numbers in (
        ({}, [1, 2, 3, 4, 5, 6]),
        ({"sort": "date"}, [1, 2, 3, 4, 5, 6]),
        ({"sort": "date", "order": "desc"}, [6, 5, 3, 4, 1, 2]),
        ({"sort": "patient"}, [3, 4, 5, 1, 6, 2]),
        ({"sort": "patient", "order": "desc"}, [6, 1, 3, 4, 5, 2]),
        ({"sort": "amount"}, [6, 2, 3, 4, 5, 1]),
        ({"sort": "amount", "order": "asc"}, [1, 3, 4, 5, 2, 6]),
        ({"sort": "amount", "order": "desc"}, [6, 2, 3, 4, 5, 1]),
    ):
        params = {**DATES, **query}
        response = await client.get(ENDPOINT, headers=auth_headers, params=params)
        assert response.status_code == 200
        report = response.json()["data"]
        groups = report["professionals"]
        assert report["total"] == baseline["total"]
        assert [group["professional_id"] for group in groups] == [
            str(first.id),
            str(second.id),
            None,
        ]
        for group, original in zip(groups, baseline["professionals"], strict=True):
            assert group["total"] == original["total"]
            assert group["treatments"] == original["treatments"]
        assert [e["id"] for e in groups[0]["entries"]] == [str(UUID(int=n)) for n in numbers]
        if query == {"sort": "date"}:
            assert report == baseline
        response = await client.get(
            ENDPOINT, headers=auth_headers, params={**params, "format": "csv"}
        )
        assert response.status_code == 200
        rows = list(csv.DictReader(io.StringIO(response.text)))
        assert [
            (r["professional_id"], r["patient_reference"], r["amount"], r["session"]) for r in rows
        ] == [
            (
                g["professional_id"] or "unassigned",
                e["patient_reference"] or "",
                e["amount"],
                e["session_description"],
            )
            for g in groups
            for e in g["entries"]
        ]
