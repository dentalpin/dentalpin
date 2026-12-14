"""The invoice billing address falls back to the patient's address (#1622).

Name, tax id and email already fall back to the patient's own data when
"billing data" is empty; the address did not, so invoices printed no
recipient address for patients who only had their personal address.
"""

from __future__ import annotations

from app.modules.billing.workflow import patient_billing_snapshot
from app.modules.patients.models import Patient

HOME = {"street": "Calle Falsa 1", "city": "Ciudad", "postal_code": "00001", "country": "ES"}
BILLING = {"street": "Avenida Empresa 9", "city": "Otra", "postal_code": "00002", "country": "ES"}


def test_empty_billing_address_uses_patient_address() -> None:
    patient = Patient(first_name="Ana", last_name="Pérez", address=HOME)
    assert patient_billing_snapshot(patient)["billing_address"] == HOME


def test_explicit_billing_address_wins() -> None:
    patient = Patient(first_name="Ana", last_name="Pérez", address=HOME, billing_address=BILLING)
    assert patient_billing_snapshot(patient)["billing_address"] == BILLING


def test_no_address_at_all_stays_empty() -> None:
    patient = Patient(first_name="Ana", last_name="Pérez")
    assert patient_billing_snapshot(patient)["billing_address"] is None
