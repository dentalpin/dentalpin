"""Tests for the budget module."""

import re
import shutil
import subprocess
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.budget.pricing import allocate_global_discount, net_line_amount
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory, VatType
from app.modules.patients.models import Patient


@pytest.fixture
async def budget_clinic_setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    """Set up a clinic with patient and catalog item for budget tests."""
    # Get user from /me endpoint
    response = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = response.json()["data"]["user"]["id"]

    # Create clinic
    clinic = Clinic(
        id=uuid4(),
        name="Budget Test Clinic",
        tax_id="B99999999",
        address={"street": "Budget St", "city": "Madrid"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()

    # Create admin membership
    membership = ClinicMembership(
        id=uuid4(),
        user_id=user_id,
        clinic_id=clinic.id,
        role="admin",
    )
    db_session.add(membership)

    # Create VAT type
    vat_type = VatType(
        id=uuid4(),
        clinic_id=clinic.id,
        names={"es": "Exento", "en": "Exempt"},
        rate=0.0,
        is_default=True,
        is_system=True,
    )
    db_session.add(vat_type)
    await db_session.flush()

    # Create category
    category = TreatmentCategory(
        id=uuid4(),
        clinic_id=clinic.id,
        key="test_category",
        names={"es": "Test", "en": "Test"},
        display_order=1,
        is_active=True,
        is_system=False,
    )
    db_session.add(category)
    await db_session.flush()

    # Create catalog item
    catalog_item = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="TEST-001",
        names={"es": "Tratamiento Test", "en": "Test Treatment"},
        descriptions={"es": "Descripción", "en": "Description"},
        default_price=100.00,
        vat_type_id=vat_type.id,
        treatment_scope="whole_tooth",
        is_diagnostic=False,
        is_active=True,
        is_system=False,
    )
    db_session.add(catalog_item)

    # Create patient
    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Test",
        last_name="Patient",
        email="patient@test.com",
        phone="+34600000000",
        status="active",
    )
    db_session.add(patient)

    await db_session.commit()

    return {
        "clinic_id": str(clinic.id),
        "user_id": user_id,
        "patient_id": str(patient.id),
        "catalog_item_id": str(catalog_item.id),
        "vat_type_id": str(vat_type.id),
    }


# ============================================================================
# Budget CRUD Tests
# ============================================================================


