"""Agreed price of each instalment when adding a recurring item to a plan."""

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.catalog.models import (
    TreatmentCatalogItem,
    TreatmentCategory,
    TreatmentOdontogramMapping,
    VatType,
)


@pytest.fixture
async def setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    clinic = Clinic(
        id=uuid4(),
        name="Ortho Clinic",
        tax_id="B11111111",
        address={"street": "a", "city": "b"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="dentist")
    )
    vat = VatType(clinic_id=clinic.id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db_session.add(vat)
    await db_session.flush()
    cat = TreatmentCategory(clinic_id=clinic.id, key="orto", names={"es": "O"}, is_system=True)
    db_session.add(cat)
    await db_session.flush()
    monthly = TreatmentCatalogItem(
        clinic_id=clinic.id,
        category_id=cat.id,
        internal_code="ORTO-MES",
        names={"es": "Mensualidad Ortodoncia"},
        default_price=Decimal("85.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        is_recurring=True,
        vat_type_id=vat.id,
    )
    plain = TreatmentCatalogItem(
        clinic_id=clinic.id,
        category_id=cat.id,
        internal_code="ORTO-ENT",
        names={"es": "Entrada"},
        default_price=Decimal("750.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=vat.id,
    )
    db_session.add_all([monthly, plain])
    await db_session.flush()
    for item in (monthly, plain):
        db_session.add(
            TreatmentOdontogramMapping(
                clinic_id=clinic.id,
                catalog_item_id=item.id,
                odontogram_treatment_type="orthodontic_bracket",
                clinical_category="ortodoncia",
                visualization_rules=[],
                visualization_config={},
            )
        )
    await db_session.commit()
    patient = await client.post(
        "/api/v1/patients",
        headers=auth_headers,
        json={"first_name": "Luis", "last_name": "Soto", "phone": "+34666333444"},
    )
    return {
        "patient_id": patient.json()["data"]["id"],
        "monthly_id": str(monthly.id),
        "plain_id": str(plain.id),
    }


async def _plan(client: AsyncClient, headers: dict, setup: dict) -> str:
    r = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=headers,
        json={"patient_id": setup["patient_id"], "title": "Ortho"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


async def _planned(client: AsyncClient, headers: dict, setup: dict, key: str) -> str:
    r = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=headers,
        json={"catalog_item_id": setup[key], "scope": "global_mouth", "status": "planned"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


def _add(plan_id: str) -> str:
    return f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items"


@pytest.mark.asyncio
async def test_installment_unit_price_sets_sessions_and_total(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "monthly_id")
    r = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 12, "installment_unit_price": "80.00"},
    )
    assert r.status_code == 201, r.text
    item = r.json()["data"]
    sessions = item["sessions"]
    assert len(sessions) == 12
    assert {Decimal(str(s["amount"])) for s in sessions} == {Decimal("80.00")}
    assert Decimal(str(item["treatment"]["price_snapshot"])) == Decimal("960.00")


@pytest.mark.asyncio
async def test_without_unit_price_the_catalog_price_applies(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "monthly_id")
    r = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 12},
    )
    assert r.status_code == 201, r.text
    item = r.json()["data"]
    assert {Decimal(str(s["amount"])) for s in item["sessions"]} == {Decimal("85.00")}
    assert Decimal(str(item["treatment"]["price_snapshot"])) == Decimal("1020.00")


@pytest.mark.asyncio
async def test_unit_price_needs_installments(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "plain_id")
    r = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installment_unit_price": "10.00"},
    )
    assert r.status_code == 422, r.text


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["0", "-5", "80.123"])
async def test_unit_price_must_be_a_positive_amount(
    client: AsyncClient, auth_headers: dict, setup: dict, bad: str
) -> None:
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "monthly_id")
    r = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 3, "installment_unit_price": bad},
    )
    assert r.status_code == 422, r.text


@pytest.mark.asyncio
async def test_unit_price_requires_price_override_permission(
    client: AsyncClient, auth_headers: dict, setup: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    plan_router = importlib.import_module("app.modules.treatment_plan.router")

    async def _deny(*_args, **_kwargs) -> bool:
        return False

    monkeypatch.setattr(plan_router, "has_permission_for", _deny)
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "monthly_id")
    denied = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 12, "installment_unit_price": "80.00"},
    )
    assert denied.status_code == 403, denied.text
    # Without the price the same user can still add the instalments at the catalog price.
    ok = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 12},
    )
    assert ok.status_code == 201, ok.text


@pytest.mark.asyncio
async def test_unit_price_survives_changing_the_number_of_instalments(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    plan_id = await _plan(client, auth_headers, setup)
    treatment_id = await _planned(client, auth_headers, setup, "monthly_id")
    added = await client.post(
        _add(plan_id),
        headers=auth_headers,
        json={"treatment_id": treatment_id, "installments": 6, "installment_unit_price": "80"},
    )
    assert added.status_code == 201, added.text
    item_id = added.json()["data"]["id"]
    changed = await client.put(
        f"{_add(plan_id)}/{item_id}/installments",
        headers=auth_headers,
        json={"installments": 8},
    )
    assert changed.status_code == 200, changed.text
    amounts = {Decimal(str(s["amount"])) for s in changed.json()["data"]["sessions"]}
    assert amounts == {Decimal("80.00")}
