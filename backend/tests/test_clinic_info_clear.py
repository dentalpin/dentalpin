"""PUT /auth/clinics: an emptied contact field clears it (#1342).

The Settings → Clinic info form sends ``null`` for an emptied phone, e-mail
or address line. ``null`` clears those (nullable) fields; an absent key
leaves them alone; required fields (name, tax ID) ignore ``null``.
"""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic

URL = "/api/v1/auth/clinics"


async def _seed(client: AsyncClient, headers: dict[str, str]) -> None:
    r = await client.put(
        URL,
        json={
            "phone": "+34911111111",
            "email": "old@clinic.es",
            "address": {
                "street": "Calle Vieja 1",
                "city": "Madrid",
                "postal_code": "28001",
                "country": "ES",
            },
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text


async def test_explicit_null_clears_phone_email_and_address_lines(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    db_session: AsyncSession,
) -> None:
    await _seed(client, auth_headers)
    test_clinic.address = {**(test_clinic.address or {}), "sdi_code": "ABC1234"}
    await db_session.commit()

    r = await client.put(
        URL,
        json={
            "name": None,
            "tax_id": None,
            "phone": None,
            "email": None,
            "address": {"street": None, "city": None, "postal_code": None, "country": "ES"},
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["phone"] is None
    assert d["email"] is None
    # Cleared lines are gone; the country and keys the form doesn't edit stay.
    assert d["address"] == {"country": "ES", "sdi_code": "ABC1234"}
    # Required fields ignore null.
    assert d["name"] == test_clinic.name
    assert d["tax_id"] == test_clinic.tax_id

    db_session.expire_all()
    await db_session.refresh(test_clinic)
    assert test_clinic.phone is None
    assert test_clinic.email is None


async def test_absent_keys_keep_contact_fields(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    await _seed(client, auth_headers)

    r = await client.put(URL, json={"legal_name": "", "address": {}}, headers=auth_headers)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["phone"] == "+34911111111"
    assert d["email"] == "old@clinic.es"
    assert d["address"]["street"] == "Calle Vieja 1"


async def test_empty_strings_clear_instead_of_422(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    await _seed(client, auth_headers)

    r = await client.put(
        URL,
        json={"phone": "", "email": "", "address": {"street": ""}},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["phone"] is None
    assert d["email"] is None
    assert "street" not in d["address"]
    assert d["address"]["city"] == "Madrid"
