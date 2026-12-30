"""Razorpay webhook: signature verification, idempotent confirmation,
failed/expired/cancelled paths. No network — the webhook endpoint
itself never calls out to Razorpay, only verifies an inbound HMAC
signature and dispatches into payment_gateways.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient
from app.modules.payment_gateways.constants import GatewayRefundState, PaymentRequestState
from app.modules.payment_gateways.models import GatewayRefundRequest, PaymentRequest
from app.modules.payment_gateways.service import GatewayError
from app.modules.payments.models import Payment, Refund
from app.modules.razorpay.models import RazorpaySettings
from app.modules.razorpay.service import RazorpaySettingsService

from .conftest import sign


async def _make_request(
    db_session: AsyncSession,
    *,
    clinic: Clinic,
    patient: Patient,
    user_id,
    provider_reference: str,
    amount: Decimal = Decimal("500.00"),
) -> PaymentRequest:
    request = PaymentRequest(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        provider_key="razorpay",
        requested_amount=amount,
        currency="INR",
        requested_method="upi",
        state=PaymentRequestState.AWAITING_CUSTOMER_ACTION,
        allocation_input=[{"target_type": "on_account", "target_id": None, "amount": str(amount)}],
        context={},
        idempotency_key=str(uuid4()),
        provider_reference=provider_reference,
        created_by=user_id,
    )
    db_session.add(request)
    await db_session.commit()
    await db_session.refresh(request)
    return request


def _captured_payload(
    order_id: str, payment_id: str, amount_paise: int = 50000, method: str = "upi"
) -> dict:
    return {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": payment_id,
                    "order_id": order_id,
                    "amount": amount_paise,
                    "currency": "INR",
                    "method": method,
                    "captured": True,
                    "created_at": 1700000000,
                }
            }
        },
    }


async def test_webhook_rejects_invalid_signature(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_BADSIG",
    )
    body, _ = sign(_captured_payload("order_BADSIG", "pay_BADSIG"))

    resp = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={
            "X-Razorpay-Signature": "not-the-real-signature",
            "Content-Type": "application/json",
        },
    )
    assert resp.status_code == 401

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION  # untouched

    # record_webhook_error only flush()es; without an explicit commit
    # before the 401 is raised, get_db() rolling back the session would
    # wipe this out along with everything else, leaving no trail for
    # diagnosing a misconfigured/rotated webhook secret.
    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert razorpay_settings.last_webhook_error_at is not None


async def test_webhook_processing_error_persists_webhook_health_before_500(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
):
    """A genuine processing exception (not a GatewayError, e.g. a
    malformed provider payload) still answers 500 so Razorpay retries —
    but the webhook-health bookkeeping recorded on the way there must
    survive that response, same reasoning as the 401 path above."""
    body, sig = sign(_captured_payload("order_BOOM", "pay_BOOM", amount_paise="not-a-number"))

    resp = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 500

    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert razorpay_settings.last_webhook_error_at is not None


async def test_webhook_failure_after_confirm_rolls_back_payment_and_persists_error(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
    monkeypatch,
):
    """A failure that hits *after* ``confirm()`` has already flushed a
    Payment + allocations (here simulated via a broken
    ``record_webhook_processed`` call) must roll back that partial
    confirmation before recording the webhook error — a plain commit at
    that point would otherwise persist a half-applied confirmation
    alongside the error record, and a Razorpay retry would land on
    partially-committed state instead of a clean one (review follow-up,
    PR #470)."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_ROLLBACK1",
    )
    # `db.rollback()` inside the handler under test expires every object
    # in this (shared, per-test) session, including `test_clinic` itself
    # — capture the plain id up front rather than touching the ORM
    # instance again after the first request.
    clinic_id = test_clinic.id
    body, sig = sign(_captured_payload("order_ROLLBACK1", "pay_ROLLBACK1"))
    headers = {"X-Razorpay-Signature": sig, "Content-Type": "application/json"}

    async def _boom(db, settings):
        raise RuntimeError("simulated failure after confirmation flush")

    monkeypatch.setattr(RazorpaySettingsService, "record_webhook_processed", _boom)

    resp = await client.post(f"/api/v1/razorpay/webhook/{clinic_id}", content=body, headers=headers)
    assert resp.status_code == 500

    # The confirmation that had already been flushed (PaymentRequest ->
    # succeeded, Payment + allocations) must not have survived.
    await db_session.refresh(request)
    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert request.payment_id is None
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_ROLLBACK1")
        )
    ).scalar()
    assert count == 0

    # But the webhook error was recorded against a fresh, clean row.
    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert "simulated failure" in razorpay_settings.last_webhook_error
    assert razorpay_settings.last_webhook_error_at is not None

    # A retry from this clean state processes normally.
    monkeypatch.undo()
    resp2 = await client.post(
        f"/api/v1/razorpay/webhook/{clinic_id}", content=body, headers=headers
    )
    assert resp2.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.SUCCEEDED
    assert request.payment_id is not None
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_ROLLBACK1")
        )
    ).scalar()
    assert count == 1


