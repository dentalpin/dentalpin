"""The Razorpay checkout payload keeps contacts only where an erasure looks.

``payment_gateways``' erasure contributor blanks contact values under the
keys in ``CONTACT_KEYS``. This pins that the real Razorpay adapter writes
the patient's email and phone under those keys, so a rename on either
side cannot silently leave the prefill behind after an erasure.
"""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.payment_gateways.adapters import GatewayCustomerInfo
from app.modules.payment_gateways.erasure import redact_checkout_snapshot
from app.modules.razorpay import client as rz
from app.modules.razorpay.adapter import RazorpayAdapter

EMAIL = "asha@example.com"
PHONE = "+919812345678"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["upi", "card"])
async def test_erasure_reaches_every_contact_copy_in_the_checkout_payload(
    db_session, test_clinic, razorpay_settings, monkeypatch, method
):
    async def create_order(key_id, key_secret, **kw):
        return {"id": "order_X1", "amount": 10000, "currency": "INR", "status": "created"}

    monkeypatch.setattr(rz, "create_order", create_order)
    request = SimpleNamespace(
        id=uuid4(),
        clinic_id=test_clinic.id,
        requested_method=method,
        requested_amount=Decimal("100.00"),
        currency="INR",
    )
    checkout = await RazorpayAdapter().initiate_payment(
        db_session,
        request=request,
        customer=GatewayCustomerInfo(name="Asha Rao", email=EMAIL, phone=PHONE),
    )
    snapshot = {"checkout_payload": checkout.checkout_payload}
    assert EMAIL in json.dumps(snapshot) and PHONE in json.dumps(snapshot)

    redacted = redact_checkout_snapshot(snapshot, {"email", "phone"})

    assert redacted is not None
    assert EMAIL not in json.dumps(redacted) and PHONE not in json.dumps(redacted)
    assert redacted["checkout_payload"]["prefill"]["name"] == "Asha Rao"
    assert redacted["checkout_payload"]["order_id"] == "order_X1"
