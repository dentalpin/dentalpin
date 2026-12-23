"""GDPR erasure contributor for the payment_gateways module.

Owns the ``payment_gateways`` coverage scope: blanks the patient's email
and phone that a provider adapter echoed into the stored checkout payload
(``payment_requests.checkout_payload_snapshot.checkout_payload``, e.g.
Razorpay's ``prefill``) and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`. Registered via
``PaymentGatewaysModule.get_erasure_contributors``; pulled by ``gdpr``
inside the erasure transaction (ADR 0038). Depends only on core, so
``payment_gateways`` does not need ``gdpr`` installed.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage

from .models import PaymentRequest

#: Keys under which an adapter may copy ``GatewayCustomerInfo`` contact
#: values into ``GatewayCheckoutResult.checkout_payload``, per erasure
#: category. Part of the adapter contract (see ``adapters/base.py``): a key
#: not listed here is not reached by an erasure. Razorpay writes
#: ``prefill.email`` and ``prefill.contact``.
CONTACT_KEYS: dict[str, frozenset[str]] = {
    "email": frozenset({"email"}),
    "phone": frozenset({"contact", "phone"}),
}


def _blank_keys(node: Any, keys: frozenset[str]) -> tuple[Any, bool]:
    """Return a copy of ``node`` with every non-empty string under ``keys``
    set to ``""`` (what an adapter writes when the patient has no such
    contact, so the provider's checkout opens as for a patient without
    one), and whether anything changed."""
    if isinstance(node, dict):
        changed = False
        out: dict = {}
        for key, value in node.items():
            if key in keys and isinstance(value, str) and value:
                out[key] = ""
                changed = True
            else:
                out[key], sub_changed = _blank_keys(value, keys)
                changed = changed or sub_changed
        return out, changed
    if isinstance(node, list):
        items = [_blank_keys(item, keys) for item in node]
        return [item for item, _ in items], any(c for _, c in items)
    return node, False


def redact_checkout_snapshot(snapshot: dict | None, categories: set[str]) -> dict | None:
    """The snapshot with the erased contact copies blanked, or ``None`` when
    nothing changed. Only ``checkout_payload`` is touched; the redirect URL,
    QR fields and everything outside the snapshot stay as they are."""
    if not snapshot or not isinstance(snapshot.get("checkout_payload"), dict):
        return None
    keys = frozenset().union(*(CONTACT_KEYS[c] for c in categories if c in CONTACT_KEYS))
    if not keys:
        return None
    payload, changed = _blank_keys(snapshot["checkout_payload"], keys)
    if not changed:
        return None
    return {**snapshot, "checkout_payload": payload}


class PaymentGatewaysErasureContributor(ErasureContributor):
    """Blank the contact copies in the patient's stored checkout payloads."""

    @property
    def scope(self) -> str:
        return "payment_gateways"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Blank ``email`` / ``phone`` in every payment request's checkout
        payload for this patient, whatever its state.

        The request row itself — amount, currency, state, provider
        references, allocations, the linked ``Payment`` — is the payment
        trail and is not touched. An open request still works: the
        provider checkout reopens with an empty email/phone prefill. A new
        request after the erasure starts from the blanked patient record.
        """
        erased_set = set(erased) & set(CONTACT_KEYS)
        if erased_set:
            requests = (
                (
                    await db.execute(
                        select(PaymentRequest).where(
                            PaymentRequest.clinic_id == clinic_id,
                            PaymentRequest.patient_id == patient_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for request in requests:
                redacted = redact_checkout_snapshot(request.checkout_payload_snapshot, erased_set)
                if redacted is not None:
                    # Plain JSONB column: assign a new dict so the change
                    # is tracked.
                    request.checkout_payload_snapshot = redacted

        status: Literal["erased", "retained", "not_applicable"]
        if erased_set:
            status = "erased"
        elif set(CONTACT_KEYS) & set(retained):
            status = "retained"
        else:
            status = "not_applicable"
        return ErasureCoverage(
            scope=self.scope,
            status=status,
            detail=(
                "Email and phone in the checkout payload stored on the patient's "
                "payment requests. Copies already sent to the payment provider "
                "are not reached."
            ),
        )
