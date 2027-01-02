"""Undoing a performed treatment puts its consumables back in stock (#1359).

Over HTTP through odontogram, so the real ``treatment.deleted`` /
``treatment.status_changed`` payloads reach this module's handlers.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership
from app.modules.inventory.models import StockMovement
from tests.test_treatments import _ensure_clinic_and_patient, _seed_catalog_items


async def _prep(
    db_session: AsyncSession,
    client: AsyncClient,
    h: dict,
    stock: str = "10",
    *,
    catalog_key: str = "crown_id",
):
    ctx = await _ensure_clinic_and_patient(db_session, client, h)
    # Inventory and link management are admin-only by default.
    await db_session.execute(
        update(ClinicMembership)
        .where(ClinicMembership.clinic_id == UUID(ctx["clinic_id"]))
        .values(role="admin")
    )
    await db_session.commit()
    cat = await _seed_catalog_items(db_session, ctx["clinic_id"])
    r = await client.post(
        "/api/v1/inventory/",
        headers=h,
        json={"name": "Zirconia blank", "stock_quantity": stock, "min_quantity": "0"},
    )
    assert r.status_code == 201, r.text
    item_id = r.json()["data"]["id"]
    r = await client.post(
        "/api/v1/treatment_consumables/",
        headers=h,
        json={"catalog_item_id": cat[catalog_key], "inventory_item_id": item_id, "quantity": "1"},
    )
    assert r.status_code == 201, r.text
    return ctx, cat, item_id, r.json()["data"]["id"]


async def _crown(client: AsyncClient, h: dict, patient_id: str, cat: dict, tooth: int) -> str:
    r = await client.post(
        f"/api/v1/odontogram/patients/{patient_id}/treatments",
        headers=h,
        json={"catalog_item_id": cat["crown_id"], "tooth_numbers": [tooth], "status": "planned"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


async def _perform(client: AsyncClient, h: dict, tid: str) -> None:
    r = await client.patch(f"/api/v1/odontogram/treatments/{tid}/perform", headers=h, json={})
    assert r.status_code == 200, r.text


async def _stock(client: AsyncClient, h: dict, item_id: str) -> Decimal:
    r = await client.get(f"/api/v1/inventory/{item_id}", headers=h)
    assert r.status_code == 200, r.text
    return Decimal(str(r.json()["data"]["stock_quantity"]))


async def _ledger(db_session: AsyncSession, item_id: str, tid: str) -> list[tuple[str, Decimal]]:
    db_session.expire_all()
    rows = (
        await db_session.execute(
            select(StockMovement.reason, StockMovement.delta)
            .where(
                StockMovement.inventory_item_id == UUID(item_id),
                StockMovement.reference_type == "treatment_performance",
                StockMovement.reference_id == UUID(tid),
            )
            .order_by(StockMovement.created_at, StockMovement.delta)
        )
    ).all()
    return sorted((reason, Decimal(delta)) for reason, delta in rows)


@pytest.mark.asyncio
@pytest.mark.parametrize(("catalog_key", "units"), [("crown_id", 3), ("bridge_id", 1)])
async def test_multi_tooth_consumption_and_undo(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict, catalog_key: str, units: int
):
    """Three per-tooth crowns use three blanks, a per-role bridge uses one (#1363)."""
    ctx, cat, item_id, link_id = await _prep(
        db_session, client, auth_headers, catalog_key=catalog_key
    )
    r = await client.post(
        f"/api/v1/odontogram/patients/{ctx['patient_id']}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": cat[catalog_key],
            "scope": "multi_tooth",
            "tooth_numbers": [14, 15, 16],
            "status": "planned",
        },
    )
    assert r.status_code == 201, r.text
    tid = r.json()["data"]["id"]
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == 10 - units
    assert await _ledger(db_session, item_id, tid) == [("consumption", Decimal(-units))]

    # Changing the link must only affect future performances.
    r = await client.patch(
        f"/api/v1/treatment_consumables/{link_id}", headers=auth_headers, json={"quantity": "0.5"}
    )
    assert r.status_code == 200, r.text
    r = await client.put(
        f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers, json={"status": "planned"}
    )
    assert r.status_code == 200, r.text
    assert await _stock(client, auth_headers, item_id) == 10
    assert await _ledger(db_session, item_id, tid) == [
        ("consumption", Decimal(-units)),
        ("correction", Decimal(units)),
    ]
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == 10 - Decimal("0.5") * units


@pytest.mark.asyncio
async def test_deleting_a_performed_treatment_returns_its_consumables(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, _ = await _prep(db_session, client, auth_headers)
    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 16)
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("9")

    r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text

    assert await _stock(client, auth_headers, item_id) == Decimal("10")
    assert await _ledger(db_session, item_id, tid) == [
        ("consumption", Decimal("-1")),
        ("correction", Decimal("1")),
    ]


@pytest.mark.asyncio
async def test_back_to_planned_returns_stock_and_re_perform_deducts_again(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, _ = await _prep(db_session, client, auth_headers)
    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 26)
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("9")

    r = await client.put(
        f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers, json={"status": "planned"}
    )
    assert r.status_code == 200, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("10")

    # Performing it again is a new use of the material.
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("9")

    # And deleting it now reverses only the outstanding deduction.
    r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("10")
    assert await _ledger(db_session, item_id, tid) == [
        ("consumption", Decimal("-1")),
        ("consumption", Decimal("-1")),
        ("correction", Decimal("1")),
        ("correction", Decimal("1")),
    ]


@pytest.mark.asyncio
async def test_reversal_returns_what_was_deducted_not_the_current_link(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, link_id = await _prep(db_session, client, auth_headers)
    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 36)
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("9")

    # The link changes after the performance; the undo must not follow it.
    r = await client.patch(
        f"/api/v1/treatment_consumables/{link_id}", headers=auth_headers, json={"quantity": "3"}
    )
    assert r.status_code == 200, r.text

    r = await client.put(
        f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers, json={"status": "planned"}
    )
    assert r.status_code == 200, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("10")

    # Deleting the now-planned treatment has nothing left to reverse.
    r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("10")


@pytest.mark.asyncio
async def test_reversal_of_a_clamped_deduction_returns_only_what_was_applied(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, _ = await _prep(db_session, client, auth_headers, stock="0.5")
    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 46)
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("0")

    r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("0.5")