async def test_gateway_error_after_confirm_rolls_back_payment_and_persists_error(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
    monkeypatch,
):
    """The ``GatewayError`` branch must be transactionally symmetric
    with the generic ``Exception`` branch above: a ``GatewayError``
    raised *after* ``confirm()`` has already flushed a real Payment +
    allocations (here simulated via a broken ``record_webhook_processed``
    call) must roll that back before recording the error — a plain
    commit at that point would otherwise persist a half-applied
    confirmation alongside a 200 response, and Razorpay would never
    retry it since GatewayError failures are deliberately acked (PR
    #474 review follow-up). Deliberately-retained audit data (the
    rejected event's ``raw_status_snapshot``) must still survive."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_GWERR1",
    )
    # `db.rollback()` inside the handler under test expires every object
    # in this (shared, per-test) session, including `test_clinic` itself
    # — capture the plain id up front rather than touching the ORM
    # instance again after the first request.
    clinic_id = test_clinic.id
    body, sig = sign(_captured_payload("order_GWERR1", "pay_GWERR1"))
    headers = {"X-Razorpay-Signature": sig, "Content-Type": "application/json"}

    async def _boom(db, settings):
        raise GatewayError("simulated data problem after confirmation flush")

    monkeypatch.setattr(RazorpaySettingsService, "record_webhook_processed", _boom)

    resp = await client.post(f"/api/v1/razorpay/webhook/{clinic_id}", content=body, headers=headers)
    # GatewayError failures are deterministic (won't be fixed by a
    # retry) — the response contract stays 200, unlike the generic
    # Exception branch's 500.
    assert resp.status_code == 200

    # The confirmation that had already been flushed (PaymentRequest ->
    # succeeded, Payment + allocations, payment_id) must not survive.
    await db_session.refresh(request)
    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert request.payment_id is None
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_GWERR1")
        )
    ).scalar()
    assert count == 0

    # The rejected event's audit snapshot survives the rollback (it's
    # deliberately-retained audit data, restored on the freshly
    # re-fetched row — not part of the failed confirmation attempt).
    assert request.raw_status_snapshot is not None
    assert request.raw_status_snapshot.get("last_event_type") == "payment_succeeded"
    assert request.raw_status_snapshot.get("last_event_id") == "pay_GWERR1"

    # And the webhook error was recorded against a fresh, clean row.
    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert "simulated data problem" in razorpay_settings.last_webhook_error
    assert razorpay_settings.last_webhook_error_at is not None

    # If the provider (or an operator) retries the same event from this
    # clean state, it processes normally — exactly one Payment.
    monkeypatch.undo()
    resp2 = await client.post(
        f"/api/v1/razorpay/webhook/{clinic_id}", content=body, headers=headers
    )
    assert resp2.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.SUCCEEDED
    assert request.payment_id is not None
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_GWERR1")
        )
    ).scalar()
    assert count == 1


async def test_webhook_unknown_clinic_accepts_and_ignores(client: AsyncClient):
    body, sig = sign(_captured_payload("order_X", "pay_X"))
    resp = await client.post(
        f"/api/v1/razorpay/webhook/{uuid4()}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200  # accept-and-ignore, never leaks existence via error differences


async def test_verified_webhook_creates_exactly_one_payment_with_upi_method(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_OK1",
    )
    body, sig = sign(_captured_payload("order_OK1", "pay_OK1", amount_paise=50000))

    resp = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.SUCCEEDED
    assert request.provider_payment_reference == "pay_OK1"
    assert request.payment_id is not None

    payment = (
        await db_session.execute(select(Payment).where(Payment.id == request.payment_id))
    ).scalar_one()
    assert payment.method == "upi"
    assert payment.amount == Decimal("500.00")
    assert payment.patient_id == test_patient.id
    assert "razorpay:pay_OK1" in (payment.reference or "")

    count = (
        await db_session.execute(
            select(func.count()).select_from(Payment).where(Payment.patient_id == test_patient.id)
        )
    ).scalar()
    assert count == 1


async def test_duplicate_webhook_delivery_never_creates_a_second_payment(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_DUP1",
    )
    body, sig = sign(_captured_payload("order_DUP1", "pay_DUP1"))
    headers = {"X-Razorpay-Signature": sig, "Content-Type": "application/json"}

    r1 = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}", content=body, headers=headers
    )
    r2 = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}", content=body, headers=headers
    )
    assert r1.status_code == 200
    assert r2.status_code == 200

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_DUP1")
        )
    ).scalar()
    assert count == 1


async def test_failed_attempt_keeps_order_open_and_successful_retry_is_booked(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    """#1005: payment.failed reports one attempt on an order that Checkout
    lets the customer retry. It must not end the request — the retry's
    payment.captured on the same order has to book exactly one Payment."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_FAIL1",
    )
    payload = {
        "event": "payment.failed",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_FAIL1",
                    "order_id": "order_FAIL1",
                    "error_code": "GATEWAY_ERROR",
                    "error_description": "insufficient funds",
                }
            }
        },
    }
    body, sig = sign(payload)
    resp = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert request.payment_id is None
    assert request.error_code == "GATEWAY_ERROR"
    assert "insufficient funds" in (request.error_message or "")

    body, sig = sign(_captured_payload("order_FAIL1", "pay_RETRY1"))
    resp = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.SUCCEEDED
    assert request.provider_payment_reference == "pay_RETRY1"
    assert request.payment_id is not None
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_RETRY1")
        )
    ).scalar()
    assert count == 1


