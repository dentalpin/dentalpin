"""Pure logic: amount conversion + provider-method mapping + payload
parsing. No network, no DB.

Webhook signature verification is tested in
``tests/modules/razorpay/test_settings.py`` against
``RazorpaySettingsService.verify_signature`` — the implementation the
webhook route actually calls. ``RazorpayAdapter`` doesn't implement
``verify_webhook_signature`` (see the comment in ``adapter.py``); it
would have been a second, unused copy of the same HMAC check.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.modules.razorpay.adapter import RazorpayAdapter
from app.modules.razorpay.client import from_paise, to_paise
from app.modules.razorpay.constants import map_provider_method


@pytest.mark.parametrize(
    "amount,expected_paise",
    [
        (Decimal("1.00"), 100),
        (Decimal("99.99"), 9999),
        (Decimal("0.01"), 1),
        (Decimal("1234.56"), 123456),
    ],
)
def test_to_paise(amount, expected_paise):
    assert to_paise(amount) == expected_paise


@pytest.mark.parametrize(
    "paise,expected_amount",
    [(100, Decimal("1.00")), (9999, Decimal("99.99")), (1, Decimal("0.01"))],
)
def test_from_paise_round_trips(paise, expected_amount):
    assert from_paise(paise) == expected_amount


@pytest.mark.parametrize(
    "razorpay_method,expected",
    [
        ("upi", "upi"),
        ("card", "card"),
        ("netbanking", "netbanking"),
        ("wallet", "other"),
        ("emi", "card"),
        ("paylater", "other"),
        ("something_new_razorpay_adds_later", "other"),
        (None, "other"),
    ],
)
def test_map_provider_method(razorpay_method, expected):
    assert map_provider_method(razorpay_method) == expected


class TestParseWebhookEvent:
    adapter = RazorpayAdapter()

    async def test_payment_captured_maps_to_payment_succeeded(self):
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_ABC123",
                        "order_id": "order_XYZ789",
                        "amount": 50000,
                        "currency": "INR",
                        "method": "upi",
                        "captured": True,
                        "created_at": 1700000000,
                    }
                }
            },
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is not None
        assert event.event_type == "payment_succeeded"
        assert event.provider_reference == "order_XYZ789"
        assert event.confirmation is not None
        assert event.confirmation.provider_payment_reference == "pay_ABC123"
        assert event.confirmation.confirmed_method == "upi"
        assert event.confirmation.amount == Decimal("500.00")
        assert event.confirmation.captured_at == datetime.fromtimestamp(
            1700000000, tz=event.confirmation.captured_at.tzinfo
        )

    async def test_payment_failed_maps_to_payment_failed(self):
        payload = {
            "event": "payment.failed",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_FAIL1",
                        "order_id": "order_XYZ789",
                        "error_code": "BAD_REQUEST_ERROR",
                        "error_description": "card declined",
                    }
                }
            },
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is not None
        assert event.event_type == "payment_failed"
        assert event.provider_reference == "order_XYZ789"
        assert event.error_message == "card declined"
        # The order stays open for a Checkout retry (#1005).
        assert event.attempt_retryable is True

    async def test_payment_link_paid_maps_to_payment_succeeded_by_link_id(self):
        payload = {
            "event": "payment_link.paid",
            "payload": {
                "payment_link": {"entity": {"id": "plink_LINK1"}},
                "payment": {
                    "entity": {
                        "id": "pay_LINKPAY1",
                        "amount": 25000,
                        "currency": "INR",
                        "method": "card",
                        "created_at": 1700000000,
                    }
                },
            },
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is not None
        assert event.event_type == "payment_succeeded"
        assert event.provider_reference == "plink_LINK1"
        assert event.confirmation.confirmed_method == "card"

    async def test_refund_processed_maps_to_refund_completed_by_refund_id(self):
        payload = {
            "event": "refund.processed",
            "payload": {"refund": {"entity": {"id": "rfnd_R1"}}},
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is not None
        assert event.event_type == "refund_completed"
        assert event.refund_provider_reference == "rfnd_R1"
        assert event.provider_reference is None  # never the PaymentRequest lookup key

    async def test_unrecognized_event_returns_none(self):
        payload = {"event": "something.we.dont.handle", "payload": {}}
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is None

    async def test_authorized_but_not_yet_captured_returns_none(self):
        """payment_capture=1 (auto-capture) means payment.captured follows
        immediately — an authorized-and-already-captured event is
        redundant, not a new state."""
        payload = {
            "event": "payment.authorized",
            "payload": {
                "payment": {"entity": {"id": "pay_X", "order_id": "order_X", "captured": True}}
            },
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is None

    async def test_authorized_not_captured_maps_to_payment_authorized(self):
        payload = {
            "event": "payment.authorized",
            "payload": {
                "payment": {"entity": {"id": "pay_X", "order_id": "order_X", "captured": False}}
            },
        }
        event = await self.adapter.parse_webhook_event(db=None, clinic_id=None, payload=payload)
        assert event is not None
        assert event.event_type == "payment_authorized"
        assert event.provider_reference == "order_X"


class TestCancelPayment:
    """#1781: RazorpayAdapter.cancel_payment closes QR codes and cancels
    payment links at Razorpay, and is a no-op for Orders API methods."""

    async def test_cancel_payment_link_calls_client(self, monkeypatch):
        from types import SimpleNamespace
        from uuid import uuid4

        from app.modules.razorpay import client as rzp_client

        adapter = RazorpayAdapter()
        calls: list[tuple] = []

        async def _fake_creds(db, clinic_id):
            return ("rzp_test_key", "rzp_test_secret")

        async def _fake_cancel_link(key_id, key_secret, payment_link_id):
            calls.append(("cancel_payment_link", key_id, key_secret, payment_link_id))
            return {"id": payment_link_id, "status": "cancelled"}

        monkeypatch.setattr(adapter, "_credentials", _fake_creds)
        monkeypatch.setattr(rzp_client, "cancel_payment_link", _fake_cancel_link)

        req = SimpleNamespace(
            clinic_id=uuid4(),
            requested_method="payment_link",
            provider_reference="plink_CANCEL1",
        )
        await adapter.cancel_payment(db=None, request=req)
        assert calls == [
            ("cancel_payment_link", "rzp_test_key", "rzp_test_secret", "plink_CANCEL1")
        ]

    async def test_close_qr_code_calls_client(self, monkeypatch):
        from types import SimpleNamespace
        from uuid import uuid4

        from app.modules.razorpay import client as rzp_client

        adapter = RazorpayAdapter()
        calls: list[tuple] = []

        async def _fake_creds(db, clinic_id):
            return ("rzp_test_key", "rzp_test_secret")

        async def _fake_close_qr(key_id, key_secret, qr_code_id):
            calls.append(("close_qr_code", key_id, key_secret, qr_code_id))
            return {"id": qr_code_id, "status": "closed"}

        monkeypatch.setattr(adapter, "_credentials", _fake_creds)
        monkeypatch.setattr(rzp_client, "close_qr_code", _fake_close_qr)

        req = SimpleNamespace(
            clinic_id=uuid4(),
            requested_method="qr",
            provider_reference="qr_CLOSE1",
        )
        await adapter.cancel_payment(db=None, request=req)
        assert calls == [("close_qr_code", "rzp_test_key", "rzp_test_secret", "qr_CLOSE1")]

    @pytest.mark.parametrize("method", ["upi", "card"])
    async def test_order_methods_are_noop(self, monkeypatch, method):
        from types import SimpleNamespace
        from uuid import uuid4

        adapter = RazorpayAdapter()

        async def _should_not_be_called(*args, **kwargs):
            raise AssertionError("Orders API has no cancel endpoint")

        monkeypatch.setattr(adapter, "_credentials", _should_not_be_called)

        req = SimpleNamespace(
            clinic_id=uuid4(),
            requested_method=method,
            provider_reference="order_NOOP1",
        )
        await adapter.cancel_payment(db=None, request=req)