@pytest.mark.asyncio
async def test_list_budgets(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test listing budgets."""
    response = await client.get(
        "/api/v1/budget/budgets",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert "data" in data
    assert isinstance(data["data"], list)
    assert "total" in data
    assert "page" in data


@pytest.mark.asyncio
async def test_create_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test creating a budget."""
    response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["patient"]["id"] == budget_clinic_setup["patient_id"]
    assert data["status"] == "draft"
    assert data["version"] == 1
    assert "budget_number" in data
    assert data["budget_number"].startswith("PRES-")


@pytest.mark.asyncio
async def test_get_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test getting a single budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Get budget
    response = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == budget_id


@pytest.mark.asyncio
async def test_update_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test updating a budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Update budget
    response = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        json={
            "valid_until": "2024-12-31",
            "patient_notes": "Test notes",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["valid_until"] == "2024-12-31"
    assert data["patient_notes"] == "Test notes"


@pytest.mark.asyncio
async def test_update_budget_clears_discount_dates_and_notes(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Removing a global discount, the expiry date or a note must remove it.

    The edit form sends ``null`` for a cleared field; the service used to skip
    every ``None``, so the discount stayed applied and the totals unchanged.
    """
    created = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": budget_clinic_setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    budget_id = created.json()["data"]["id"]
    url = f"/api/v1/budget/budgets/{budget_id}"
    await client.post(
        f"{url}/items",
        json={"catalog_item_id": budget_clinic_setup["catalog_item_id"], "quantity": 1},
        headers=auth_headers,
    )
    response = await client.put(
        url,
        json={
            "valid_until": "2024-12-31",
            "global_discount_type": "percentage",
            "global_discount_value": 10,
            "internal_notes": "internal",
            "patient_notes": "for the patient",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    discounted_total = float(response.json()["data"]["total"])

    response = await client.put(
        url,
        json={
            "valid_until": None,
            "global_discount_type": None,
            "global_discount_value": None,
            "internal_notes": None,
            "patient_notes": None,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["valid_until"] is None
    assert data["global_discount_type"] is None
    assert data["global_discount_value"] is None
    assert data["internal_notes"] is None
    assert data["patient_notes"] is None
    assert float(data["total"]) > discounted_total

    # Omitting a key still leaves it alone.
    response = await client.put(url, json={"patient_notes": "again"}, headers=auth_headers)
    assert response.json()["data"]["valid_from"] == "2024-01-01"


@pytest.mark.asyncio
async def test_delete_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test soft-deleting a budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Delete budget
    response = await client.delete(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    # Verify it's deleted (should return 404)
    get_response = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    assert get_response.status_code == 404


@pytest.mark.asyncio
async def test_delete_refuses_a_budget_that_left_draft(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Past draft a quote is a record (sent, signed, cancelled): it stays visible."""
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": budget_clinic_setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]
    cancelled = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel", json={}, headers=auth_headers
    )
    assert cancelled.status_code == 200, cancelled.text

    response = await client.delete(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert response.status_code == 409, response.text

    still_there = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert still_there.status_code == 200


# ============================================================================
# Budget Item Tests
# ============================================================================


@pytest.mark.asyncio
async def test_add_item_to_budget(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test adding an item to a budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 2,
            "tooth_number": 11,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["catalog_item_id"] == budget_clinic_setup["catalog_item_id"]
    assert data["quantity"] == 2
    assert data["tooth_number"] == 11
    assert float(data["unit_price"]) == 100.00
    assert float(data["line_total"]) == 200.00


@pytest.mark.asyncio
async def test_update_budget_item(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test updating a budget item."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item
    item_response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )
    item_id = item_response.json()["data"]["id"]

    # Update item
    response = await client.put(
        f"/api/v1/budget/budgets/{budget_id}/items/{item_id}",
        json={
            "quantity": 3,
            "notes": "Updated notes",
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["quantity"] == 3
    assert data["notes"] == "Updated notes"
    assert float(data["line_total"]) == 300.00


@pytest.mark.asyncio
async def test_remove_budget_item(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    budget_clinic_setup: dict,
):
    """Test removing an item from a budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item
    item_response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )
    item_id = item_response.json()["data"]["id"]

    # Remove item
    response = await client.delete(
        f"/api/v1/budget/budgets/{budget_id}/items/{item_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    # The tests share one session across requests (see conftest's
    # override_get_db, #188): expire so the follow-up GET re-reads the
    # DB instead of serving the identity-mapped items collection the
    # DELETE already emptied. Locally this failed deterministically
    # without it; production is unaffected (session per request).
    db_session.expire_all()

    # Verify budget has no items and totals no longer count the removed line
    budget_response = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    data = budget_response.json()["data"]
    assert len(data["items"]) == 0
    assert float(data["subtotal"]) == 0.0
    assert float(data["total"]) == 0.0


@pytest.mark.asyncio
async def test_item_with_discount(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test adding an item with discount."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item with percentage discount
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
            "discount_type": "percentage",
            "discount_value": 10,  # 10% discount
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert float(data["line_discount"]) == 10.00  # 10% of 100
    assert float(data["line_total"]) == 90.00


@pytest.mark.asyncio
async def test_update_item_explicit_null_clears_discount(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """PUT with ``discount_*: null`` clears the line discount and totals follow;
    ``null`` on a NOT NULL field (quantity) is ignored, not applied."""
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": budget_clinic_setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]
    item = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
            "discount_type": "percentage",
            "discount_value": 10,
            "notes": "keep me",
        },
        headers=auth_headers,
    )
    item_id = item.json()["data"]["id"]

    r = await client.put(
        f"/api/v1/budget/budgets/{budget_id}/items/{item_id}",
        json={"discount_type": None, "discount_value": None, "quantity": None},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["discount_type"] is None
    assert data["discount_value"] is None
    assert float(data["line_discount"]) == 0.00
    assert float(data["line_total"]) == 100.00
    assert data["quantity"] == 1  # null on NOT NULL field ignored
    assert data["notes"] == "keep me"  # omitted field untouched

    budget = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert float(budget.json()["data"]["total"]) == 100.00


# ============================================================================
# Workflow Tests
# ============================================================================


@pytest.mark.asyncio
async def test_send_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test sending a budget to patient."""
    # Create budget with items
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    # Send budget
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={},
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "sent"


@pytest.mark.asyncio
async def test_send_again_keeps_version_and_records_only_one_transition(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    budget_id = await _create_sendable_budget(client, auth_headers, budget_clinic_setup)
    path = f"/api/v1/budget/budgets/{budget_id}"
    versions = []
    for _ in range(2):
        response = await client.post(
            f"{path}/send", json={"send_method": "email"}, headers=auth_headers
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["id"] == budget_id and data["status"] == "sent"
        versions.append(data["version"])
    assert versions[0] == versions[1]
    history = await client.get(f"{path}/history", headers=auth_headers)
    actions = [entry["action"] for entry in history.json()["data"]]
    assert actions.count("sent") == 2
    assert actions.count("status_changed") == 1


async def _create_sendable_budget(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
) -> str:
    """Create a draft budget with one item and return its id."""
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )
    return budget_id


@pytest.mark.asyncio
async def test_send_budget_accepts_whatsapp_method(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    budget_clinic_setup: dict,
):
    """send_method=whatsapp follows the email path (issue #287 bug 5): the
    quote is marked sent and the notifications module writes an outbox row
    for the whatsapp send request."""
    from sqlalchemy import select

    from app.modules.notifications.models import CommunicationMessage

    budget_id = await _create_sendable_budget(client, auth_headers, budget_clinic_setup)

    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_method": "whatsapp"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "sent"

    rows = (
        (
            await db_session.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == UUID(budget_clinic_setup["clinic_id"]),
                    CommunicationMessage.template_key == "budget_sent",
                )
            )
        )
        .scalars()
        .all()
    )
    # Row exists: queued when a WhatsApp adapter/HSM is available, otherwise
    # an explicit skip (no_viable_channel) — never silence.
    assert len(rows) == 1
    assert rows[0].status in ("queued", "skipped")


@pytest.mark.asyncio
async def test_send_budget_whatsapp_requires_phone(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    budget_clinic_setup: dict,
):
    from sqlalchemy import update

    await db_session.execute(
        update(Patient)
        .where(Patient.id == UUID(budget_clinic_setup["patient_id"]))
        .values(phone=None)
    )
    await db_session.commit()

    budget_id = await _create_sendable_budget(client, auth_headers, budget_clinic_setup)
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_method": "whatsapp"},
        headers=auth_headers,
    )
    assert response.status_code == 400
    assert "phone" in response.json()["message"].lower()


@pytest.mark.asyncio
async def test_send_budget_rejects_unknown_method(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    budget_id = await _create_sendable_budget(client, auth_headers, budget_clinic_setup)
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_method": "sms"},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_send_budget_legacy_send_email_flag_still_works(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    budget_id = await _create_sendable_budget(client, auth_headers, budget_clinic_setup)
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "sent"


@pytest.mark.asyncio
async def test_accept_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test accepting a budget."""
    # Create and send budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={},
        headers=auth_headers,
    )

    # Accept budget with signature
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        json={
            "signature": {
                "signed_by_name": "Test Patient",
                "relationship_to_patient": "patient",
            }
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "accepted"

    budget_url = f"/api/v1/budget/budgets/{budget_id}"
    metadata = await client.get(f"{budget_url}/signature", headers=auth_headers)
    assert metadata.status_code == 200, metadata.text
    fingerprint = metadata.json()["data"]["document_hash"]
    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint or "")

    signed_pdf = await client.get(f"{budget_url}/pdf/signed", headers=auth_headers)
    assert signed_pdf.status_code == 200
    assert signed_pdf.content.startswith(b"%PDF")
    if shutil.which("pdftotext"):
        text = subprocess.run(
            ["pdftotext", "-", "-"], input=signed_pdf.content, capture_output=True, check=True
        ).stdout.decode("utf-8")
        assert fingerprint[:16] in text


@pytest.mark.asyncio
async def test_reject_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test rejecting a budget."""
    # Create and send budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={},
        headers=auth_headers,
    )

    # Reject budget
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/reject",
        json={
            "signature": {
                "signed_by_name": "Test Patient",
                "relationship_to_patient": "patient",
            }
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "rejected"


@pytest.mark.asyncio
async def test_cancel_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test cancelling a budget."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Cancel budget
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/cancel",
        json={},
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "cancelled"


@pytest.mark.asyncio
async def test_duplicate_budget(client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict):
    """Test duplicating a budget creates a new version."""
    # Create budget with items
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]
    budget_number = create_response.json()["data"]["budget_number"]

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    # Duplicate budget
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/duplicate",
        json={},
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["version"] == 2
    assert data["budget_number"] == budget_number  # Same number
    assert data["status"] == "draft"
    assert len(data["items"]) == 1  # Items copied


# ============================================================================
# Workflow Validation Tests
# ============================================================================


@pytest.mark.asyncio
async def test_cannot_edit_sent_budget(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test that sent budgets cannot be edited."""
    # Create and send budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={},
        headers=auth_headers,
    )

    # Try to update sent budget - should fail
    response = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        json={
            "patient_notes": "New notes",
        },
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_cannot_add_items_to_sent_budget(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test that items cannot be added to sent budgets."""
    # Create and send budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/send",
        json={},
        headers=auth_headers,
    )

    # Try to add item to sent budget - should fail
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_cannot_accept_draft_budget(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test that draft budgets cannot be directly accepted."""
    # Create budget without sending
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Try to accept draft budget - should fail
    response = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/accept",
        json={
            "signature": {
                "signed_by_name": "Test Patient",
                "relationship_to_patient": "patient",
            }
        },
        headers=auth_headers,
    )
    assert response.status_code == 400


# ============================================================================
# History and Versions Tests
# ============================================================================


@pytest.mark.asyncio
async def test_get_budget_history(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test getting budget history."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Get history
    response = await client.get(
        f"/api/v1/budget/budgets/{budget_id}/history",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert isinstance(data, list)
    # Should have at least 'created' entry
    assert len(data) >= 1


@pytest.mark.asyncio
async def test_get_budget_versions(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test getting budget versions."""
    # Create budget and duplicate
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Duplicate to create version 2
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/duplicate",
        json={},
        headers=auth_headers,
    )

    # Get versions
    response = await client.get(
        f"/api/v1/budget/budgets/{budget_id}/versions",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert "budget_number" in data
    assert "versions" in data
    assert len(data["versions"]) >= 2


# ============================================================================
# Authentication Tests
# ============================================================================


@pytest.mark.asyncio
async def test_budget_requires_authentication(client: AsyncClient):
    """Test that budget endpoints require authentication."""
    response = await client.get("/api/v1/budget/budgets")
    assert response.status_code == 401


# ============================================================================
# Totals Calculation Tests
# ============================================================================


@pytest.mark.asyncio
async def test_budget_totals_updated(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test that budget totals are updated when items change."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add first item
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    # Check totals
    budget = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    assert float(budget.json()["data"]["total"]) == 100.00

    # Add second item
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 2,
        },
        headers=auth_headers,
    )

    # Check updated totals
    budget = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    assert float(budget.json()["data"]["total"]) == 300.00  # 100 + 200


@pytest.mark.asyncio
async def test_global_discount_applied(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """Test that global discount is applied correctly."""
    # Create budget
    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
            "global_discount_type": "percentage",
            "global_discount_value": 10,
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]

    # Add item
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
        },
        headers=auth_headers,
    )

    # Check totals with global discount
    budget = await client.get(
        f"/api/v1/budget/budgets/{budget_id}",
        headers=auth_headers,
    )
    data = budget.json()["data"]
    assert float(data["subtotal"]) == 100.00
    assert float(data["total_discount"]) == 10.00  # 10% of 100
    assert float(data["total"]) == 90.00
    # Per-line share of the global discount, ex-tax (issue #167)
    assert float(data["items"][0]["global_discount_share"]) == 10.00


# ---------------------------------------------------------------------------
# Issue #167 — global discount proration (pure) + budget.accepted line snapshot
# ---------------------------------------------------------------------------


def _line(subtotal: str, discount: str, vat: float) -> SimpleNamespace:
    sub, disc = Decimal(subtotal), Decimal(discount)
    taxable = sub - disc
    tax = taxable * Decimal(str(vat)) / 100
    return SimpleNamespace(
        line_subtotal=sub, line_discount=disc, line_tax=tax, line_total=taxable + tax, vat_rate=vat
    )


def test_allocate_global_discount_percentage() -> None:
    items = [_line("100", "20", 0), _line("50", "0", 21)]
    assert allocate_global_discount("percentage", Decimal("10"), items) == [
        Decimal("8.00"),
        Decimal("5.00"),
    ]


def test_allocate_global_discount_absolute_matches_gross() -> None:
    """Σ share_i * (1 + vat_i) == D, so the invoice gross equals the quote gross."""
    items = [_line("100", "0", 0), _line("100", "0", 21)]
    shares = allocate_global_discount("absolute", Decimal("30"), items)
    gross = sum(
        (s * (1 + Decimal(str(i.vat_rate)) / 100) for s, i in zip(shares, items, strict=True)),
        Decimal("0"),
    )
    assert gross.quantize(Decimal("0.01")) == Decimal("30.00")
    assert all(s > 0 for s in shares)


def test_allocate_global_discount_absolute_clamped_and_zero_cases() -> None:
    items = [_line("40", "0", 0), _line("60", "0", 0)]
    assert allocate_global_discount("absolute", Decimal("500"), items) == [
        Decimal("40.00"),
        Decimal("60.00"),
    ]
    assert allocate_global_discount(None, None, items) == [Decimal("0.00"), Decimal("0.00")]
    assert allocate_global_discount("percentage", Decimal("10"), []) == []
    assert net_line_amount(items[0], Decimal("10")) == Decimal("30.00")


@pytest.mark.asyncio
async def test_budget_accepted_payload_carries_net_line_amounts(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """budget.accepted snapshots each line's ex-tax net amount (line + global discount)."""
    from app.core.events import event_bus

    create_response = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
            "global_discount_type": "percentage",
            "global_discount_value": 10,
        },
        headers=auth_headers,
    )
    budget_id = create_response.json()["data"]["id"]
    await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={
            "catalog_item_id": budget_clinic_setup["catalog_item_id"],
            "quantity": 1,
            "discount_type": "percentage",
            "discount_value": 20,
        },
        headers=auth_headers,
    )

    captured: list[dict] = []
    event_bus.subscribe("budget.accepted", captured.append)
    try:
        r = await client.post(
            f"/api/v1/budget/budgets/{budget_id}/accept",
            headers=auth_headers,
            json={"signature": {"signed_by_name": "Test", "relationship_to_patient": "patient"}},
        )
        assert r.status_code == 200, r.text
    finally:
        event_bus.unsubscribe("budget.accepted", captured.append)

    assert len(captured) == 1
    items = captured[0]["items"]
    assert len(items) == 1
    assert items[0]["net_amount"] == "72.00"  # 100 → 80 (line 20%) → 72 (global 10%)
    assert items[0]["quantity"] == 1