async def test_webhook_updates_settings_health(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_HEALTH1",
    )
    body, sig = sign(_captured_payload("order_HEALTH1", "pay_HEALTH1"))
    await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )

    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_received_at is not None
    assert razorpay_settings.last_webhook_processed_at is not None
    assert razorpay_settings.last_webhook_event_type == "payment.captured"


async def test_refund_processed_webhook_completes_refund_exactly_once(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_RF1",
    )
    body, sig = sign(_captured_payload("order_RF1", "pay_RF1"))
    await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    await db_session.refresh(request)

    refund_request = GatewayRefundRequest(
        id=uuid4(),
        clinic_id=test_clinic.id,
        payment_id=request.payment_id,
        payment_request_id=request.id,
        provider_key="razorpay",
        provider_payment_reference="pay_RF1",
        requested_amount=Decimal("100.00"),
        reason_code="duplicate",
        state=GatewayRefundState.PROCESSING,
        idempotency_key=str(uuid4()),
        provider_refund_reference="rfnd_RF1",
        requested_by=user_id,
    )
    db_session.add(refund_request)
    await db_session.commit()

    refund_payload = {
        "event": "refund.processed",
        "payload": {"refund": {"entity": {"id": "rfnd_RF1"}}},
    }
    rbody, rsig = sign(refund_payload)
    r1 = await client.post(
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=rbody,
        headers={"X-Razorpay-Signature": rsig, "Content-Type": "application/json"},
    )
    r2 = await client.post(  # duplicate delivery
        f"/api/v1/razorpay/webhook/{test_clinic.id}",
        content=rbody,
        headers={"X-Razorpay-Signature": rsig, "Content-Type": "application/json"},
    )
    assert r1.status_code == 200
    assert r2.status_code == 200

    await db_session.refresh(refund_request)
    assert refund_request.state == GatewayRefundState.COMPLETED
    count = (
        await db_session.execute(
            select(func.count()).select_from(Refund).where(Refund.payment_id == request.payment_id)
        )
    ).scalar()
    assert count == 1


