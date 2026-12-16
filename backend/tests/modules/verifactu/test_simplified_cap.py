"""The 400 EUR simplified-invoice cap applies whether or not Verifactu is on (#1627).

The limit is a Spanish invoicing rule (RD 1619/2012, art. 4), so an installed
but disabled or unconfigured module must not relax it. Drafts store no billing
data: the route copies it from the patient before asking the hook.
"""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.hooks import BillingHookRegistry
from app.modules.billing.models import Invoice
from app.modules.patients.models import Patient
from app.modules.verifactu.hook import VerifactuHook
from app.modules.verifactu.models import VerifactuSettings
from tests.modules.billing.test_payment_bridge import _draft_invoice


async def _settings(db: AsyncSession, clinic: Clinic, enabled: bool) -> None:
    db.add(
        VerifactuSettings(
            id=uuid4(),
            clinic_id=clinic.id,
            enabled=enabled,
            environment="test",
            numero_instalacion=str(uuid4()),
            producer_nif="B98765431",
            producer_name="Producer",
            producer_id_sistema="DP",
            producer_version="0.1.0",
            declaracion_responsable_signed_at=datetime.now(UTC),
        )
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["unconfigured", "disabled", "enabled"])
@pytest.mark.parametrize(
    "total, tax_id, ok",
    [("400.00", None, True), ("400.01", None, False), ("400.01", "12345678Z", True)],
)
async def test_cap_on_issue(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    total: str,
    tax_id: str | None,
    ok: bool,
) -> None:
    monkeypatch.setattr(BillingHookRegistry, "_hooks", {"ES": VerifactuHook()})
    test_clinic.settings = {**(test_clinic.settings or {}), "country": "ES"}
    test_patient.billing_tax_id = tax_id
    test_patient.national_id = None
    if state != "unconfigured":
        await _settings(db_session, test_clinic, enabled=state == "enabled")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, total, budget=None)
    invoice.billing_name = invoice.billing_tax_id = None  # as real drafts
    await db_session.commit()

    r = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/issue", json={}, headers=auth_headers
    )
    assert r.status_code == (200 if ok else 400), r.text
    if not ok:
        assert "400" in r.json()["message" if "message" in r.json() else "detail"]


@pytest.mark.asyncio
async def test_credit_notes_are_exempt(db_session: AsyncSession, test_clinic: Clinic) -> None:
    note = Invoice(clinic_id=test_clinic.id, credit_note_for_id=uuid4(), total=Decimal("-900"))
    assert await VerifactuHook().validate_before_issue(note, db_session) == (True, None)
