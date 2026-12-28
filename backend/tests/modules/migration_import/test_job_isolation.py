"""Sequential DPMF imports in a single worker must not share mapper state (#1785)."""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic
from app.modules.budget.models import Budget
from app.modules.migration_import.models import ImportWarning
from app.modules.odontogram.models import Treatment
from app.modules.payments.models import Payment, Refund
from tests.modules.migration_import.test_payment_refund_order import _build_dpmf
from tests.modules.migration_import.test_pending_item_sessions import _run, _set_raw

pytestmark = pytest.mark.asyncio


async def test_each_import_matches_refunds_from_its_own_file(db_session, test_clinic, tmp_path):
    # Neither file has a related_payment_uuid. Matching requires the client/amount index.
    for i, amount in enumerate(("100.00", "25.00")):
        patient, client = str(uuid4()), str(uuid4())
        path = tmp_path / f"payments-{i}.dpm"
        common = {"client_uuid": client, "payment_kind": 1}
        _build_dpmf(
            path,
            {
                "patient": [(patient, f"p{i}", {"given_name": "Ana", "family_name": "Lopez"})],
                "patient_client_link": [
                    (str(uuid4()), f"l{i}", {"patient_uuid": patient, "client_uuid": client})
                ],
                "payment": [
                    (
                        str(uuid4()),
                        f"pay{i}",
                        {**common, "amount": amount, "paid_on": "2024-03-01"},
                    ),
                    (
                        str(uuid4()),
                        f"ref{i}",
                        {**common, "amount": f"-{amount}", "paid_on": "2024-03-05"},
                    ),
                ],
            },
        )
        await _run(db_session, test_clinic.id, path)
        refunds = await db_session.scalars(
            select(Refund.amount)
            .join(Payment, Payment.id == Refund.payment_id)
            .where(Payment.clinic_id == test_clinic.id, Payment.amount == Decimal(amount))
        )
        assert refunds.all() == [Decimal(amount)]


async def test_each_import_drops_its_own_planned_twin(db_session, test_clinic, tmp_path):
    for i in range(2):
        patient, planned, performed = str(uuid4()), str(uuid4()), str(uuid4())
        path = tmp_path / f"treatments-{i}.dpm"
        common = {
            "patient_uuid": patient,
            "budget_line_uuid": str(uuid4()),
            "teeth": [16],
            "start_date": date.today().isoformat(),
            "notes": f"crown-{i}",
        }
        _build_dpmf(
            path,
            {
                "patient": [(patient, f"p{i}", {"given_name": "Ana", "family_name": "Lopez"})],
                "applied_treatment": [
                    (planned, f"plan{i}", {**common, "status_code": 3}),
                    (performed, f"done{i}", {**common, "status_code": 5}),
                ],
            },
        )
        for row in (planned, performed):
            _set_raw(path, "applied_treatment", row, {"IdTipoOdg": 26})
        await _run(db_session, test_clinic.id, path)
        treatments = await db_session.scalars(
            select(Treatment.id).where(Treatment.notes == common["notes"])
        )
        assert len(treatments.all()) == 1
        assert await db_session.scalar(
            select(ImportWarning.id).where(
                ImportWarning.code == "applied_treatment.shadow_planned",
                ImportWarning.source_id == f"plan{i}",
            )
        )


async def test_budget_sequence_restarts_for_another_clinic(db_session, test_clinic, tmp_path):
    other = Clinic(id=uuid4(), name="Second clinic", tax_id="B87654321", address={}, settings={})
    db_session.add(other)
    await db_session.flush()
    for clinic, expected in [(test_clinic, "PRES-2024-0042"), (other, "PRES-2024-0001")]:
        patient = str(uuid4())
        path = tmp_path / f"{clinic.id}.dpm"
        quote = {"patient_uuid": patient, "quote_date": "2024-06-01"}
        if clinic is test_clinic:
            quote["number"] = "42"
        _build_dpmf(
            path,
            {
                "patient": [(patient, "p", {"given_name": "Ana", "family_name": "Lopez"})],
                "budget": [(str(uuid4()), "b", quote)],
            },
        )
        await _run(db_session, clinic.id, path)
        numbers = await db_session.scalars(
            select(Budget.budget_number).where(Budget.clinic_id == clinic.id)
        )
        assert numbers.all() == [expected]