async def test_refund_processed_webhook_for_failed_refund_answers_200_and_stays_failed(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    """#1132: Razorpay confirming a refund we already marked ``failed``
    (e.g. the core cap check failed after a synchronous provider
    success) must answer 200 so Razorpay stops retrying, leave the
    request ``failed`` with no core ``Refund``, and record the event as
    not applied in the webhook health fields."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    # The handler's rollback expires every ORM object in this shared
    # session — capture the plain id up front.
    clinic_id = test_clinic.id
    request = await _make_request(
        db_session,
        clinic=test_clinic,
        patient=test_patient,
        user_id=user_id,
        provider_reference="order_RFF1",
    )
    body, sig = sign(_captured_payload("order_RFF1", "pay_RFF1"))
    await client.post(
        f"/api/v1/razorpay/webhook/{clinic_id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    await db_session.refresh(request)
    payment_id = request.payment_id

    refund_request = GatewayRefundRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        payment_id=payment_id,
        payment_request_id=request.id,
        provider_key="razorpay",
        provider_payment_reference="pay_RFF1",
        requested_amount=Decimal("100.00"),
        reason_code="duplicate",
        state=GatewayRefundState.FAILED,
        idempotency_key=str(uuid4()),
        provider_refund_reference="rfnd_RFF1",
        requested_by=user_id,
        error_message="Refund exceeds refundable amount",
    )
    db_session.add(refund_request)
    await db_session.commit()

    refund_payload = {
        "event": "refund.processed",
        "payload": {"refund": {"entity": {"id": "rfnd_RFF1"}}},
    }
    rbody, rsig = sign(refund_payload)
    resp = await client.post(
        f"/api/v1/razorpay/webhook/{clinic_id}",
        content=rbody,
        headers={"X-Razorpay-Signature": rsig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    await db_session.refresh(refund_request)
    assert refund_request.state == GatewayRefundState.FAILED
    assert refund_request.refund_id is None
    assert refund_request.error_message == "Refund exceeds refundable amount"
    count = (
        await db_session.execute(
            select(func.count()).select_from(Refund).where(Refund.payment_id == payment_id)
        )
    ).scalar()
    assert count == 0

    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert "rfnd_RFF1" in razorpay_settings.last_webhook_error
    assert "not applied" in razorpay_settings.last_webhook_error


async def test_late_payment_link_paid_webhook_after_cancel_surfaces_for_reconciliation(
    client: AsyncClient,
    db_session: AsyncSession,
    razorpay_settings: RazorpaySettings,
    test_clinic,
    test_patient,
    auth_headers,
):
    """#1781: if a patient pays a link after the request was cancelled,
    no Payment is created (ADR 0029), but the late capture is surfaced
    in the request API, the reconciliation list, and Razorpay webhook health."""
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    clinic_id = test_clinic.id

    request = PaymentRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=test_patient.id,
        provider_key="razorpay",
        requested_amount=Decimal("500.00"),
        currency="INR",
        requested_method="payment_link",
        state=PaymentRequestState.CANCELLED,
        allocation_input=[{"target_type": "on_account", "target_id": None, "amount": "500.00"}],
        context={},
        idempotency_key=str(uuid4()),
        provider_reference="plink_LATE1",
        created_by=user_id,
    )
    db_session.add(request)
    await db_session.commit()

    payload = {
        "event": "payment_link.paid",
        "payload": {
            "payment_link": {"entity": {"id": "plink_LATE1"}},
            "payment": {
                "entity": {
                    "id": "pay_LATE1",
                    "amount": 50000,
                    "currency": "INR",
                    "method": "upi",
                    "created_at": 1700000000,
                }
            },
        },
    }
    body, sig = sign(payload)
    resp = await client.post(
        f"/api/v1/razorpay/webhook/{clinic_id}",
        content=body,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.state == PaymentRequestState.CANCELLED
    assert request.payment_id is None
    assert request.raw_status_snapshot["late_confirmation_after_terminal_state"] == "cancelled"
    assert (
        request.raw_status_snapshot["late_confirmation_provider_payment_reference"] == "pay_LATE1"
    )

    # No core Payment was created.
    count = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.reference == "razorpay:pay_LATE1")
        )
    ).scalar()
    assert count == 0

    # Visible in Razorpay webhook health for admins.
    await db_session.refresh(razorpay_settings)
    assert razorpay_settings.last_webhook_error is not None
    assert "pay_LATE1" in razorpay_settings.last_webhook_error
    assert "reconciliation" in razorpay_settings.last_webhook_error.lower()

    # Visible via GET /payment_gateways/requests?needs_reconciliation=true.
    list_resp = await client.get(
        "/api/v1/payment_gateways/requests",
        headers=auth_headers,
        params={"clinic_id": str(clinic_id), "needs_reconciliation": "true"},
    )
    assert list_resp.status_code == 200
    items = list_resp.json()["data"]
    assert len(items) == 1
    assert items[0]["id"] == str(request.id)
    assert items[0]["late_confirmation"]["provider_payment_reference"] == "pay_LATE1"