# ---------------------------------------------------------------------------
# Issue #181 — VAT on the discounted base, net price per line
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_global_discount_vat_on_discounted_base(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    budget_clinic_setup: dict,
):
    """Quote and invoice must agree on the discount/VAT split, not just the total.

    100 € line @21 % with 10 % global: discount 10.00 (ex-tax), VAT 18.90 on
    the discounted base, total 108.90 — and the line's net price is the total.
    """
    vat21 = VatType(
        id=uuid4(),
        clinic_id=budget_clinic_setup["clinic_id"],
        names={"es": "General", "en": "Standard"},
        rate=21.0,
        is_default=False,
        is_system=False,
    )
    db_session.add(vat21)
    catalog_item = await db_session.get(
        TreatmentCatalogItem, UUID(budget_clinic_setup["catalog_item_id"])
    )
    catalog_item.vat_type_id = vat21.id  # lines inherit the VAT from the catalog item
    await db_session.commit()

    r = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
            "global_discount_type": "percentage",
            "global_discount_value": 10,
        },
        headers=auth_headers,
    )
    budget_id = r.json()["data"]["id"]
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={"catalog_item_id": budget_clinic_setup["catalog_item_id"], "quantity": 1},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text

    data = (await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)).json()[
        "data"
    ]
    assert Decimal(data["subtotal"]) == Decimal("100.00")
    assert Decimal(data["total_discount"]) == Decimal("10.00")
    assert Decimal(data["total_tax"]) == Decimal("18.90")
    assert Decimal(data["total"]) == Decimal("108.90")
    item = data["items"][0]
    assert Decimal(item["line_total"]) == Decimal("121.00")  # pre-global, shown struck through
    assert Decimal(item["net_line_total"]) == Decimal("108.90")


