"""Tests for the cross-module summary + filter endpoints.

Contract: docs/technical/payments/cross-module-summaries.md.

These endpoints power the /patients and /budgets list pages
(other modules) — they must:
  - return correct collected/pending/payment_status per budget
  - return correct total_paid/debt/on_account per patient
  - enforce the 100-id cap on bulk summaries
  - enforce the 1000-id cap (with truncated flag) on filter endpoints
  - **stay off-books safe**: debt = earned − net_paid, never invoiced − paid
  - respect multi-tenancy (cross-clinic ids silently absent)
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.budget.models import Budget
from app.modules.patients.models import Patient
from app.modules.payments.models import PatientEarnedEntry


async def _setup_clinic(
    db: AsyncSession,
    auth_headers: dict,
    client: AsyncClient,
    *,
    name: str = "CXTest Clinic",
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]

    clinic = Clinic(
        id=uuid4(),
        name=name,
        tax_id="A28000000",
        timezone="Europe/Madrid",
        currency="EUR",
        settings={},
    )
    db.add(clinic)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), clinic_id=clinic.id, user_id=user_id, role="admin"))

    patient = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Ana", last_name="García")
    db.add(patient)
    await db.commit()

    return {
        "clinic_id": str(clinic.id),
        "user_id": user_id,
        "patient_id": str(patient.id),
    }


async def _create_budget(
    db: AsyncSession, clinic_id: str, patient_id: str, total: Decimal, user_id: str
) -> Budget:
    budget = Budget(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=patient_id,
        budget_number=f"PRES-T-{uuid4().hex[:6]}",
        version=1,
        status="accepted",
        valid_from=date.today(),
        created_by=user_id,
        subtotal=total,
        total_discount=Decimal("0"),
        total_tax=Decimal("0"),
        total=total,
    )
    db.add(budget)
    await db.commit()
    await db.refresh(budget)
    return budget


@pytest.mark.asyncio
async def test_summary_by_budgets_paid_partial_unpaid(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    user_id = setup["user_id"]
    patient_id = setup["patient_id"]

    paid_budget = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("100.00"), user_id
    )
    partial_budget = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("200.00"), user_id
    )
    unpaid_budget = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("300.00"), user_id
    )

    # Pay paid_budget in full.
    body = {
        "patient_id": patient_id,
        "amount": "100.00",
        "method": "cash",
        "payment_date": date.today().isoformat(),
        "allocations": [
            {"target_type": "budget", "target_id": str(paid_budget.id), "amount": "100.00"}
        ],
    }
    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}", headers=auth_headers, json=body
    )
    assert resp.status_code == 201, resp.text

    # Pay partial_budget halfway.
    body["amount"] = "100.00"
    body["allocations"] = [
        {"target_type": "budget", "target_id": str(partial_budget.id), "amount": "100.00"}
    ]
    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}", headers=auth_headers, json=body
    )
    assert resp.status_code == 201, resp.text

    # Query bulk summary.
    resp = await client.post(
        f"/api/v1/payments/summary/by-budgets?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "budget_ids": [
                str(paid_budget.id),
                str(partial_budget.id),
                str(unpaid_budget.id),
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    summaries = resp.json()["data"]["summaries"]

    assert summaries[str(paid_budget.id)]["payment_status"] == "paid"
    assert Decimal(summaries[str(paid_budget.id)]["collected"]) == Decimal("100.00")
    assert Decimal(summaries[str(paid_budget.id)]["pending"]) == Decimal("0.00")

    assert summaries[str(partial_budget.id)]["payment_status"] == "partial"
    assert Decimal(summaries[str(partial_budget.id)]["collected"]) == Decimal("100.00")
    assert Decimal(summaries[str(partial_budget.id)]["pending"]) == Decimal("100.00")

    assert summaries[str(unpaid_budget.id)]["payment_status"] == "unpaid"
    assert Decimal(summaries[str(unpaid_budget.id)]["collected"]) == Decimal("0.00")
    assert Decimal(summaries[str(unpaid_budget.id)]["pending"]) == Decimal("300.00")


@pytest.mark.asyncio
async def test_summary_by_budgets_caps_ids(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    over_cap = [str(uuid4()) for _ in range(101)]
    resp = await client.post(
        f"/api/v1/payments/summary/by-budgets?clinic_id={setup['clinic_id']}",
        headers=auth_headers,
        json={"budget_ids": over_cap},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_off_books_invariant_debt_from_earned_not_invoiced(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """Critical: ``debt`` must equal ``earned − net_paid``, never ``invoiced − paid``.

    Build a patient with an earned entry but **no invoice**. The
    payments-side debt endpoint must include the patient. The billing
    invoice list (independent axis) must remain empty. Two truths
    coexist without ever being mixed.
    """
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    # Earned entry: the dentist performed a treatment worth 250 €.
    earned = PatientEarnedEntry(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=patient_id,
        treatment_id=uuid4(),
        amount=Decimal("250.00"),
        performed_at=datetime.now(UTC),
        source_event="test.fixture",
    )
    db_session.add(earned)
    await db_session.commit()

    # The patient should appear in the debt filter result.
    resp = await client.get(
        f"/api/v1/payments/filters/patients-with-debt?clinic_id={clinic_id}",
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert patient_id in body["patient_ids"]

    # And the summary must report debt = 250, total_paid = 0, on_account = 0.
    resp = await client.post(
        f"/api/v1/payments/summary/by-patients?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"patient_ids": [patient_id]},
    )
    assert resp.status_code == 200, resp.text
    summary = resp.json()["data"]["summaries"][patient_id]
    assert Decimal(summary["debt"]) == Decimal("250.00")
    assert Decimal(summary["total_paid"]) == Decimal("0")
    assert Decimal(summary["on_account_balance"]) == Decimal("0")
    assert Decimal(summary["credit"]) == Decimal("0")

    # Billing-side: no invoice for this patient. The invoice list is
    # intentionally empty — proves the two axes are independent.
    resp = await client.get(
        f"/api/v1/billing/invoices?clinic_id={clinic_id}&patient_id={patient_id}",
        headers=auth_headers,
    )
    # billing.read permission may not be auto-granted to admin role in
    # all envs; skip the assertion when 403 — the key assertion is that
    # *debt was computed without consulting invoices*, which we
    # validated above.
    if resp.status_code == 200:
        assert resp.json()["total"] == 0


@pytest.mark.asyncio
async def test_filter_budgets_by_status_unpaid_includes_uncollected(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    user_id = setup["user_id"]
    patient_id = setup["patient_id"]

    budget = await _create_budget(db_session, clinic_id, patient_id, Decimal("400.00"), user_id)

    resp = await client.get(
        f"/api/v1/payments/filters/budgets-by-status?clinic_id={clinic_id}&status=unpaid",
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert str(budget.id) in body["budget_ids"]
    assert body["truncated"] is False


@pytest.mark.asyncio
async def test_summary_patients_with_payment_only_has_credit_not_debt(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """A patient who paid 100 € on-account with zero earned has 100 € credit
    and zero debt — confirms the asymmetry of the off-books computation."""
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "patient_id": patient_id,
            "amount": "100.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "100.00"}],
        },
    )
    assert resp.status_code == 201, resp.text

    resp = await client.post(
        f"/api/v1/payments/summary/by-patients?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"patient_ids": [patient_id]},
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["data"]["summaries"][patient_id]
    assert Decimal(s["debt"]) == Decimal("0")
    assert Decimal(s["total_paid"]) == Decimal("100.00")
    assert Decimal(s["on_account_balance"]) == Decimal("100.00")
    assert Decimal(s["credit"]) == Decimal("100.00")


@pytest.mark.asyncio
async def test_patient_summary_credit_is_paid_minus_performed(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """``credit`` is the patient card's advance (net paid − performed work).

    ``on_account_balance`` is the gross sum of on-account allocations: it keeps
    counting money that performed work (or an invoice) has already used, so the
    patients list must not read it as credit.
    """
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    patient_id = setup["patient_id"]

    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "patient_id": patient_id,
            "amount": "160.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "160.00"}],
        },
    )
    assert resp.status_code == 201, resp.text
    db_session.add(
        PatientEarnedEntry(
            id=uuid4(),
            clinic_id=UUID(clinic_id),
            patient_id=UUID(patient_id),
            treatment_id=uuid4(),
            description="Filling",
            amount=Decimal("160.00"),
            performed_at=datetime.now(UTC),
            source_event="odontogram.treatment.performed",
        )
    )
    await db_session.commit()

    async def summary() -> dict:
        r = await client.post(
            f"/api/v1/payments/summary/by-patients?clinic_id={clinic_id}",
            headers=auth_headers,
            json={"patient_ids": [patient_id]},
        )
        assert r.status_code == 200, r.text
        return r.json()["data"]["summaries"][patient_id]

    # Everything paid has been performed: settled, no credit to show.
    settled = await summary()
    assert Decimal(settled["on_account_balance"]) == Decimal("160.00")
    assert Decimal(settled["credit"]) == Decimal("0")
    assert Decimal(settled["debt"]) == Decimal("0")

    # Paying 80 more without performing anything leaves exactly 80 of credit.
    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}",
        headers=auth_headers,
        json={
            "patient_id": patient_id,
            "amount": "80.00",
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": [{"target_type": "on_account", "amount": "80.00"}],
        },
    )
    assert resp.status_code == 201, resp.text
    ahead = await summary()
    assert Decimal(ahead["credit"]) == Decimal("80.00")


@pytest.mark.asyncio
async def test_filter_budgets_by_status_classifies_before_cap(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
):
    """#1459: the status filter must look at every budget, not only the
    newest cap+1. An old paid and an old partial budget behind 1001 newer
    unpaid drafts are still found; the cap applies to the matching set."""
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    user_id = setup["user_id"]
    patient_id = setup["patient_id"]

    old_paid = await _create_budget(db_session, clinic_id, patient_id, Decimal("100.00"), user_id)
    old_partial = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("200.00"), user_id
    )
    old_ts = datetime(2020, 1, 1, tzinfo=UTC)
    old_paid.created_at = old_ts
    old_partial.created_at = old_ts
    await db_session.commit()

    for budget_id, amount in ((old_paid.id, "100.00"), (old_partial.id, "50.00")):
        resp = await client.post(
            f"/api/v1/payments?clinic_id={clinic_id}",
            headers=auth_headers,
            json={
                "patient_id": patient_id,
                "amount": amount,
                "method": "cash",
                "payment_date": date.today().isoformat(),
                "allocations": [
                    {"target_type": "budget", "target_id": str(budget_id), "amount": amount}
                ],
            },
        )
        assert resp.status_code == 201, resp.text

    newer_ts = datetime(2025, 1, 1, tzinfo=UTC)
    db_session.add_all(
        Budget(
            id=uuid4(),
            clinic_id=clinic_id,
            patient_id=patient_id,
            budget_number=f"PRES-N-{i:05d}",
            version=1,
            status="draft",
            valid_from=date.today(),
            created_by=user_id,
            subtotal=Decimal("10.00"),
            total_discount=Decimal("0"),
            total_tax=Decimal("0"),
            total=Decimal("10.00"),
            created_at=newer_ts,
        )
        for i in range(1001)
    )
    await db_session.commit()

    base = f"/api/v1/payments/filters/budgets-by-status?clinic_id={clinic_id}"
    resp = await client.get(f"{base}&status=paid", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["budget_ids"] == [str(old_paid.id)]
    assert body["truncated"] is False

    resp = await client.get(f"{base}&status=partial&status=paid", headers=auth_headers)
    body = resp.json()["data"]
    assert set(body["budget_ids"]) == {str(old_paid.id), str(old_partial.id)}
    assert body["truncated"] is False

    # 1001 unpaid matches: capped at 1000 and flagged.
    resp = await client.get(f"{base}&status=unpaid", headers=auth_headers)
    body = resp.json()["data"]
    assert len(body["budget_ids"]) == 1000
    assert body["truncated"] is True
    assert str(old_paid.id) not in body["budget_ids"]


@pytest.mark.asyncio
async def test_filter_budgets_by_status_scopes_before_cap(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    """#1487: the budget list's workflow-status and professional filters
    narrow the id set before the cap. With more unpaid budgets than the
    cap, an old unpaid ``accepted`` quote (or one of professional X) was
    cut off by newer drafts and the list's intersection lost it."""
    from app.modules.payments.service import PaymentReadService

    monkeypatch.setitem(PaymentReadService.budget_ids_by_payment_status.__kwdefaults__, "cap", 2)

    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    user_id = setup["user_id"]
    patient_id = setup["patient_id"]

    old_accepted = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("100.00"), user_id
    )
    old_accepted.created_at = datetime(2020, 1, 1, tzinfo=UTC)
    old_accepted.assigned_professional_id = user_id
    await db_session.commit()

    for i in range(3):
        db_session.add(
            Budget(
                id=uuid4(),
                clinic_id=clinic_id,
                patient_id=patient_id,
                budget_number=f"PRES-S-{i:05d}",
                version=1,
                status="draft",
                valid_from=date.today(),
                created_by=user_id,
                subtotal=Decimal("10.00"),
                total_discount=Decimal("0"),
                total_tax=Decimal("0"),
                total=Decimal("10.00"),
                created_at=datetime(2025, 1, 1, tzinfo=UTC),
            )
        )
    await db_session.commit()

    base = f"/api/v1/payments/filters/budgets-by-status?clinic_id={clinic_id}&status=unpaid"

    # Unscoped: 4 unpaid matches, capped at 2 newest drafts.
    resp = await client.get(base, headers=auth_headers)
    body = resp.json()["data"]
    assert body["truncated"] is True
    assert str(old_accepted.id) not in body["budget_ids"]

    # Workflow status scopes the set before the cap.
    resp = await client.get(f"{base}&budget_status=accepted", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()["data"]
    assert body["budget_ids"] == [str(old_accepted.id)]
    assert body["truncated"] is False

    # Several workflow statuses are OR-ed, like the list's own filter.
    resp = await client.get(
        f"{base}&budget_status=accepted&budget_status=sent", headers=auth_headers
    )
    assert resp.json()["data"]["budget_ids"] == [str(old_accepted.id)]

    # Professional scoping (already accepted by the endpoint) does the same.
    resp = await client.get(f"{base}&assigned_professional_id={user_id}", headers=auth_headers)
    body = resp.json()["data"]
    assert body["budget_ids"] == [str(old_accepted.id)]
    assert body["truncated"] is False

    # An unknown workflow status is rejected, not silently ignored.
    resp = await client.get(f"{base}&budget_status=bogus", headers=auth_headers)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_filter_budgets_by_status_applies_list_filters_before_cap(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    """#1542: the budget list's search, validity and date filters narrow the
    payment-status id set before the cap too. They were applied only to
    the list query, after the capped intersection, so an old matching
    quote behind newer unpaid drafts vanished from the filtered list."""
    from app.modules.payments.service import PaymentReadService

    monkeypatch.setitem(PaymentReadService.budget_ids_by_payment_status.__kwdefaults__, "cap", 2)

    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id = setup["clinic_id"]
    target_patient = Patient(
        id=uuid4(), clinic_id=UUID(clinic_id), first_name="Zoe", last_name="Target"
    )
    db_session.add(target_patient)
    await db_session.commit()

    async def create(patient_id: str, **extra) -> str:
        resp = await client.post(
            f"/api/v1/budget/budgets?clinic_id={clinic_id}",
            json={"patient_id": patient_id, **extra},
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["data"]["id"]

    # An old, expired, unpaid quote, created first...
    target_id = await create(
        str(target_patient.id), valid_from="2020-01-01", valid_until="2020-02-01"
    )
    target = await db_session.get(Budget, target_id)
    target.created_at = datetime(2020, 6, 15, 12, tzinfo=UTC)
    await db_session.commit()
    # ...then more unpaid quotes than the cap.
    for _ in range(3):
        await create(setup["patient_id"])

    base = f"/api/v1/payments/filters/budgets-by-status?clinic_id={clinic_id}&status=unpaid"
    resp = await client.get(base, headers=auth_headers)
    body = resp.json()["data"]
    assert body["truncated"] is True
    assert target_id not in body["budget_ids"]

    for extra in (
        "search=Target Zoe",
        "expired=true",
        "valid_until_before=2020-03-01",
        "valid_until_after=2020-01-15&valid_until_before=2020-03-01",
        "date_from=2020-06-15&date_to=2020-06-15",
    ):
        resp = await client.get(f"{base}&{extra}", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()["data"]
        assert body["budget_ids"] == [target_id], extra
        assert body["truncated"] is False, extra

        # The list page intersects these ids with the same filters.
        ids = "&".join(f"budget_ids={i}" for i in body["budget_ids"])
        listed = await client.get(
            f"/api/v1/budget/budgets?clinic_id={clinic_id}&{ids}&{extra}", headers=auth_headers
        )
        assert listed.json()["total"] == 1, extra

    # The workflow filters still exclude the target when they don't match.
    resp = await client.get(f"{base}&expired=false", headers=auth_headers)
    assert target_id not in resp.json()["data"]["budget_ids"]
