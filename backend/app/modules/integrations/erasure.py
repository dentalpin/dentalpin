"""GDPR erasure contributor for the integrations module.

Owns the ``integrations`` coverage scope: clears the erased contact
values from the patient's webhook delivery payloads and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`. Registered via
``IntegrationsModule.get_erasure_contributors``; pulled by ``gdpr``
inside the erasure transaction (ADR 0038). Depends only on core, so
``integrations`` does not need ``gdpr`` installed.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage

from .models import WebhookDelivery

#: Payload keys that carry a copy of a patient contact field, per erasure
#: category. Only ``budget.sent`` carries one today (``recipient_email``,
#: ``budget/workflow.py``); every other trigger payload holds ids, times
#: and statuses. The key is set to ``None``, a value the ``budget.sent``
#: contract already has for a manual send, so receivers see a known shape.
_CONTACT_KEYS: dict[str, tuple[str, ...]] = {
    "email": ("recipient_email",),
}


class IntegrationsErasureContributor(ErasureContributor):
    """Clear the erased contact values from the patient's webhook payloads."""

    @property
    def scope(self) -> str:
        return "integrations"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Null the erased keys on every delivery for this patient.

        ``WebhookDelivery.payload`` is both the audit copy and the body the
        outbox sends, so one rewrite covers both: a delivery still
        ``queued`` or ``failed`` with attempts left is sent later without
        the erased value. It is not cancelled: the event itself (a quote
        was sent) is clinic activity the receiver may depend on, and only
        the contact value is erased. Deliveries are matched on the payload's
        ``patient_id``; the row keeps its ids, status and timestamps.
        """
        keys = [key for category in erased for key in _CONTACT_KEYS.get(category, ())]
        if keys:
            deliveries = (
                (
                    await db.execute(
                        select(WebhookDelivery).where(
                            WebhookDelivery.clinic_id == clinic_id,
                            WebhookDelivery.payload["patient_id"].astext == str(patient_id),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for delivery in deliveries:
                payload = delivery.payload or {}
                if any(payload.get(key) is not None for key in keys):
                    # A new dict, not an in-place edit: JSONB changes are
                    # only flushed when the attribute is reassigned.
                    delivery.payload = {**payload, **dict.fromkeys(keys)}

        status: Literal["erased", "retained", "not_applicable"]
        if keys:
            status = "erased"
        elif set(_CONTACT_KEYS) & set(retained):
            status = "retained"
        else:
            status = "not_applicable"
        return ErasureCoverage(
            scope=self.scope,
            status=status,
            detail=(
                "Recipient email in the patient's webhook delivery payloads, "
                "including deliveries not sent yet."
            ),
        )
