"""patients list: a phone-shaped search matches on digits (#1373).

The search used to run a substring ILIKE of each whitespace-split term
against the stored ``phone``, so "612 34 56 78" was not found by
"612345678" or "+34612345678". The new-patient form and the lead convert
drawer both look for duplicates through this search, so the duplicate
warnings stayed silent.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from httpx import AsyncClient

from app.core.auth.models import Clinic


@pytest.fixture
def headers(auth_headers: dict, test_clinic: Clinic) -> dict:
    return {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}


async def _create(client: AsyncClient, headers: dict, **fields) -> str:
    response = await client.post("/api/v1/patients", json=fields, headers=headers)
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]["id"]


async def _search(client: AsyncClient, headers: dict, text: str) -> tuple[set[str], int]:
    response = await client.get(
        f"/api/v1/patients?search={quote(text)}&page_size=5", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return {row["id"] for row in body["data"]}, body["total"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stored", "typed"),
    [
        ("612 34 56 78", "612345678"),
        ("612 34 56 78", "+34612345678"),
        ("612 34 56 78", "612 345 678"),
        ("612 34 56 78", "+34 612-34-56-78"),
        ("612 34 56 78", "612 34 56 78"),
        ("612 34 56 78", "6123456"),
        ("+1 (212) 555-0007", "2125550007"),
        ("+1 (212) 555-0007", "+12125550007"),
        ("+1 (212) 555-0007", "(212) 555.0007"),
    ],
)
async def test_phone_search_ignores_formatting(
    client: AsyncClient, headers: dict, stored: str, typed: str
) -> None:
    patient_id = await _create(
        client, headers, first_name="Telefono", last_name="Prueba", phone=stored
    )
    other_id = await _create(
        client, headers, first_name="Otro", last_name="Paciente", phone="699 00 00 00"
    )

    ids, total = await _search(client, headers, typed)

    assert patient_id in ids
    assert other_id not in ids
    assert total == len(ids) == 1


@pytest.mark.asyncio
async def test_name_search_unchanged(client: AsyncClient, headers: dict) -> None:
    juan = await _create(
        client, headers, first_name="Juan", last_name="Smith", phone="612 34 56 78"
    )
    await _create(client, headers, first_name="Ana", last_name="Lopez", phone="699 00 00 00")

    for text in ("Juan", "smith juan", "an Sm"):
        ids, total = await _search(client, headers, text)
        assert ids == {juan}, text
        assert total == 1, text


@pytest.mark.asyncio
async def test_short_number_stays_plain_search(client: AsyncClient, headers: dict) -> None:
    """A year is not a phone: "2025" must not match the digits of "620 25 11 11"."""
    await _create(client, headers, first_name="Ana", last_name="Year", phone="620 25 11 11")

    ids, total = await _search(client, headers, "2025")

    assert ids == set()
    assert total == 0


@pytest.mark.asyncio
async def test_digit_search_still_matches_national_id(client: AsyncClient, headers: dict) -> None:
    """Phone mode is added to the plain search, not swapped in for it."""
    patient_id = await _create(
        client,
        headers,
        first_name="Dni",
        last_name="Holder",
        national_id="12345678Z",
        national_id_type="dni",
    )

    ids, _ = await _search(client, headers, "12345678")

    assert patient_id in ids


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", ["915556677", "91 555 66 77", "+34 915-55-66-77", "9155566"])
async def test_phone_search_matches_secondary_phones(
    client: AsyncClient, headers: dict, typed: str
) -> None:
    """A secondary number (the importer puts landlines there) finds the patient (#1652)."""
    patient_id = await _create(
        client,
        headers,
        first_name="Ana",
        last_name="Ruiz",
        phone="+34 600 111 222",
        secondary_phones=[
            {"number": "93 000 00 00", "label": "Trabajo"},
            {"number": "91 555 66 77", "label": "Casa"},
        ],
    )
    await _create(client, headers, first_name="Otro", last_name="Paciente", phone="699 00 00 00")

    ids, total = await _search(client, headers, typed)

    assert ids == {patient_id}
    assert total == 1


@pytest.mark.asyncio
async def test_secondary_phone_digits_do_not_run_across_numbers(
    client: AsyncClient, headers: dict
) -> None:
    """Each secondary number is compared on its own: the tail of one plus
    the head of the next is not a match."""
    await _create(
        client,
        headers,
        first_name="Ana",
        last_name="Dos",
        phone="600 111 222",
        secondary_phones=[
            {"number": "911 222 333", "label": "Casa"},
            {"number": "944 555 666", "label": "Trabajo"},
        ],
    )

    ids, total = await _search(client, headers, "333944")

    assert ids == set()
    assert total == 0


@pytest.mark.asyncio
async def test_main_and_secondary_match_count_once(client: AsyncClient, headers: dict) -> None:
    """A patient matching on both phones is one row, and a null list is fine."""
    patient_id = await _create(
        client,
        headers,
        first_name="Ana",
        last_name="Mismo",
        phone="612 34 56 78",
        secondary_phones=[{"number": "+34 612345678", "label": "Otro"}],
    )
    without_id = await _create(
        client,
        headers,
        first_name="Sin",
        last_name="Secundarios",
        phone="612 34 56 79",
        secondary_phones=None,
    )

    ids, total = await _search(client, headers, "612345678")
    assert ids == {patient_id}
    assert total == 1

    ids, total = await _search(client, headers, "612345679")
    assert ids == {without_id}
    assert total == 1
