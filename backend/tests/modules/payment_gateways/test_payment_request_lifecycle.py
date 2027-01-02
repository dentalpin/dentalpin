"""PaymentRequest creation, confirmation, and idempotency.

Uses ``FakeAdapter`` (conftest) — no network, no real provider.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.modules.budget.models import Budget
from app.modules.payment_gateways.adapters import GatewayConfirmation, GatewayWebhookEvent
from app.modules.payment_gateways.constants import (
    PaymentRequestState,
    PaymentRequestTransitionError,
)
from app.modules.payment_gateways.service import GatewayError, PaymentRequestService
from app.modules.payments.models import Payment, PaymentAllocation

from .conftest import make_confirmation


async def _create(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id, **overrides
):
    kwargs = dict(
        clinic_id=gateway_clinic.id,
        patient_id=gateway_patient.id,
        provider_key="fake",
        amount=Decimal("500.00"),
        currency="INR",
        method="upi",
        allocations=[{"target_type": "on_account", "amount": "500.00"}],
        context=None,
        created_by=gateway_user_id,
    )
    kwargs.update(overrides)
    return await PaymentRequestService.create_and_initiate(db_session, **kwargs)


async def test_create_and_initiate_happy_path(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert request.provider_reference == "fake_order_1"
    assert request.checkout_payload_snapshot is not None
    assert len(fake_adapter.initiate_calls) == 1


async def test_create_rejects_allocation_sum_mismatch(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    with pytest.raises(GatewayError, match="does not match"):
        await _create(
            db_session,
            fake_adapter,
            gateway_clinic,
            gateway_patient,
            gateway_user_id,
            allocations=[{"target_type": "on_account", "amount": "1.00"}],
        )
    assert len(fake_adapter.initiate_calls) == 0  # never even reaches the provider


async def test_create_rejects_unsupported_currency(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    with pytest.raises(GatewayError, match="does not support currency"):
        await _create(
            db_session,
            fake_adapter,
            gateway_clinic,
            gateway_patient,
            gateway_user_id,
            currency="USD",
        )
    assert len(fake_adapter.initiate_calls) == 0  # never even reaches the provider


async def test_create_rejects_unsupported_method(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    with pytest.raises(GatewayError, match="does not support"):
        await _create(
            db_session,
            fake_adapter,
            gateway_clinic,
            gateway_patient,
            gateway_user_id,
            method="netbanking",
        )


async def test_create_rejects_unknown_provider(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    with pytest.raises(GatewayError, match="Unknown or inactive"):
        await _create(
            db_session,
            fake_adapter,
            gateway_clinic,
            gateway_patient,
            gateway_user_id,
            provider_key="ghost",
        )


async def test_create_rejects_when_adapter_not_configured_for_clinic(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    fake_adapter.unsupported_clinics.add(gateway_clinic.id)
    with pytest.raises(GatewayError, match="not configured"):
        await _create(db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id)


async def test_create_is_idempotent_on_retry_key(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    r1 = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        idempotency_key="retry-1",
    )
    r2 = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        idempotency_key="retry-1",
    )
    assert r1.id == r2.id
    assert len(fake_adapter.initiate_calls) == 1  # provider was only ever asked once


async def test_adapter_failure_marks_request_failed_and_persists(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    fake_adapter.initiate_should_raise = RuntimeError("provider outage")
    with pytest.raises(GatewayError, match="Could not start payment"):
        await _create(db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id)

    # The service commits the failed row explicitly before raising —
    # confirm it actually survives (would vanish on a bare db.flush()
    # since the router-level exception rolls the request session back).
    from app.modules.payment_gateways.models import PaymentRequest

    row = (
        await db_session.execute(
            select(PaymentRequest).where(PaymentRequest.clinic_id == gateway_clinic.id)
        )
    ).scalar_one()
    assert row.state == PaymentRequestState.FAILED
    assert "provider outage" in row.error_message


async def test_capture_after_budget_closes_keeps_original_target(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    budget = Budget(
        id=uuid4(),
        clinic_id=gateway_clinic.id,
        patient_id=gateway_patient.id,
        budget_number=f"PRES-{uuid4().hex[:6]}",
        status="accepted",
        valid_from=date.today(),
        created_by=gateway_user_id,
        total=Decimal("500.00"),
    )
    db_session.add(budget)
    await db_session.flush()
    target = {"target_type": "budget", "target_id": str(budget.id), "amount": "500.00"}
    request = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        allocations=[target],
    )
    budget.status = "expired"
    await db_session.flush()

    await PaymentRequestService.confirm(
        db_session, request=request, confirmation=make_confirmation(amount=Decimal("500.00"))
    )

    assert request.state == PaymentRequestState.SUCCEEDED
    assert request.allocation_input == [target]
    allocation = await db_session.scalar(
        select(PaymentAllocation).where(PaymentAllocation.payment_id == request.payment_id)
    )
    assert allocation.budget_id == budget.id


async def test_confirm_creates_exactly_one_payment(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    confirmation = make_confirmation(amount=Decimal("500.00"))

    confirmed = await PaymentRequestService.confirm(
        db_session, request=request, confirmation=confirmation
    )

    assert confirmed.state == PaymentRequestState.SUCCEEDED
    assert confirmed.payment_id is not None
    assert confirmed.provider_payment_reference == "fake_pay_1"

    count = (
        await db_session.execute(
            select(func.count()).select_from(Payment).where(Payment.id == confirmed.payment_id)
        )
    ).scalar()
    assert count == 1

    payment = (
        await db_session.execute(select(Payment).where(Payment.id == confirmed.payment_id))
    ).scalar_one()
    assert payment.method == "upi"
    assert payment.amount == Decimal("500.00")
    assert payment.patient_id == gateway_patient.id


async def test_confirm_books_payment_date_on_clinic_local_calendar_day(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    """A capture just after midnight in the clinic's own timezone must
    book on that local calendar date, not the UTC date it still is at
    that instant (review follow-up, PR #470)."""
    gateway_clinic.timezone = "Asia/Kolkata"
    await db_session.flush()

    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    # 2026-01-01 18:45:00+00:00 == 2026-01-02 00:15 IST.
    confirmation = GatewayConfirmation(
        provider_payment_reference="fake_pay_tz",
        confirmed_method="upi",
        amount=Decimal("500.00"),
        currency="INR",
        captured_at=datetime(2026, 1, 1, 18, 45, 0, tzinfo=UTC),
    )

    confirmed = await PaymentRequestService.confirm(
        db_session, request=request, confirmation=confirmation
    )

    payment = (
        await db_session.execute(select(Payment).where(Payment.id == confirmed.payment_id))
    ).scalar_one()
    assert payment.payment_date == date(2026, 1, 2)


async def test_confirm_is_idempotent_duplicate_webhook_never_double_pays(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    confirmation = make_confirmation(amount=Decimal("500.00"))

    first = await PaymentRequestService.confirm(
        db_session, request=request, confirmation=confirmation
    )
    second = await PaymentRequestService.confirm(
        db_session, request=request, confirmation=confirmation
    )

    assert first.payment_id == second.payment_id
    total = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.patient_id == gateway_patient.id)
        )
    ).scalar()
    assert total == 1


