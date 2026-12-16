"""Invoice pages share the issuing workflow's clinic-specific tax ID rule (#1627)."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.hooks import BillingHookRegistry

from .test_issue_billing_snapshot import _draft, _patient


@pytest.mark.asyncio
@pytest.mark.parametrize("country, required", [("ES", False), ("XX", True)])
async def test_recipient_tax_id_requirement(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    country: str,
    required: bool,
) -> None:
    monkeypatch.setattr(BillingHookRegistry, "_hooks", {"ES": object()})
    test_clinic.settings = {**(test_clinic.settings or {}), "country": country}
    patient = await _patient(db_session, test_clinic)
    draft = await _draft(db_session, test_clinic, patient)

    for path in ("issue-requirements", f"invoices/{draft.id}"):
        response = await client.get(f"/api/v1/billing/{path}", headers=auth_headers)
        assert response.status_code == 200, response.text
        assert response.json()["data"]["recipient_tax_id_required"] is required
