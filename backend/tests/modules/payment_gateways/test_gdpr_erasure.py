"""GDPR erasure: the checkout prefill on a payment request follows the erasure.

Starting a payment hands the patient's email and phone to the adapter,
which copies them into the checkout payload (Razorpay's ``prefill``); the
service stores that payload in ``checkout_payload_snapshot`` and
``GET /requests/{id}`` returns it. Without a ``payment_gateways``
contributor the copies survive an erasure that reports both as erased.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.registry import erasure_registry
from app.modules.gdpr.schemas import RetentionPolicyCreate
from app.modules.gdpr.service import ErasureService, RetentionService
from app.modules.patients.models import Patient
from app.modules.payment_gateways import PaymentGatewaysModule
from app.modules.payment_gateways.adapters import GatewayCheckoutResult
from app.modules.payment_gateways.constants import PaymentRequestState
from app.modules.payment_gateways.service import PaymentRequestService

from .conftest import make_confirmation

EMAIL = "priya@test.com"
PHONE = "+919876543210"


@pytest_asyncio.fixture
async def gateways_registered() -> AsyncIterator[None]:
    """Mirror boot: the loader registers the active module's contributors."""
    erasure_registry.clear()
    erasure_registry.register_from(PaymentGatewaysModule())
    yield
    erasure_registry.clear()


def _razorpay_shaped(customer, n: int) -> GatewayCheckoutResult:
    """What the Razorpay adapter returns for a upi/card order."""
    return GatewayCheckoutResult(
        provider_reference=f"order_{n}",
        method="upi",
        checkout_payload={
            "key": "rzp_test_x",
            "order_id": f"order_{n}",
            "amount": 50000,
            "currency": "INR",
            "name": "Gateway Test Clinic",
            "prefill": {
                "name": customer.name or "",
                "email": customer.email or "",
                "contact": customer.phone or "",
            },
            "method": {"upi": True},
        },
    )


@pytest.fixture
def razorpay_like(fake_adapter):
    original = fake_adapter.initiate_payment

    async def initiate(db, *, request, customer):
        await original(db, request=request, customer=customer)
        return _razorpay_shaped(customer, len(fake_adapter.initiate_calls))

    fake_adapter.initiate_payment = initiate
    return fake_adapter


async def _create(db: AsyncSession, clinic, patient, user_id):
    request = await PaymentRequestService.create_and_initiate(
        db,
        clinic_id=clinic.id,
        patient_id=patient.id,
        provider_key="fake",
        amount=Decimal("500.00"),
        currency="INR",
        method="upi",
        allocations=[{"target_type": "on_account", "amount": "500.00"}],
        context=None,
        created_by=user_id,
    )
    await db.commit()
    return request


async def _erase(db: AsyncSession, clinic, patient, categories: list[str], *, policy=True):
    if policy:
        for cat in categories:
            await RetentionService.create(
                db, clinic.id, RetentionPolicyCreate(data_category=cat, retention_years=0)
            )
    return await ErasureService.execute(
        db, clinic.id, patient_id=patient.id, categories=categories, rationale="Art.17"
    )