@pytest.mark.asyncio
async def test_absolute_global_discount_total_and_net_lines_agree(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """An absolute global discount is a gross figure: total == items − D and
    Σ net_line_total == total."""
    r = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
            "global_discount_type": "absolute",
            "global_discount_value": 30,
        },
        headers=auth_headers,
    )
    budget_id = r.json()["data"]["id"]
    for qty in (1, 2):
        await client.post(
            f"/api/v1/budget/budgets/{budget_id}/items",
            json={"catalog_item_id": budget_clinic_setup["catalog_item_id"], "quantity": qty},
            headers=auth_headers,
        )
    data = (await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)).json()[
        "data"
    ]
    assert Decimal(data["total"]) == Decimal("270.00")
    assert Decimal(data["total_discount"]) == Decimal("30.00")
    assert sum(Decimal(i["net_line_total"]) for i in data["items"]) == Decimal(data["total"])


@pytest.mark.asyncio
async def test_budget_pdf_endpoints_accept_every_ui_language(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """#441: the pages send the viewer's language, so a locale the app ships
    must not be refused before the budget is even looked up. A missing budget
    answers 404 — what matters is that it is not a 422 from validation."""
    missing = uuid4()
    for path in (
        f"/api/v1/budget/budgets/{missing}/pdf",
        f"/api/v1/budget/budgets/{missing}/pdf/signed",
        f"/api/v1/budget/budgets/{missing}/pdf/preview",
    ):
        for locale in ("es", "en", "de", "hu", "ar"):
            resp = await client.get(f"{path}?locale={locale}", headers=auth_headers)
            assert resp.status_code == 404, (path, locale, resp.status_code)
        assert (await client.get(f"{path}?locale=xx", headers=auth_headers)).status_code == 422


# ---------------------------------------------------------------------------
# assigned_professional_id is a bare FK to users (tenancy)
# ---------------------------------------------------------------------------


async def _foreign_professional(db_session: AsyncSession) -> str:
    """A professional who is a member of some *other* clinic."""
    from app.core.auth.models import User

    other_clinic = Clinic(
        id=uuid4(),
        name="Other Clinic",
        tax_id="X99999999",
        address={"street": "elsewhere", "city": "Vigo"},
        settings={},
    )
    user = User(
        id=uuid4(),
        email=f"foreign-{uuid4().hex[:8]}@other.test",
        password_hash="x",
        first_name="Foreign",
        last_name="Professional",
        is_active=True,
    )
    db_session.add_all([other_clinic, user])
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user.id,
            clinic_id=other_clinic.id,
            role="dentist",
            is_professional=True,
        )
    )
    await db_session.commit()
    return str(user.id)


