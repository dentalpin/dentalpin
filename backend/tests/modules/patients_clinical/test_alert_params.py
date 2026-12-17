"""Patient alerts carry their type and raw values (#1676).

`title` is a hardcoded Spanish label, so the UI builds the label from
`type` + `params` in the user's language. Without `params` it can only
print the Spanish title.
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_alerts_return_label_params(client: AsyncClient, auth_headers: dict, test_patient):
    base = f"/api/v1/patients_clinical/patients/{test_patient.id}"
    saved = await client.put(
        f"{base}/medical-history",
        json={
            "allergies": [
                {"name": "Penicillin", "severity": "critical", "reaction": "Anaphylaxis"}
            ],
            "systemic_diseases": [{"name": "Diabetes", "is_critical": True}],
            "is_pregnant": True,
            "pregnancy_week": 12,
            "is_lactating": True,
            "is_on_anticoagulants": True,
            "anticoagulant_medication": "Warfarin",
            "inr_value": 2.5,
            "adverse_reactions_to_anesthesia": True,
        },
        headers=auth_headers,
    )
    assert saved.status_code == 200, saved.text

    response = await client.get(f"{base}/alerts", headers=auth_headers)
    assert response.status_code == 200
    alerts = {a["type"]: a for a in response.json()["data"]["alerts"]}

    assert {t: a.get("params") for t, a in alerts.items()} == {
        "allergy": {"name": "Penicillin"},
        "pregnancy": {"week": 12},
        "lactating": {},
        "anticoagulant": {"medication": "Warfarin", "inr": 2.5},
        "anesthesia_reaction": {},
        "systemic_disease": {"name": "Diabetes"},
    }
    # The Spanish title stays for API clients that print it.
    assert alerts["allergy"]["title"] == "Alergia: Penicillin"
    assert alerts["anticoagulant"]["details"] == "INR: 2.5"