@pytest.mark.asyncio
async def test_erasure_blanks_the_checkout_prefill_and_keeps_the_payment_trail(
    db_session,
    client,
    auth_headers,
    razorpay_like,
    gateway_clinic,
    gateway_patient,
    gateway_user_id,
    gateways_registered,
):
    open_request = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)
    paid = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)
    await PaymentRequestService.confirm(
        db_session, request=paid, confirmation=make_confirmation(amount=Decimal("500.00"))
    )
    await db_session.commit()
    assert paid.state == PaymentRequestState.SUCCEEDED
    paid_before = (
        paid.state,
        paid.payment_id,
        paid.provider_reference,
        paid.provider_payment_reference,
        paid.requested_amount,
        paid.allocation_input,
        paid.raw_status_snapshot,
    )

    # Another patient of the same clinic keeps their prefill.
    other = Patient(
        clinic_id=gateway_clinic.id,
        first_name="Other",
        last_name="Person",
        email="other@test.com",
        phone="+919800000000",
    )
    db_session.add(other)
    await db_session.commit()
    other_request = await _create(db_session, gateway_clinic, other, gateway_user_id)

    checkouts = [(r.id, r.provider_reference) for r in (open_request, paid)]
    clinic_id = gateway_clinic.id

    result = await _erase(db_session, gateway_clinic, gateway_patient, ["email", "phone"])

    assert {c.scope: c.status for c in result.coverage}.get("payment_gateways") == "erased"

    headers = {**auth_headers, "X-Clinic-ID": str(clinic_id)}
    for request_id, order_id in checkouts:
        r = await client.get(f"/api/v1/payment_gateways/requests/{request_id}", headers=headers)
        assert r.status_code == 200
        assert EMAIL not in r.text and PHONE not in r.text
        payload = r.json()["data"]["checkout"]["checkout_payload"]
        # Checkout still reopens: same order, empty contact prefill.
        assert payload["prefill"] == {"name": "Priya Sharma", "email": "", "contact": ""}
        assert payload["order_id"] == order_id
        assert payload["method"] == {"upi": True}

    await db_session.refresh(paid)
    assert (
        paid.state,
        paid.payment_id,
        paid.provider_reference,
        paid.provider_payment_reference,
        paid.requested_amount,
        paid.allocation_input,
        paid.raw_status_snapshot,
    ) == paid_before

    await db_session.refresh(other_request)
    assert other_request.checkout_payload_snapshot["checkout_payload"]["prefill"] == {
        "name": "Other Person",
        "email": "other@test.com",
        "contact": "+919800000000",
    }

    # A new checkout after the erasure starts from the blanked record.
    retry = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)
    assert retry.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert retry.checkout_payload_snapshot["checkout_payload"]["prefill"]["email"] == ""
    assert retry.checkout_payload_snapshot["checkout_payload"]["prefill"]["contact"] == ""


@pytest.mark.asyncio
async def test_email_only_erasure_keeps_the_phone(
    db_session, razorpay_like, gateway_clinic, gateway_patient, gateway_user_id, gateways_registered
):
    request = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)

    result = await _erase(db_session, gateway_clinic, gateway_patient, ["email"])

    assert {c.scope: c.status for c in result.coverage}.get("payment_gateways") == "erased"
    await db_session.refresh(request)
    prefill = request.checkout_payload_snapshot["checkout_payload"]["prefill"]
    assert (prefill["email"], prefill["contact"]) == ("", PHONE)


@pytest.mark.asyncio
async def test_identity_only_erasure_is_not_applicable(
    db_session, razorpay_like, gateway_clinic, gateway_patient, gateway_user_id, gateways_registered
):
    request = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)

    result = await _erase(db_session, gateway_clinic, gateway_patient, ["identity"])

    assert {c.scope: c.status for c in result.coverage}.get("payment_gateways") == (
        "not_applicable"
    )
    await db_session.refresh(request)
    prefill = request.checkout_payload_snapshot["checkout_payload"]["prefill"]
    assert (prefill["email"], prefill["contact"]) == (EMAIL, PHONE)


@pytest.mark.asyncio
async def test_erasure_without_a_policy_reports_retained(
    db_session, razorpay_like, gateway_clinic, gateway_patient, gateway_user_id, gateways_registered
):
    request = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)

    result = await _erase(db_session, gateway_clinic, gateway_patient, ["phone"], policy=False)

    assert {c.scope: c.status for c in result.coverage}.get("payment_gateways") == "retained"
    await db_session.refresh(request)
    assert request.checkout_payload_snapshot["checkout_payload"]["prefill"]["contact"] == PHONE


@pytest.mark.asyncio
async def test_request_without_a_checkout_payload_is_left_alone(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id, gateways_registered
):
    # The default fake (like Razorpay's QR / payment-link rails) stores no
    # contact copy at all.
    request = await _create(db_session, gateway_clinic, gateway_patient, gateway_user_id)
    before = dict(request.checkout_payload_snapshot)

    result = await _erase(db_session, gateway_clinic, gateway_patient, ["email", "phone"])

    assert {c.scope: c.status for c in result.coverage}.get("payment_gateways") == "erased"
    await db_session.refresh(request)
    assert request.checkout_payload_snapshot == before