async def _draft_budget(client: AsyncClient, auth_headers: dict, setup: dict) -> str:
    created = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]["id"]


@pytest.mark.asyncio
async def test_update_rejects_a_professional_from_another_clinic(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, budget_clinic_setup: dict
):
    """``assigned_professional_id`` is a plain FK to ``users``, so without a
    membership check a budget could name — and then render back — a user
    belonging to a different clinic. It used to answer 200 and persist."""
    budget_id = await _draft_budget(client, auth_headers, budget_clinic_setup)
    foreign_id = await _foreign_professional(db_session)

    resp = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        json={"assigned_professional_id": foreign_id},
        headers=auth_headers,
    )

    assert resp.status_code == 400, resp.text
    assert "Invalid professional" in resp.json()["message"]

    # And nothing was written.
    after = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=auth_headers)
    assert after.json()["data"]["assigned_professional_id"] is None


@pytest.mark.asyncio
async def test_update_rejects_an_unknown_professional_with_400_not_500(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """An id that matches no user used to reach the database and come back
    as a ForeignKeyViolation, i.e. a 500 for what is a bad request."""
    budget_id = await _draft_budget(client, auth_headers, budget_clinic_setup)

    resp = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        json={"assigned_professional_id": str(uuid4())},
        headers=auth_headers,
    )

    assert resp.status_code == 400, resp.text