async def test_confirm_rejects_amount_mismatch_and_creates_no_payment(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    wrong_amount_confirmation = make_confirmation(amount=Decimal("1.00"))

    with pytest.raises(GatewayError, match="does not match"):
        await PaymentRequestService.confirm(
            db_session, request=request, confirmation=wrong_amount_confirmation
        )

    total = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.patient_id == gateway_patient.id)
        )
    ).scalar()
    assert total == 0


async def test_confirm_rejects_currency_mismatch_and_creates_no_payment(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    wrong_currency_confirmation = make_confirmation(amount=Decimal("500.00"), currency="USD")

    with pytest.raises(GatewayError, match="does not match"):
        await PaymentRequestService.confirm(
            db_session, request=request, confirmation=wrong_currency_confirmation
        )

    total = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.patient_id == gateway_patient.id)
        )
    ).scalar()
    assert total == 0


@pytest.mark.parametrize("terminal_method", ["fail", "expire", "cancel"])
async def test_terminal_paths_never_create_a_payment(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id, terminal_method
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )

    if terminal_method == "fail":
        result = await PaymentRequestService.fail(
            db_session, request=request, error_message="declined"
        )
        assert result.state == PaymentRequestState.FAILED
    elif terminal_method == "expire":
        result = await PaymentRequestService.expire(db_session, request=request)
        assert result.state == PaymentRequestState.EXPIRED
    else:
        result = await PaymentRequestService.cancel(db_session, request=request)
        assert result.state == PaymentRequestState.CANCELLED

    assert result.payment_id is None
    total = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.patient_id == gateway_patient.id)
        )
    ).scalar()
    assert total == 0

    # A late "succeeded" confirmation after the terminal transition
    # must never resurrect it into a Payment.
    late_confirmation = make_confirmation(amount=Decimal("500.00"))
    unchanged = await PaymentRequestService.confirm(
        db_session, request=result, confirmation=late_confirmation
    )
    assert unchanged.state == result.state
    assert unchanged.payment_id is None


