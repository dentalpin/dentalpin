"""#1768: the copilot's list_due_recalls can page past its 50-row cap.

The tool answered ``total`` but always read page 1, so in a month with
more recalls than ``limit`` the rest were unreachable.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents.guardrails import reset_counters
from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic
from app.modules.patients.service import PatientService
from app.modules.recalls.service import RecallService
from tests.test_module_tools import _ctx


@pytest.fixture(autouse=True)
def _fresh_counters():
    reset_counters()
    yield
    reset_counters()


@pytest.mark.asyncio
async def test_list_due_recalls_pages_through_a_month(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    ids = set()
    for i in range(12):
        patient = await PatientService.create_patient(
            db_session, test_clinic.id, {"first_name": f"Pac{i:02d}", "last_name": "Recall"}
        )
        recall, _ = await RecallService.create(
            db_session,
            test_clinic.id,
            {"patient_id": patient.id, "reason": "hygiene", "due_month": date(2032, 7, 1)},
            None,
        )
        ids.add(str(recall.id))
    ctx = await _ctx(db_session, test_clinic.id, ["recalls.read"])

    pages = []
    for page in (1, 2, 3):
        res = await tool_registry.call(
            ctx, "recalls.list_due_recalls", {"month": "2032-07-01", "limit": 5, "page": page}
        )
        assert res.ok, res.error
        assert res.data["total"] == 12
        pages.append(res.data)

    seen = [str(r["id"]) for p in pages for r in p["recalls"]]
    assert set(seen) == ids
    assert len(seen) == 12
    assert [p["page"] for p in pages] == [1, 2, 3]
    assert [p["has_more"] for p in pages] == [True, True, False]
