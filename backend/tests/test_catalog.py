"""Tests for the catalog module."""

from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.catalog.models import VatType


@pytest.fixture
async def catalog_clinic_setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    """Set up a clinic with the test user as admin for catalog tests."""
    # Get user from /me endpoint
    response = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = response.json()["data"]["user"]["id"]

    # Create clinic
    clinic = Clinic(
        id=uuid4(),
        name="Catalog Test Clinic",
        tax_id="B87654321",
        address={"street": "Catalog St", "city": "Madrid"},
        settings={"slot_duration_min": 15, "communication_language": "en"},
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

    # Create default VAT types for the clinic
    vat_exempt = VatType(
        id=uuid4(),
        clinic_id=clinic.id,
        names={"es": "Exento", "en": "Exempt"},
        rate=0.0,
        is_default=True,
        is_system=True,
    )
    vat_reduced = VatType(
        id=uuid4(),
        clinic_id=clinic.id,
        names={"es": "Reducido (10%)", "en": "Reduced (10%)"},
        rate=10.0,
        is_default=False,
        is_system=True,
    )
    vat_standard = VatType(
        id=uuid4(),
        clinic_id=clinic.id,
        names={"es": "General (21%)", "en": "Standard (21%)"},
        rate=21.0,
        is_default=False,
        is_system=True,
    )
    db_session.add_all([vat_exempt, vat_reduced, vat_standard])
    await db_session.commit()

    return {
        "clinic_id": str(clinic.id),
        "user_id": user_id,
        "vat_exempt_id": str(vat_exempt.id),
        "vat_reduced_id": str(vat_reduced.id),
        "vat_standard_id": str(vat_standard.id),
    }


@pytest.mark.asyncio
async def test_list_categories(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test listing treatment categories."""
    response = await client.get(
        "/api/v1/catalog/categories",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert "data" in data
    assert isinstance(data["data"], list)


@pytest.mark.asyncio
async def test_create_category(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test creating a treatment category."""
    response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "test_category",
            "names": {"es": "Categoría de Prueba", "en": "Test Category"},
            "display_order": 100,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["key"] == "test_category"
    assert data["names"]["es"] == "Categoría de Prueba"
    assert data["names"]["en"] == "Test Category"
    assert data["is_system"] is False


@pytest.mark.asyncio
async def test_create_category_duplicate_key(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test that duplicate category keys are rejected."""
    # Create first category
    await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "duplicate_key",
            "names": {"es": "Primera", "en": "First"},
        },
        headers=auth_headers,
    )

    # Try to create duplicate
    response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "duplicate_key",
            "names": {"es": "Segunda", "en": "Second"},
        },
        headers=auth_headers,
    )
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_update_category(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test updating a treatment category."""
    # Create category
    create_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "update_test",
            "names": {"es": "Original", "en": "Original"},
        },
        headers=auth_headers,
    )
    category_id = create_response.json()["data"]["id"]

    # Update category
    response = await client.put(
        f"/api/v1/catalog/categories/{category_id}",
        json={
            "names": {"es": "Actualizado", "en": "Updated"},
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["names"]["es"] == "Actualizado"
    assert data["names"]["en"] == "Updated"


@pytest.mark.asyncio
async def test_delete_category(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test deleting a treatment category."""
    # Create category
    create_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "delete_test",
            "names": {"es": "Para Borrar", "en": "To Delete"},
        },
        headers=auth_headers,
    )
    category_id = create_response.json()["data"]["id"]

    # Delete category
    response = await client.delete(
        f"/api/v1/catalog/categories/{category_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    # Verify it's deleted
    get_response = await client.get(
        f"/api/v1/catalog/categories/{category_id}",
        headers=auth_headers,
    )
    assert get_response.status_code == 404

    # Soft-deleted → can be reactivated through PUT (the categories UI relies on it)
    reactivate = await client.put(
        f"/api/v1/catalog/categories/{category_id}",
        json={"is_active": True},
        headers=auth_headers,
    )
    assert reactivate.status_code == 200, reactivate.text
    assert reactivate.json()["data"]["is_active"] is True
    get_response = await client.get(
        f"/api/v1/catalog/categories/{category_id}",
        headers=auth_headers,
    )
    assert get_response.status_code == 200


@pytest.mark.asyncio
async def test_list_catalog_items(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test listing catalog items."""
    response = await client.get(
        "/api/v1/catalog/items",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert "data" in data
    assert isinstance(data["data"], list)
    assert "total" in data
    assert "page" in data
    assert "page_size" in data


@pytest.mark.asyncio
async def test_create_catalog_item(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test creating a catalog item."""
    # First create a category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "item_test_category",
            "names": {"es": "Categoría", "en": "Category"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create catalog item with VAT type
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "TEST-001",
            "names": {"es": "Tratamiento de Prueba", "en": "Test Treatment"},
            "descriptions": {"es": "Descripción", "en": "Description"},
            "default_price": 100.00,
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
            "is_diagnostic": False,
            "requires_surfaces": False,
            "requires_appointment": True,
            "default_duration_minutes": 30,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["internal_code"] == "TEST-001"
    assert data["names"]["es"] == "Tratamiento de Prueba"
    assert float(data["default_price"]) == 100.00
    assert data["vat_type"]["rate"] == 0.0  # Check rate from VatType object
    assert data["vat_type_id"] == catalog_clinic_setup["vat_exempt_id"]
    assert data["is_system"] is False


@pytest.mark.asyncio
async def test_create_catalog_item_duplicate_code(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test that duplicate internal codes are rejected."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "dup_item_category",
            "names": {"es": "Cat", "en": "Cat"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create first item
    await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "DUP-001",
            "names": {"es": "Primero", "en": "First"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )

    # Try to create duplicate
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "DUP-001",
            "names": {"es": "Segundo", "en": "Second"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    assert response.status_code == 409


async def _item_category(client: AsyncClient, auth_headers: dict, key: str) -> str:
    response = await client.post(
        "/api/v1/catalog/categories",
        json={"key": key, "names": {"es": "Cat", "en": "Cat"}},
        headers=auth_headers,
    )
    return response.json()["data"]["id"]


@pytest.mark.asyncio
async def test_deleted_item_code_can_be_reused(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """A deleted treatment frees its internal code (#736).

    delete_item is a soft delete with no restore and the duplicate check
    skips deleted rows; a full unique constraint still counted the row,
    so the second create raised an unhandled IntegrityError (500).
    """
    category_id = await _item_category(client, auth_headers, "reuse_code_category")
    body = {
        "category_id": category_id,
        "internal_code": "REUSE-001",
        "names": {"es": "Primero", "en": "First"},
        "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
        "treatment_scope": "tooth",
    }
    first = await client.post("/api/v1/catalog/items", json=body, headers=auth_headers)
    assert first.status_code == 201
    deleted = await client.delete(
        f"/api/v1/catalog/items/{first.json()['data']['id']}", headers=auth_headers
    )
    assert deleted.status_code == 204

    second = await client.post(
        "/api/v1/catalog/items",
        json={**body, "names": {"es": "Segundo", "en": "Second"}},
        headers=auth_headers,
    )
    assert second.status_code == 201
    assert second.json()["data"]["internal_code"] == "REUSE-001"

    # The live item holds the code again.
    third = await client.post("/api/v1/catalog/items", json=body, headers=auth_headers)
    assert third.status_code == 409


@pytest.mark.asyncio
async def test_item_can_take_a_deleted_items_code(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Renaming an item to a deleted item's code is not a conflict (#736)."""
    category_id = await _item_category(client, auth_headers, "rename_code_category")
    common = {
        "category_id": category_id,
        "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
        "treatment_scope": "tooth",
    }
    gone = await client.post(
        "/api/v1/catalog/items",
        json={**common, "internal_code": "OLD-001", "names": {"es": "A", "en": "A"}},
        headers=auth_headers,
    )
    await client.delete(f"/api/v1/catalog/items/{gone.json()['data']['id']}", headers=auth_headers)
    kept = await client.post(
        "/api/v1/catalog/items",
        json={**common, "internal_code": "NEW-001", "names": {"es": "B", "en": "B"}},
        headers=auth_headers,
    )

    response = await client.put(
        f"/api/v1/catalog/items/{kept.json()['data']['id']}",
        json={"internal_code": "OLD-001"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["internal_code"] == "OLD-001"


@pytest.mark.asyncio
async def test_get_catalog_item(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test getting a single catalog item."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "get_item_category",
            "names": {"es": "Cat", "en": "Cat"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create item
    create_response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "GET-001",
            "names": {"es": "Obtener", "en": "Get"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    item_id = create_response.json()["data"]["id"]

    # Get item
    response = await client.get(
        f"/api/v1/catalog/items/{item_id}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["internal_code"] == "GET-001"


@pytest.mark.asyncio
async def test_update_catalog_item(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test updating a catalog item."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "update_item_category",
            "names": {"es": "Cat", "en": "Cat"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create item
    create_response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "UPD-001",
            "names": {"es": "Original", "en": "Original"},
            "default_price": 50.00,
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    item_id = create_response.json()["data"]["id"]

    # Update item
    response = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={
            "names": {"es": "Actualizado", "en": "Updated"},
            "default_price": 75.00,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["names"]["es"] == "Actualizado"
    assert float(data["default_price"]) == 75.00


@pytest.mark.asyncio
@pytest.mark.parametrize("cleared", ["", None], ids=["blank-input", "null"])
async def test_cleared_price_cost_and_duration_are_stored_empty(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict, cleared
):
    """The item modal resends the whole form: a cleared number input is ""."""
    cat = await client.post(
        "/api/v1/catalog/categories",
        json={"key": f"clear_item_category_{cleared!r}", "names": {"es": "Cat"}},
        headers=auth_headers,
    )
    category_id = cat.json()["data"]["id"]
    created = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": f"CLR-{cleared!r}",
            "names": {"es": "Limpieza"},
            "default_price": 50,
            "cost_price": 10,
            "default_duration_minutes": 30,
        },
        headers=auth_headers,
    )
    item_id = created.json()["data"]["id"]

    response = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={
            "names": {"es": "Limpieza"},
            "default_price": cleared,
            "cost_price": cleared,
            "default_duration_minutes": cleared,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["default_price"] is None
    assert data["cost_price"] is None
    assert data["default_duration_minutes"] is None

    # A field the client did not send is still left alone.
    response = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={"default_price": 40},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert float(response.json()["data"]["default_price"]) == 40
    assert response.json()["data"]["names"]["es"] == "Limpieza"


@pytest.mark.asyncio
async def test_create_item_with_blank_optional_numbers(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    cat = await client.post(
        "/api/v1/catalog/categories",
        json={"key": "blank_create_category", "names": {"es": "Cat"}},
        headers=auth_headers,
    )
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": cat.json()["data"]["id"],
            "internal_code": "BLANK-001",
            "names": {"es": "Sin precio"},
            "default_price": "",
            "cost_price": "",
            "default_duration_minutes": "",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["default_price"] is None


@pytest.mark.asyncio
async def test_delete_catalog_item(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test deleting a catalog item (soft delete)."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "delete_item_category",
            "names": {"es": "Cat", "en": "Cat"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create item
    create_response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "DEL-001",
            "names": {"es": "Borrar", "en": "Delete"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    item_id = create_response.json()["data"]["id"]

    # Delete item
    response = await client.delete(
        f"/api/v1/catalog/items/{item_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    # Verify it's not in list
    list_response = await client.get(
        "/api/v1/catalog/items",
        headers=auth_headers,
    )
    item_ids = [item["id"] for item in list_response.json()["data"]]
    assert item_id not in item_ids


@pytest.mark.asyncio
async def test_search_catalog_items(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test searching catalog items."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "search_category",
            "names": {"es": "Búsqueda", "en": "Search"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create items
    await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "SRCH-CORONA",
            "names": {"es": "Corona Dental", "en": "Dental Crown"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )

    await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "SRCH-EXTRAC",
            "names": {"es": "Extracción", "en": "Extraction"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )

    # Search by code
    response = await client.get(
        "/api/v1/catalog/items/search?q=CORONA",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) >= 1
    assert any("CORONA" in item["internal_code"] for item in data)

    # Search by name
    response = await client.get(
        "/api/v1/catalog/items/search?q=Extrac",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) >= 1


@pytest.mark.asyncio
async def test_search_returns_the_items_own_vat_type(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """The invoice line picker needs it: the default VAT type is exempt (#1028)."""
    category = await client.post(
        "/api/v1/catalog/categories",
        json={"key": "vat_search", "names": {"es": "Estética", "en": "Cosmetic"}},
        headers=auth_headers,
    )
    created = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category.json()["data"]["id"],
            "internal_code": "SRCH-BLANQ",
            "names": {"es": "Blanqueamiento", "en": "Whitening"},
            "vat_type_id": catalog_clinic_setup["vat_standard_id"],
            "treatment_scope": "global_mouth",
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    found = await client.get("/api/v1/catalog/items/search?q=BLANQ", headers=auth_headers)
    assert found.status_code == 200
    assert found.json()["data"][0]["vat_type_id"] == catalog_clinic_setup["vat_standard_id"]


@pytest.mark.asyncio
async def test_search_matches_name_values_not_locale_keys(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """A search matches the localized names, not the JSON keys (#1374).

    Casting ``names`` to text also matched ``{"es": ..., "en": ...}``'s
    keys, so "es", "en" or "fr" listed every item.
    """
    cat = await client.post(
        "/api/v1/catalog/categories",
        json={"key": "k1374", "names": {"es": "Categoria", "en": "Category"}},
        headers=auth_headers,
    )
    category_id = cat.json()["data"]["id"]
    for code, names in (
        ("K1374-A", {"es": "Corona", "en": "Crown", "fr": "Couronne"}),
        ("K1374-B", {"es": "Implante", "en": "Implant", "fr": "Implant"}),
        ("K1374-C", {"es": "Resina", "en": "Resin", "fr": "Composite"}),
        ("K1374-Ñ", {"en": "Removal", "es": "Extracción"}),
    ):
        created = await client.post(
            "/api/v1/catalog/items",
            json={
                "category_id": category_id,
                "internal_code": code,
                "names": names,
                "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
                "treatment_scope": "tooth",
            },
            headers=auth_headers,
        )
        assert created.status_code == 201, created.text

    async def listed(term: str) -> set[str]:
        res = await client.get(f"/api/v1/catalog/items?search={term}", headers=auth_headers)
        assert res.status_code == 200
        return {i["internal_code"] for i in res.json()["data"]}

    async def searched(term: str) -> set[str]:
        res = await client.get(f"/api/v1/catalog/items/search?q={term}", headers=auth_headers)
        assert res.status_code == 200
        return {i["internal_code"] for i in res.json()["data"]}

    for lookup in (listed, searched):
        # A locale key or JSON punctuation matches nothing it does not name.
        assert await lookup("es") == {"K1374-C"}
        assert await lookup("en") == set()
        assert await lookup("fr") == set()
        assert await lookup('":"') == set()
        # Names still match in every language, case-insensitively.
        assert await lookup("coron") == {"K1374-A"}
        assert await lookup("crown") == {"K1374-A"}
        assert await lookup("couronne") == {"K1374-A"}
        assert await lookup("IMPLANT") == {"K1374-B"}
        assert await lookup("extraccion") == {"K1374-Ñ"}
        assert await lookup("k1374-n") == {"K1374-Ñ"}
        # And the code still matches.
        assert await lookup("K1374-B") == {"K1374-B"}


@pytest.mark.asyncio
async def test_list_items_with_category_filter(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test filtering catalog items by category."""
    # Create two categories
    cat1_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "filter_cat_1",
            "names": {"es": "Cat 1", "en": "Cat 1"},
        },
        headers=auth_headers,
    )
    cat1_id = cat1_response.json()["data"]["id"]

    cat2_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "filter_cat_2",
            "names": {"es": "Cat 2", "en": "Cat 2"},
        },
        headers=auth_headers,
    )
    cat2_id = cat2_response.json()["data"]["id"]

    # Create items in each category
    await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": cat1_id,
            "internal_code": "FILT-CAT1",
            "names": {"es": "En Cat 1", "en": "In Cat 1"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )

    await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": cat2_id,
            "internal_code": "FILT-CAT2",
            "names": {"es": "En Cat 2", "en": "In Cat 2"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )

    # Filter by category 1
    response = await client.get(
        f"/api/v1/catalog/items?category_id={cat1_id}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    # All items should be from category 1
    for item in data:
        if item["internal_code"].startswith("FILT-"):
            assert item["category_id"] == cat1_id


@pytest.mark.asyncio
async def _seed_odontogram_test_items(db_session: AsyncSession, setup: dict) -> None:
    """Seed one mapped tooth item, one UNMAPPED global item and one UNMAPPED
    tooth item — mirrors production seeds where hygiene/diagnostic items carry
    no odontogram mapping."""
    from decimal import Decimal

    from app.modules.catalog.models import (
        TreatmentCatalogItem,
        TreatmentCategory,
        TreatmentOdontogramMapping,
    )

    clinic_id = setup["clinic_id"]
    cat = TreatmentCategory(
        clinic_id=clinic_id,
        key="preventivo",
        names={"es": "Preventivo"},
        is_system=True,
    )
    db_session.add(cat)
    await db_session.flush()

    mapped_tooth = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=cat.id,
        internal_code="TST-CROWN",
        names={"es": "Corona"},
        default_price=Decimal("500.00"),
        pricing_strategy="flat",
        treatment_scope="tooth",
        vat_type_id=setup["vat_exempt_id"],
    )
    unmapped_global = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=cat.id,
        internal_code="TST-CLEAN",
        names={"es": "Limpieza dental"},
        default_price=Decimal("60.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=setup["vat_exempt_id"],
    )
    unmapped_tooth = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=cat.id,
        internal_code="TST-NOMAP",
        names={"es": "Sin mapping"},
        default_price=Decimal("50.00"),
        pricing_strategy="flat",
        treatment_scope="tooth",
        vat_type_id=setup["vat_exempt_id"],
    )
    db_session.add_all([mapped_tooth, unmapped_global, unmapped_tooth])
    await db_session.flush()
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic_id,
            catalog_item_id=mapped_tooth.id,
            odontogram_treatment_type="crown",
            clinical_category="restauradora",
            visualization_rules=[],
            visualization_config={},
        )
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_get_odontogram_treatments(
    client: AsyncClient,
    auth_headers: dict,
    catalog_clinic_setup: dict,
    db_session: AsyncSession,
):
    """Mapped items keep their mapping; unmapped global items are returned with
    null mapping fields; unmapped tooth items are excluded."""
    await _seed_odontogram_test_items(db_session, catalog_clinic_setup)

    response = await client.get(
        "/api/v1/catalog/odontogram-treatments",
        headers=auth_headers,
    )
    assert response.status_code == 200
    items = {t["internal_code"]: t for t in response.json()["data"]}

    assert "TST-NOMAP" not in items  # unmapped tooth item excluded

    mapped = items["TST-CROWN"]
    assert mapped["odontogram_treatment_type"] == "crown"
    assert mapped["clinical_category"] == "restauradora"

    unmapped = items["TST-CLEAN"]
    assert unmapped["treatment_scope"] == "global_mouth"
    assert unmapped["odontogram_treatment_type"] is None
    assert unmapped["clinical_category"] is None
    assert unmapped["visualization_rules"] == []
    assert unmapped["category_key"] == "preventivo"


@pytest.mark.asyncio
async def test_get_odontogram_treatments_by_category(
    client: AsyncClient,
    auth_headers: dict,
    catalog_clinic_setup: dict,
    db_session: AsyncSession,
):
    """By-category grouping skips unmapped items — no null key appears."""
    await _seed_odontogram_test_items(db_session, catalog_clinic_setup)

    response = await client.get(
        "/api/v1/catalog/odontogram-treatments/by-category",
        headers=auth_headers,
    )
    assert response.status_code == 200
    grouped = response.json()["data"]
    assert isinstance(grouped, dict)
    assert "restauradora" in grouped
    assert None not in grouped and "null" not in grouped and "None" not in grouped


@pytest.mark.asyncio
async def test_catalog_item_with_odontogram_mapping(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test creating a catalog item with odontogram mapping."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "odonto_test_category",
            "names": {"es": "Odontograma", "en": "Odontogram"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create item with odontogram mapping
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "ODONTO-001",
            "names": {"es": "Con Mapeo", "en": "With Mapping"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
            "odontogram_mapping": {
                "odontogram_treatment_type": "crown",
                "clinical_category": "restauradora",
                "visualization_rules": [
                    {"layer": "cenital_pattern", "pattern": "outline", "color": "#3B82F6"}
                ],
                "visualization_config": {"color": "#3B82F6"},
            },
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["internal_code"] == "ODONTO-001"
    assert data["odontogram_mapping"] is not None
    assert data["odontogram_mapping"]["odontogram_treatment_type"] == "crown"


@pytest.mark.asyncio
async def test_catalog_requires_authentication(client: AsyncClient):
    """Test that catalog endpoints require authentication."""
    response = await client.get("/api/v1/catalog/items")
    assert response.status_code == 401

    response = await client.get("/api/v1/catalog/categories")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_catalog_item_pagination(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test catalog item pagination."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "pagination_category",
            "names": {"es": "Paginación", "en": "Pagination"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create multiple items
    for i in range(5):
        await client.post(
            "/api/v1/catalog/items",
            json={
                "category_id": category_id,
                "internal_code": f"PAGE-{i:03d}",
                "names": {"es": f"Item {i}", "en": f"Item {i}"},
                "vat_type": "exempt",
                "vat_rate": 0,
                "treatment_scope": "tooth",
            },
            headers=auth_headers,
        )

    # Test pagination
    response = await client.get(
        "/api/v1/catalog/items?page=1&page_size=2",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["data"]) <= 2
    assert data["page"] == 1
    assert data["page_size"] == 2
    assert data["total"] >= 5


@pytest.mark.asyncio
async def test_catalog_item_vat_types(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test different VAT types for catalog items."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "vat_category",
            "names": {"es": "IVA", "en": "VAT"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create exempt item (healthcare)
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "VAT-EXEMPT",
            "names": {"es": "Exento", "en": "Exempt"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["vat_type_id"] == catalog_clinic_setup["vat_exempt_id"]
    assert data["vat_type"]["rate"] == 0.0
    assert data["vat_type"]["names"]["en"] == "Exempt"

    # Create reduced VAT item
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "VAT-REDUCED",
            "names": {"es": "Reducido", "en": "Reduced"},
            "vat_type_id": catalog_clinic_setup["vat_reduced_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["vat_type_id"] == catalog_clinic_setup["vat_reduced_id"]
    assert data["vat_type"]["rate"] == 10.0

    # Create standard VAT item (cosmetic)
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "VAT-STANDARD",
            "names": {"es": "General", "en": "Standard"},
            "vat_type_id": catalog_clinic_setup["vat_standard_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["vat_type_id"] == catalog_clinic_setup["vat_standard_id"]
    assert data["vat_type"]["rate"] == 21.0


@pytest.mark.asyncio
async def test_catalog_item_treatment_scopes(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test different treatment scopes."""
    # Create category
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={
            "key": "scope_category",
            "names": {"es": "Alcance", "en": "Scope"},
        },
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    # Create whole tooth treatment
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "SCOPE-TOOTH",
            "names": {"es": "Diente Completo", "en": "Whole Tooth"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
            "requires_surfaces": False,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    assert response.json()["data"]["treatment_scope"] == "tooth"
    assert response.json()["data"]["requires_surfaces"] is False

    # Create surface-sensitive tooth treatment (requires_surfaces flag drives per-surface pricing).
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "SCOPE-SURFACE",
            "names": {"es": "Por Superficie", "en": "Per Surface"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
            "requires_surfaces": True,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    assert response.json()["data"]["treatment_scope"] == "tooth"
    assert response.json()["data"]["requires_surfaces"] is True


# ============================================================================
# VAT Types Management Tests
# ============================================================================


@pytest.mark.asyncio
async def test_list_vat_types(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test listing VAT types."""
    response = await client.get(
        "/api/v1/catalog/vat-types",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert "data" in data
    assert isinstance(data["data"], list)
    # Should have the 3 seeded VAT types
    assert len(data["data"]) >= 3


@pytest.mark.asyncio
async def test_get_default_vat_type(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test getting the default VAT type."""
    response = await client.get(
        "/api/v1/catalog/vat-types/default",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["is_default"] is True
    assert data["rate"] == 0.0  # Exempt is the default


@pytest.mark.asyncio
async def test_get_vat_type_by_id(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test getting a VAT type by ID."""
    vat_type_id = catalog_clinic_setup["vat_exempt_id"]
    response = await client.get(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == vat_type_id
    assert data["rate"] == 0.0


@pytest.mark.asyncio
async def test_create_vat_type(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test creating a new VAT type."""
    response = await client.post(
        "/api/v1/catalog/vat-types",
        json={
            "names": {"es": "Super Reducido", "en": "Super Reduced"},
            "rate": 4.0,
            "is_default": False,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["names"]["es"] == "Super Reducido"
    assert data["rate"] == 4.0
    assert data["is_default"] is False
    assert data["is_system"] is False


@pytest.mark.asyncio
async def test_update_vat_type(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test updating a VAT type."""
    # First create a non-system VAT type
    create_response = await client.post(
        "/api/v1/catalog/vat-types",
        json={
            "names": {"es": "Para Editar", "en": "To Edit"},
            "rate": 5.0,
        },
        headers=auth_headers,
    )
    vat_type_id = create_response.json()["data"]["id"]

    # Update it
    response = await client.put(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        json={
            "names": {"es": "Editado", "en": "Edited"},
            "rate": 7.0,
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["names"]["es"] == "Editado"
    assert data["rate"] == 7.0


@pytest.mark.asyncio
async def test_delete_vat_type(client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict):
    """Test deleting (deactivating) a VAT type."""
    # First create a non-system VAT type
    create_response = await client.post(
        "/api/v1/catalog/vat-types",
        json={
            "names": {"es": "Para Eliminar", "en": "To Delete"},
            "rate": 6.0,
        },
        headers=auth_headers,
    )
    vat_type_id = create_response.json()["data"]["id"]

    # Delete it
    response = await client.delete(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    # Verify it's inactive (not visible by default)
    list_response = await client.get(
        "/api/v1/catalog/vat-types",
        headers=auth_headers,
    )
    ids = [vt["id"] for vt in list_response.json()["data"]]
    assert vat_type_id not in ids


@pytest.mark.asyncio
async def test_cannot_delete_system_vat_type(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test that system VAT type cannot be deleted."""
    # System VAT types return 403
    vat_type_id = catalog_clinic_setup["vat_exempt_id"]
    response = await client.delete(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        headers=auth_headers,
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_cannot_delete_default_vat_type(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test that default VAT type cannot be deleted (even non-system ones)."""
    # Create a non-system VAT type and make it default
    create_response = await client.post(
        "/api/v1/catalog/vat-types",
        json={
            "names": {"es": "Nuevo Por Defecto", "en": "New Default"},
            "rate": 8.0,
            "is_default": True,  # This will make it the new default
        },
        headers=auth_headers,
    )
    vat_type_id = create_response.json()["data"]["id"]
    assert create_response.json()["data"]["is_default"] is True

    # Try to delete the default (non-system) VAT type
    response = await client.delete(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_setting_new_default_unsets_old(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Test that setting a new default VAT type unsets the old one."""
    # Set reduced as default
    vat_type_id = catalog_clinic_setup["vat_reduced_id"]
    response = await client.put(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        json={"is_default": True},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["is_default"] is True

    # Check that exempt is no longer default
    exempt_response = await client.get(
        f"/api/v1/catalog/vat-types/{catalog_clinic_setup['vat_exempt_id']}",
        headers=auth_headers,
    )
    assert exempt_response.json()["data"]["is_default"] is False


@pytest.mark.asyncio
async def test_put_keeps_default_vat_type_active(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """PUT follows the DELETE rule: the default stays active and default (#1527)."""
    created = await client.post(
        "/api/v1/catalog/vat-types",
        json={"names": {"es": "IVA 21", "en": "VAT 21"}, "rate": 21.0, "is_default": True},
        headers=auth_headers,
    )
    vat_type_id = created.json()["data"]["id"]

    for body in (
        {"is_active": False},
        {"is_default": False},
        {"is_default": True, "is_active": False},
    ):
        response = await client.put(
            f"/api/v1/catalog/vat-types/{vat_type_id}", json=body, headers=auth_headers
        )
        assert response.status_code == 400, body

    default = await client.get("/api/v1/catalog/vat-types/default", headers=auth_headers)
    assert default.json()["data"]["id"] == vat_type_id

    # Editing other fields with the flags sent back as they are still works.
    response = await client.put(
        f"/api/v1/catalog/vat-types/{vat_type_id}",
        json={"rate": 21.0, "is_default": True, "is_active": True},
        headers=auth_headers,
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_put_cannot_make_inactive_vat_type_default(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """An inactive VAT type cannot become the default; activating it at once can (#1527)."""
    created = await client.post(
        "/api/v1/catalog/vat-types",
        json={"names": {"es": "IVA 10", "en": "VAT 10"}, "rate": 10.0},
        headers=auth_headers,
    )
    vat_type_id = created.json()["data"]["id"]
    url = f"/api/v1/catalog/vat-types/{vat_type_id}"
    assert (
        await client.put(url, json={"is_active": False}, headers=auth_headers)
    ).status_code == 200

    for body in ({"is_default": True}, {"is_default": True, "is_active": False}):
        response = await client.put(url, json=body, headers=auth_headers)
        assert response.status_code == 400, body

    default = await client.get("/api/v1/catalog/vat-types/default", headers=auth_headers)
    assert default.json()["data"]["id"] == catalog_clinic_setup["vat_exempt_id"]

    response = await client.put(
        url, json={"is_default": True, "is_active": True}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["data"]["is_default"] is True
    assert response.json()["data"]["is_active"] is True


@pytest.mark.asyncio
async def test_put_repairs_inactive_default_vat_type(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict, db_session: AsyncSession
):
    """A row left default+inactive before #1527 can be reactivated or un-defaulted."""
    vat_type = VatType(
        id=uuid4(),
        clinic_id=UUID(catalog_clinic_setup["clinic_id"]),
        names={"es": "Legacy"},
        rate=5.0,
        is_default=False,
        is_active=False,
    )
    db_session.add(vat_type)
    await db_session.flush()
    await db_session.execute(
        update(VatType)
        .where(VatType.clinic_id == vat_type.clinic_id)
        .values(is_default=VatType.id == vat_type.id)
    )
    await db_session.flush()
    url = f"/api/v1/catalog/vat-types/{vat_type.id}"

    response = await client.put(url, json={"rate": 6.0}, headers=auth_headers)
    assert response.status_code == 400

    response = await client.put(url, json={"is_active": True}, headers=auth_headers)
    assert response.status_code == 200
    default = await client.get("/api/v1/catalog/vat-types/default", headers=auth_headers)
    assert default.json()["data"]["id"] == str(vat_type.id)


# ============================================================================
# Session template (multi-session billing)
# ============================================================================


async def _create_catalog_category(client: AsyncClient, auth_headers: dict, key: str) -> str:
    response = await client.post(
        "/api/v1/catalog/categories",
        json={"key": key, "names": {"es": key, "en": key}},
        headers=auth_headers,
    )
    return response.json()["data"]["id"]


@pytest.mark.asyncio
async def test_create_item_with_session_template(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Sessions whose prices sum to default_price are accepted."""
    category_id = await _create_catalog_category(client, auth_headers, "sessions_ok")

    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "CROWN-SESS",
            "names": {"es": "Corona", "en": "Crown"},
            "default_price": 800.00,
            "sessions": [
                {"labels": {"es": "Toma de medidas"}, "default_price": 200.00},
                {"labels": {"es": "Colocación"}, "default_price": 600.00},
            ],
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    data = response.json()["data"]
    assert len(data["sessions"]) == 2
    assert data["sessions"][0]["sequence"] == 1
    assert float(data["sessions"][0]["default_price"]) == 200.00
    assert data["sessions"][1]["labels"]["es"] == "Colocación"


@pytest.mark.asyncio
async def test_create_item_session_sum_mismatch_rejected(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Sessions whose prices don't sum to default_price get 422."""
    category_id = await _create_catalog_category(client, auth_headers, "sessions_mismatch")

    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "CROWN-BAD",
            "names": {"es": "Corona", "en": "Crown"},
            "default_price": 800.00,
            "sessions": [
                {"labels": {"es": "Sesión 1"}, "default_price": 100.00},
                {"labels": {"es": "Sesión 2"}, "default_price": 600.00},
            ],
        },
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_update_item_replaces_session_template(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """PUT /items with sessions replaces the stored template atomically."""
    category_id = await _create_catalog_category(client, auth_headers, "sessions_replace")
    create = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "ENDO-SESS",
            "names": {"es": "Endodoncia"},
            "default_price": 300.00,
            "sessions": [
                {"labels": {"es": "Sesión 1"}, "default_price": 150.00},
                {"labels": {"es": "Sesión 2"}, "default_price": 150.00},
            ],
        },
        headers=auth_headers,
    )
    assert create.status_code == 201
    item_id = create.json()["data"]["id"]

    # Replace template with 3 sessions
    update = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={
            "sessions": [
                {"labels": {"es": "S1"}, "default_price": 100.00},
                {"labels": {"es": "S2"}, "default_price": 100.00},
                {"labels": {"es": "S3"}, "default_price": 100.00},
            ],
        },
        headers=auth_headers,
    )
    assert update.status_code == 200
    sessions = update.json()["data"]["sessions"]
    assert len(sessions) == 3
    assert [s["sequence"] for s in sessions] == [1, 2, 3]

    # Empty list clears the template
    clear = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={"sessions": []},
        headers=auth_headers,
    )
    assert clear.status_code == 200
    assert clear.json()["data"]["sessions"] == []


@pytest.mark.asyncio
async def test_update_item_sessions_omitted_preserves_template(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """Omitting `sessions` in PUT leaves the existing template untouched."""
    category_id = await _create_catalog_category(client, auth_headers, "sessions_preserve")
    create = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "BRIDGE-SESS",
            "names": {"es": "Puente"},
            "default_price": 500.00,
            "sessions": [
                {"labels": {"es": "A"}, "default_price": 250.00},
                {"labels": {"es": "B"}, "default_price": 250.00},
            ],
        },
        headers=auth_headers,
    )
    item_id = create.json()["data"]["id"]

    # Update only the cost_price; sessions key absent
    update = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={"cost_price": 100.00},
        headers=auth_headers,
    )
    assert update.status_code == 200
    assert len(update.json()["data"]["sessions"]) == 2


@pytest.mark.asyncio
async def test_update_system_item_allows_price_but_locks_structure(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    catalog_clinic_setup: dict,
):
    """#237: system items accept commercial edits; structural fields stay locked."""
    from app.modules.catalog.models import TreatmentCatalogItem

    category_id = await _create_catalog_category(client, auth_headers, "system_lock")
    item = TreatmentCatalogItem(
        clinic_id=catalog_clinic_setup["clinic_id"],
        category_id=category_id,
        internal_code="SYS-001",
        names={"es": "Limpieza"},
        default_price=0,
        is_system=True,
    )
    db_session.add(item)
    await db_session.flush()
    url = f"/api/v1/catalog/items/{item.id}"

    # Modal-style payload: locked fields resent with their current value
    ok = await client.put(
        url,
        json={
            "internal_code": "SYS-001",
            "default_price": 123.45,
            "cost_price": 40,
            "is_active": False,
        },
        headers=auth_headers,
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["default_price"] == "123.45"
    assert data["is_active"] is False
    assert data["is_system"] is True

    locked = await client.put(url, json={"internal_code": "SYS-002"}, headers=auth_headers)
    assert locked.status_code == 403
    assert "internal_code" in locked.json()["message"]

    still_locked = await client.delete(url, headers=auth_headers)
    assert still_locked.status_code == 403


@pytest.mark.asyncio
async def test_update_system_item_preserves_seeded_odontogram_mapping(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    catalog_clinic_setup: dict,
):
    """The modal resends odontogram_mapping without rules; seeded rules survive."""
    from app.modules.catalog.models import TreatmentCatalogItem, TreatmentOdontogramMapping

    clinic_id = catalog_clinic_setup["clinic_id"]
    category_id = await _create_catalog_category(client, auth_headers, "system_map")
    item = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=category_id,
        internal_code="SYS-MAP",
        names={"es": "Corona"},
        default_price=100,
        is_system=True,
    )
    db_session.add(item)
    await db_session.flush()
    rules = [{"layer": "cenital_pattern", "pattern": "diagonal_stripes", "color": "#000"}]
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic_id,
            catalog_item_id=item.id,
            odontogram_treatment_type="crown",
            visualization_rules=rules,
            clinical_category="restauradora",
        )
    )
    await db_session.flush()

    resp = await client.put(
        f"/api/v1/catalog/items/{item.id}",
        json={
            "default_price": 150,
            "odontogram_mapping": {
                "odontogram_treatment_type": "crown",
                "clinical_category": "restauradora",
            },
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["odontogram_mapping"]["visualization_rules"] == rules


@pytest.mark.asyncio
async def test_update_item_explicit_null_removes_odontogram_mapping(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """#1463: "No odontogram mapping" sends null, which removes the mapping;
    an omitted key still leaves it alone."""
    category_id = await _create_catalog_category(client, auth_headers, "clear_map")
    created = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "CLEAR-MAP",
            "names": {"es": "Endodoncia"},
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "odontogram_mapping": {
                "odontogram_treatment_type": "endodontic",
                "clinical_category": "endodoncia",
            },
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["data"]["id"]

    kept = await client.put(
        f"/api/v1/catalog/items/{item_id}", json={"default_price": 90}, headers=auth_headers
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["data"]["odontogram_mapping"]["odontogram_treatment_type"] == "endodontic"

    cleared = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={"default_price": 90, "odontogram_mapping": None},
        headers=auth_headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["odontogram_mapping"] is None

    fetched = await client.get(f"/api/v1/catalog/items/{item_id}", headers=auth_headers)
    assert fetched.json()["data"]["odontogram_mapping"] is None


@pytest.mark.asyncio
async def test_price_past_the_column_answers_422(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    cat = await client.post(
        "/api/v1/catalog/categories",
        json={"key": "overflow", "names": {"es": "Desbordamiento"}},
        headers=auth_headers,
    )
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": cat.json()["data"]["id"],
            "internal_code": "OVF-1",
            "names": {"es": "Corona"},
            "default_price": 1_000_000_000,  # NUMERIC(10,2) tops out below 10^8
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "treatment_scope": "tooth",
        },
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text
    assert response.json()["message"] == "A numeric value is out of range"


# ============================================================================
# Per-surface tier prices (surface_prices JSONB)
# ============================================================================


@pytest.mark.asyncio
async def test_per_surface_item_saves_and_prices_by_tier(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    catalog_clinic_setup: dict,
):
    """#1240: a per-surface item is created and edited, not a 500.

    ``surface_prices`` lives in a plain JSONB column, so the Decimal tier
    prices are stored as strings (the seeder's format) and the tier pricing
    still resolves from the stored row.
    """
    from app.modules.catalog.models import TreatmentCatalogItem
    from app.modules.catalog.pricing import PricingTooth, compute_price_snapshot

    category_id = await _create_catalog_category(client, auth_headers, "per_surface")
    created = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "OBT-1",
            "names": {"es": "Obturación", "en": "Filling"},
            "default_price": 60,
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "pricing_strategy": "per_surface",
            "surface_prices": {"1": 50, "2": 70.5},
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    item = created.json()["data"]
    assert item["surface_prices"] == {"1": "50", "2": "70.5"}

    # The modal resubmits the whole form as GET returned it, tier map included.
    payload = {
        k: item[k]
        for k in (
            "category_id",
            "internal_code",
            "names",
            "pricing_strategy",
            "surface_prices",
            "treatment_scope",
            "requires_surfaces",
            "is_diagnostic",
        )
    }
    payload["default_price"] = "65.00"
    payload["surface_prices"] = {**item["surface_prices"], "3": 95}
    updated = await client.put(
        f"/api/v1/catalog/items/{item['id']}", json=payload, headers=auth_headers
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["surface_prices"] == {"1": "50", "2": "70.5", "3": "95"}

    row = await db_session.get(TreatmentCatalogItem, item["id"])
    await db_session.refresh(row)
    assert row.surface_prices == {"1": "50", "2": "70.5", "3": "95"}
    two = [PricingTooth(surfaces=["O", "M"])]
    assert compute_price_snapshot(row, two) == Decimal("70.5")
    four = [PricingTooth(surfaces=["O", "M", "D", "V"])]
    assert compute_price_snapshot(row, four) == Decimal("95")


@pytest.mark.asyncio
async def test_leaving_per_surface_clears_the_tier_map(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    catalog_clinic_setup: dict,
):
    """#1505: picking another strategy in the modal sends ``surface_prices:
    null``; the PUT clears the tiers, so the odontogram stops showing
    "Price by surface". An omitted key still leaves them alone."""
    from app.modules.catalog.models import TreatmentCatalogItem

    category_id = await _create_catalog_category(client, auth_headers, "per_surface_off")
    created = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "OBT-OFF",
            "names": {"es": "Obturación", "en": "Filling"},
            "default_price": 60,
            "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
            "pricing_strategy": "per_surface",
            "surface_prices": {"1": 50, "2": 70, "3": 90},
            "odontogram_mapping": {
                "odontogram_treatment_type": "filling_composite",
                "clinical_category": "restauradora",
            },
        },
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    item_id = created.json()["data"]["id"]

    kept = await client.put(
        f"/api/v1/catalog/items/{item_id}", json={"default_price": 65}, headers=auth_headers
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["data"]["surface_prices"] == {"1": "50", "2": "70", "3": "90"}

    switched = await client.put(
        f"/api/v1/catalog/items/{item_id}",
        json={"pricing_strategy": "flat", "surface_prices": None, "pricing_config": None},
        headers=auth_headers,
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["data"]["pricing_strategy"] == "flat"
    assert switched.json()["data"]["surface_prices"] is None

    row = await db_session.get(TreatmentCatalogItem, item_id)
    await db_session.refresh(row)
    assert row.surface_prices is None

    odo = await client.get("/api/v1/catalog/odontogram-treatments", headers=auth_headers)
    entry = next(t for t in odo.json()["data"] if t["id"] == item_id)
    assert entry["surface_prices"] is None


@pytest.mark.asyncio
async def test_odontogram_treatments_hide_tiers_of_a_non_per_surface_item(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    catalog_clinic_setup: dict,
):
    """#1505: a row switched away from per_surface before the fix still holds
    its tiers; the odontogram list only advertises them for per_surface."""
    from app.modules.catalog.models import TreatmentCatalogItem

    category_id = await _create_catalog_category(client, auth_headers, "per_surface_old")
    ids = {}
    for code, strategy in (("OBT-OLD", "flat"), ("OBT-LIVE", "per_surface")):
        created = await client.post(
            "/api/v1/catalog/items",
            json={
                "category_id": category_id,
                "internal_code": code,
                "names": {"es": "Obturación"},
                "default_price": 60,
                "vat_type_id": catalog_clinic_setup["vat_exempt_id"],
                "pricing_strategy": "per_surface",
                "surface_prices": {"1": 50, "2": 70},
                "odontogram_mapping": {
                    "odontogram_treatment_type": "filling_composite",
                    "clinical_category": "restauradora",
                },
            },
            headers=auth_headers,
        )
        assert created.status_code == 201, created.text
        ids[code] = created.json()["data"]["id"]
        row = await db_session.get(TreatmentCatalogItem, ids[code])
        row.pricing_strategy = strategy
    await db_session.commit()

    odo = await client.get("/api/v1/catalog/odontogram-treatments", headers=auth_headers)
    by_id = {t["id"]: t for t in odo.json()["data"]}
    assert by_id[ids["OBT-OLD"]]["surface_prices"] is None
    assert by_id[ids["OBT-LIVE"]]["surface_prices"] == {"1": "50", "2": "70"}


@pytest.mark.asyncio
async def test_negative_surface_price_answers_422(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """A tier price obeys the same ``ge=0`` as ``default_price`` (#1240)."""
    category_id = await _create_catalog_category(client, auth_headers, "per_surface_neg")
    response = await client.post(
        "/api/v1/catalog/items",
        json={
            "category_id": category_id,
            "internal_code": "OBT-NEG",
            "names": {"es": "Obturación"},
            "default_price": 60,
            "pricing_strategy": "per_surface",
            "surface_prices": {"1": 50, "2": -1},
        },
        headers=auth_headers,
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "surface_prices",
    [
        {"1": 50, "02": 70},  # non-canonical key: pricing looked up "2" -> KeyError
        {"1": 50, "6": 70},  # out of the 1..5 range
        {"0": 50},
        {"one": 50},  # not a number
        {"1": 50, "01": 55},  # tier 1 again under another spelling
        {"1": "50.001"},  # finer than the NUMERIC(10,2) price columns
        {"1": 100_000_000},  # past NUMERIC(10,2)
    ],
)
@pytest.mark.asyncio
async def test_invalid_surface_prices_answer_422(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict, surface_prices: dict
):
    """Tier keys are canonical "1".."5" and prices fit NUMERIC(10,2) (#1240)."""
    category_id = await _create_catalog_category(client, auth_headers, "per_surface_bad")
    base = {
        "category_id": category_id,
        "names": {"es": "Obturación"},
        "default_price": 60,
        "pricing_strategy": "per_surface",
    }
    created = await client.post(
        "/api/v1/catalog/items",
        json={**base, "internal_code": "OBT-BAD", "surface_prices": surface_prices},
        headers=auth_headers,
    )
    assert created.status_code == 422, created.text

    ok = await client.post(
        "/api/v1/catalog/items",
        json={**base, "internal_code": "OBT-OK", "surface_prices": {"1": 50}},
        headers=auth_headers,
    )
    assert ok.status_code == 201, ok.text
    updated = await client.put(
        f"/api/v1/catalog/items/{ok.json()['data']['id']}",
        json={"surface_prices": surface_prices},
        headers=auth_headers,
    )
    assert updated.status_code == 422, updated.text


@pytest.mark.asyncio
async def test_list_items_returns_up_to_the_page_size_the_router_allows(
    client: AsyncClient, auth_headers: dict, catalog_clinic_setup: dict
):
    """#1371: the settings catalog page and sistema_ts ask for page_size=500.

    The router accepts 500 but the service clamped to 100, so a catalog with
    more than 100 items lost the rest while the response still said 500.
    """
    cat_response = await client.post(
        "/api/v1/catalog/categories",
        json={"key": "big_category", "names": {"es": "Grande", "en": "Big"}},
        headers=auth_headers,
    )
    category_id = cat_response.json()["data"]["id"]

    count = 130
    for i in range(count):
        response = await client.post(
            "/api/v1/catalog/items",
            json={
                "category_id": category_id,
                "internal_code": f"BIG-{i:03d}",
                "names": {"es": f"Item {i}", "en": f"Item {i}"},
                "vat_type": "exempt",
                "vat_rate": 0,
                "treatment_scope": "tooth",
            },
            headers=auth_headers,
        )
        assert response.status_code == 201, response.text

    response = await client.get(
        f"/api/v1/catalog/items?page=1&page_size=500&category_id={category_id}",
        headers=auth_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == count
    assert data["page_size"] == 500
    codes = [item["internal_code"] for item in data["data"]]
    assert len(codes) == count
    assert codes[-1] == f"BIG-{count - 1:03d}"

    # Past the router's limit is still a 422, not a silent clamp.
    response = await client.get(
        "/api/v1/catalog/items?page_size=501",
        headers=auth_headers,
    )
    assert response.status_code == 422