@pytest.mark.asyncio
async def test_create_rejects_a_professional_from_another_clinic(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, budget_clinic_setup: dict
):
    """The create path takes the same field and had the same gap."""
    foreign_id = await _foreign_professional(db_session)

    resp = await client.post(
        "/api/v1/budget/budgets",
        json={
            "patient_id": budget_clinic_setup["patient_id"],
            "valid_from": "2024-01-01",
            "assigned_professional_id": foreign_id,
        },
        headers=auth_headers,
    )

    assert resp.status_code == 400, resp.text


@pytest.mark.asyncio
async def test_assigning_a_real_professional_returns_the_nested_object(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, budget_clinic_setup: dict
):
    """The caller's own user is an admin member; make them a professional
    and assign them. The PUT response used to carry the new id with a
    stale ``assigned_professional`` (null, or the previous doctor) because
    the reload hit the identity map with the relationship already loaded."""
    from sqlalchemy import update as sa_update

    await db_session.execute(
        sa_update(ClinicMembership)
        .where(
            ClinicMembership.clinic_id == UUID(budget_clinic_setup["clinic_id"]),
            ClinicMembership.user_id == UUID(budget_clinic_setup["user_id"]),
        )
        .values(is_professional=True)
    )
    await db_session.commit()

    budget_id = await _draft_budget(client, auth_headers, budget_clinic_setup)
    resp = await client.put(
        f"/api/v1/budget/budgets/{budget_id}",
        json={"assigned_professional_id": budget_clinic_setup["user_id"]},
        headers=auth_headers,
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["assigned_professional_id"] == budget_clinic_setup["user_id"]
    assert data["assigned_professional"] is not None, "stale relationship on the PUT response"
    assert data["assigned_professional"]["id"] == budget_clinic_setup["user_id"]


@pytest.mark.asyncio
async def test_concurrent_accepts_sign_once(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict, db_session: AsyncSession
):
    """Two accepts at once (double click, or the patient link and reception)
    both read the unlocked status and both accepted: two signatures and
    budget.accepted published twice. The second now waits for the first and
    finds the budget already accepted."""
    import asyncio

    from sqlalchemy import func, select

    from app.database import async_session_maker
    from app.modules.budget.models import BudgetSignature
    from app.modules.budget.service import BudgetService
    from app.modules.budget.workflow import BudgetWorkflowError, BudgetWorkflowService

    r = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": budget_clinic_setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    budget_id = UUID(r.json()["data"]["id"])
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={"catalog_item_id": budget_clinic_setup["catalog_item_id"], "quantity": 1},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    await db_session.commit()
    clinic_id = UUID(budget_clinic_setup["clinic_id"])
    user_id = UUID(budget_clinic_setup["user_id"])

    async def accept(db):
        budget = await BudgetService.get_budget(db, clinic_id, budget_id)
        return await BudgetWorkflowService.accept_budget(
            db, budget, {"signed_by_name": "Test", "relationship_to_patient": "patient"}, user_id
        )

    async with async_session_maker() as first, async_session_maker() as second:
        second_budget = await BudgetService.get_budget(second, clinic_id, budget_id)
        await accept(first)
        other = asyncio.create_task(
            BudgetWorkflowService.accept_budget(
                second,
                second_budget,
                {"signed_by_name": "Test", "relationship_to_patient": "patient"},
                user_id,
            )
        )
        await asyncio.sleep(0.3)  # the second accept reaches the lock
        await first.commit()
        with pytest.raises(BudgetWorkflowError):
            await other
        await second.rollback()

    async with async_session_maker() as db:
        signatures = await db.scalar(
            select(func.count())
            .select_from(BudgetSignature)
            .where(BudgetSignature.budget_id == budget_id)
        )
    assert signatures == 1