async def test_terminal_transitions_are_idempotent_no_ops(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    await PaymentRequestService.cancel(db_session, request=request)
    # Calling cancel again (or fail/expire) on an already-terminal
    # request must not raise — never a PaymentRequestTransitionError
    # for a state a retry/race can legitimately hit twice.
    again = await PaymentRequestService.cancel(db_session, request=request)
    assert again.state == PaymentRequestState.CANCELLED


async def test_retryable_failed_attempt_keeps_request_open_and_retry_is_booked(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    """#1005: a failed attempt the provider lets the customer retry (a
    declined card on a Razorpay order) used to mark the request
    ``failed`` — so the capture of the successful retry on the same
    order hit confirm()'s terminal-state guard and was never booked."""
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    failed_attempt = GatewayWebhookEvent(
        event_type="payment_failed",
        provider_reference=request.provider_reference,
        provider_event_id="fake_pay_failed",
        error_code="BAD_REQUEST_ERROR",
        error_message="card declined",
        attempt_retryable=True,
    )
    result = await PaymentRequestService.apply_webhook_event(
        db_session, request=request, event=failed_attempt
    )
    assert result.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert result.failed_at is None
    assert result.error_code == "BAD_REQUEST_ERROR"
    assert result.error_message == "card declined"

    retry = GatewayWebhookEvent(
        event_type="payment_succeeded",
        provider_reference=request.provider_reference,
        provider_event_id="fake_pay_retry",
        confirmation=make_confirmation("fake_pay_retry", amount=Decimal("500.00")),
    )
    booked = await PaymentRequestService.apply_webhook_event(
        db_session, request=result, event=retry
    )
    assert booked.state == PaymentRequestState.SUCCEEDED
    assert booked.payment_id is not None
    assert booked.provider_payment_reference == "fake_pay_retry"


async def test_non_retryable_failure_is_still_terminal(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    result = await PaymentRequestService.apply_webhook_event(
        db_session,
        request=request,
        event=GatewayWebhookEvent(
            event_type="payment_failed",
            provider_reference=request.provider_reference,
            error_message="declined",
        ),
    )
    assert result.state == PaymentRequestState.FAILED
    assert result.failed_at is not None


@pytest.mark.parametrize("terminal_method", ["expire", "cancel"])
async def test_retryable_failure_on_closed_request_changes_nothing(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id, terminal_method
):
    """A retryable failure never reopens an expired/cancelled request, and
    a later capture is still refused there (manual reconciliation)."""
    request = await _create(
        db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
    )
    closed = await getattr(PaymentRequestService, terminal_method)(db_session, request=request)
    closed_state = closed.state

    result = await PaymentRequestService.apply_webhook_event(
        db_session,
        request=closed,
        event=GatewayWebhookEvent(
            event_type="payment_failed",
            provider_reference=request.provider_reference,
            error_code="BAD_REQUEST_ERROR",
            error_message="card declined",
            attempt_retryable=True,
        ),
    )
    assert result.state == closed_state
    assert result.error_code is None

    late = await PaymentRequestService.confirm(
        db_session, request=result, confirmation=make_confirmation(amount=Decimal("500.00"))
    )
    assert late.state == closed_state
    assert late.payment_id is None


def test_illegal_transition_from_succeeded_back_to_pending_is_rejected():
    from app.modules.payment_gateways.constants import validate_payment_request_transition

    with pytest.raises(PaymentRequestTransitionError):
        validate_payment_request_transition(
            PaymentRequestState.SUCCEEDED, PaymentRequestState.PENDING
        )


def test_gateway_amounts_are_cents_only():
    """A sub-cent request amount was stored rounded while the allocations
    kept the raw value, so the captured payment could never be recorded
    (allocation sum ≠ amount); refunds the same (#989)."""
    from uuid import uuid4

    from pydantic import ValidationError

    from app.modules.payment_gateways.schemas import (
        GatewayRefundRequestCreate,
        PaymentRequestCreate,
    )

    with pytest.raises(ValidationError):
        PaymentRequestCreate(
            patient_id=uuid4(),
            provider_key="fake",
            amount=Decimal("100.005"),
            method="upi",
            allocations=[{"target_type": "on_account", "amount": Decimal("100.005")}],
        )
    with pytest.raises(ValidationError):
        GatewayRefundRequestCreate(payment_id=uuid4(), amount=Decimal("1.001"), reason_code="other")
    ok = PaymentRequestCreate(
        patient_id=uuid4(),
        provider_key="fake",
        amount=Decimal("100.00"),
        method="upi",
        allocations=[{"target_type": "on_account", "amount": Decimal("100")}],
    )
    assert ok.amount == Decimal("100.00")


async def test_cancel_invokes_adapter_cancel_payment_once(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    """#1781: cancelling a payment request must notify the provider so an
    open link/QR is closed and cannot be paid afterwards; a second cancel
    is a no-op and must not call the provider again."""
    request = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        method="payment_link",
    )

    cancelled = await PaymentRequestService.cancel(db_session, request=request)
    assert cancelled.state == PaymentRequestState.CANCELLED
    assert fake_adapter.cancel_calls == [request.id]

    await PaymentRequestService.cancel(db_session, request=cancelled)
    assert fake_adapter.cancel_calls == [request.id]


async def test_cancel_provider_error_raises_gateway_error_and_leaves_request_open(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    """#1781: if the provider refuses or fails to close the link/QR, do not
    silently mark the request cancelled locally while it remains payable."""
    request = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        method="payment_link",
    )
    fake_adapter.cancel_should_raise = RuntimeError("provider unavailable")

    with pytest.raises(GatewayError, match="Could not cancel payment"):
        await PaymentRequestService.cancel(db_session, request=request)

    assert request.state == PaymentRequestState.AWAITING_CUSTOMER_ACTION
    assert request.cancelled_at is None


async def test_payment_cancelled_webhook_does_not_call_provider_cancel(
    db_session, fake_adapter, gateway_clinic, gateway_patient, gateway_user_id
):
    """#1781: a provider-originated cancellation webhook must not call back
    into the provider to cancel an already-cancelled link/QR."""
    request = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        method="payment_link",
    )

    result = await PaymentRequestService.apply_webhook_event(
        db_session,
        request=request,
        event=GatewayWebhookEvent(
            event_type="payment_cancelled",
            provider_reference=request.provider_reference,
        ),
    )
    assert result.state == PaymentRequestState.CANCELLED
    assert fake_adapter.cancel_calls == []


async def test_late_confirmation_surfaced_on_request_and_reconciliation_list(
    client,
    auth_headers,
    db_session,
    fake_adapter,
    gateway_clinic,
    gateway_patient,
    gateway_user_id,
    test_clinic,
    caplog,
):
    """#1781: a late capture after terminal state must not create a Payment
    (ADR 0029), but must be logged and surfaced to staff via GET /requests/{id}
    and GET /requests?needs_reconciliation=true (scoped to clinic)."""
    import logging

    cancelled_req = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        method="payment_link",
    )
    await PaymentRequestService.cancel(db_session, request=cancelled_req)

    normal_req = await _create(
        db_session,
        fake_adapter,
        gateway_clinic,
        gateway_patient,
        gateway_user_id,
        method="upi",
    )

    late_confirmation = make_confirmation("fake_pay_late_1", amount=Decimal("500.00"))
    with caplog.at_level(logging.WARNING, logger="app.modules.payment_gateways.service"):
        unchanged = await PaymentRequestService.confirm(
            db_session, request=cancelled_req, confirmation=late_confirmation
        )
    await db_session.commit()

    assert unchanged.state == PaymentRequestState.CANCELLED
    assert unchanged.payment_id is None
    assert any("fake_pay_late_1" in rec.message for rec in caplog.records)

    # Single-request read surfaces late_confirmation details.
    detail_resp = await client.get(
        f"/api/v1/payment_gateways/requests/{cancelled_req.id}",
        headers=auth_headers,
        params={"clinic_id": str(gateway_clinic.id)},
    )
    assert detail_resp.status_code == 200
    detail = detail_resp.json()["data"]
    assert detail["late_confirmation"] is not None
    assert detail["late_confirmation"]["terminal_state"] == "cancelled"
    assert detail["late_confirmation"]["provider_payment_reference"] == "fake_pay_late_1"
    assert Decimal(detail["late_confirmation"]["amount"]) == Decimal("500.00")
    assert detail["late_confirmation"]["currency"] == "INR"
    assert detail["late_confirmation"]["captured_at"] is not None

    # Reconciliation list returns only requests needing reconciliation.
    list_resp = await client.get(
        "/api/v1/payment_gateways/requests",
        headers=auth_headers,
        params={"clinic_id": str(gateway_clinic.id), "needs_reconciliation": "true"},
    )
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["total"] == 1
    assert [r["id"] for r in body["data"]] == [str(cancelled_req.id)]
    assert body["data"][0]["late_confirmation"]["provider_payment_reference"] == "fake_pay_late_1"

    # Non-reconciliation filter excludes the late-confirmed request.
    clean_resp = await client.get(
        "/api/v1/payment_gateways/requests",
        headers=auth_headers,
        params={"clinic_id": str(gateway_clinic.id), "needs_reconciliation": "false"},
    )
    assert clean_resp.status_code == 200
    assert [r["id"] for r in clean_resp.json()["data"]] == [str(normal_req.id)]

    # Multi-tenant isolation: another clinic sees nothing.
    other_resp = await client.get(
        "/api/v1/payment_gateways/requests",
        headers=auth_headers,
        params={"clinic_id": str(test_clinic.id), "needs_reconciliation": "true"},
    )
    assert other_resp.status_code == 200
    assert other_resp.json()["total"] == 0

    # No core Payment was created.
    total_payments = (
        await db_session.execute(
            select(func.count())
            .select_from(Payment)
            .where(Payment.patient_id == gateway_patient.id)
        )
    ).scalar()
    assert total_payments == 0
