"""#1780: a save from an outdated page must not archive what others added."""

import pytest
from httpx import AsyncClient

ALLERGY = {"name": "Penicillin", "severity": "critical"}


@pytest.mark.asyncio
async def test_outdated_save_is_refused(client: AsyncClient, auth_headers: dict, test_patient):
    base = f"/api/v1/patients_clinical/patients/{test_patient.id}"
    url = f"{base}/medical-history"

    async def load() -> dict:
        return (await client.get(url, headers=auth_headers)).json()["data"]

    async def save(body: dict) -> int:
        return (await client.put(url, json=body, headers=auth_headers)).status_code

    first = await load()
    assert (await load())["version"] == first["version"]

    # Someone else adds an allergy through the per-row endpoint.
    added = await client.post(f"{base}/allergies", json=ALLERGY, headers=auth_headers)
    assert added.status_code == 201
    assert await save({"version": first["version"], "is_smoker": True}) == 409
    current = await load()
    assert [a["name"] for a in current["allergies"]] == ["Penicillin"]
    assert current["is_smoker"] is False

    # From the current copy it works, and that copy is then outdated.
    body = {"version": current["version"], "is_smoker": True, "allergies": [ALLERGY]}
    assert await save(body) == 200
    assert await save(body) == 409

    # Removing a row or changing the context also counts as a change.
    version = (await load())["version"]
    await client.put(f"{base}/medical-context", json={"bruxism": True}, headers=auth_headers)
    assert await save({"version": version}) == 409
    current = await load()
    row = current["allergies"][0]["id"]
    assert (await client.delete(f"{base}/allergies/{row}", headers=auth_headers)).status_code == 204
    assert await save({"version": current["version"]}) == 409

    # Clients that send no version keep working.
    assert await save({}) == 200
