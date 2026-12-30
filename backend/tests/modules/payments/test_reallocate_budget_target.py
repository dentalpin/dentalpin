import pytest

from tests.modules.billing.test_payment_bridge import _pay


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["cancelled", "rejected", "expired"])
async def test_cannot_allocate_to_closed_budget(
    status, client, auth_headers, test_clinic, test_patient, db_session
):
    from tests.modules.billing.test_payment_bridge import _budget

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    budget.status = status
    await db_session.commit()
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "on_account", "amount": "100.00"},
        ],
    )
    response = await client.post(
        f"/api/v1/payments/{payment['id']}/reallocate",
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}
            ]
        },
        headers=auth_headers,
    )
    assert response.status_code in (400, 409, 422)


@pytest.mark.asyncio
async def test_cannot_allocate_to_another_patients_budget(
    client, auth_headers, test_clinic, test_patient, db_session
):
    from app.modules.patients.models import Patient
    from tests.modules.billing.test_payment_bridge import _budget

    other = Patient(clinic_id=test_clinic.id, first_name="Synthetic", last_name="Other")
    db_session.add(other)
    await db_session.commit()
    budget = await _budget(db_session, test_clinic, other, "100.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "on_account", "amount": "100.00"},
        ],
    )
    response = await client.post(
        f"/api/v1/payments/{payment['id']}/reallocate",
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}
            ]
        },
        headers=auth_headers,
    )
    assert response.status_code in (400, 409, 422)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["draft", "sent", "accepted", "completed"])
async def test_can_allocate_to_open_budget(
    status, client, auth_headers, test_clinic, test_patient, db_session
):
    from tests.modules.billing.test_payment_bridge import _budget

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    budget.status = status
    await db_session.commit()
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "on_account", "amount": "100.00"},
        ],
    )
    response = await client.post(
        f"/api/v1/payments/{payment['id']}/reallocate",
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}
            ]
        },
        headers=auth_headers,
    )
    assert response.status_code == 200
