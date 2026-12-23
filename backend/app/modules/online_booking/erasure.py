"""GDPR erasure contributor for the online booking module.

Owns the ``online_booking`` coverage scope: blanks the email and phone an
accepted booking request still holds for the erased patient, redacts the
confirmation email that was sent for it, and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`. Registered via
``OnlineBookingModule.get_erasure_contributors``; pulled by ``gdpr`` inside
the erasure transaction (ADR 0038). Depends only on core and on
``notifications`` (already in the manifest), so the module does not need
``gdpr`` installed.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage
from app.modules.notifications.erasure import ERASED_PLACEHOLDER
from app.modules.notifications.models import CommunicationMessage

from .models import BookingRequest

#: The erasure categories a booking request holds a copy of.
_CATEGORIES = frozenset({"email", "phone"})


def confirmation_dedup_key(request_id: UUID) -> str:
    """``dedup_key`` of the confirmation email queued for a request (``service._queue_email``)."""
    return f"online_booking:booking_confirmation:{request_id}"


class OnlineBookingErasureContributor(ErasureContributor):
    """Blank the contact copies on the booking requests linked to an erased patient."""

    @property
    def scope(self) -> str:
        return "online_booking"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Clear ``contact_email`` / ``contact_phone`` on the patient's requests.

        Only requests linked through ``patient_id`` (set on acceptance) are
        touched: an open or rejected request that shares an address may be
        another person. The request row, its name, slot and reason stay, as
        the patient's own name does; ``NULL`` is what the 90-day retention
        leaves too.

        The confirmation email was queued before any patient existed, so its
        log row has ``patient_id = NULL`` and the ``notifications``
        contributor does not reach it. It is found through the request it
        was sent for (its ``dedup_key``), never by matching the address.
        """
        erased_set = set(erased) & _CATEGORIES
        if erased_set:
            requests = (
                (
                    await db.execute(
                        select(BookingRequest).where(
                            BookingRequest.clinic_id == clinic_id,
                            BookingRequest.patient_id == patient_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for item in requests:
                if "phone" in erased_set:
                    item.contact_phone = None
                if "email" in erased_set:
                    item.contact_email = None
            if "email" in erased_set and requests:
                await _redact_confirmations(db, clinic_id, [item.id for item in requests])

        status: Literal["erased", "retained", "not_applicable"]
        if erased_set:
            status = "erased"
        elif _CATEGORIES & set(retained):
            status = "retained"
        else:
            status = "not_applicable"
        return ErasureCoverage(
            scope=self.scope,
            status=status,
            detail=(
                "Email and phone on the booking requests accepted for this patient, "
                "and the confirmation email sent for them."
            ),
        )


async def _redact_confirmations(db: AsyncSession, clinic_id: UUID, request_ids: list[UUID]) -> None:
    """Redact the confirmation emails of these requests like the notifications contributor."""
    rows = (
        (
            await db.execute(
                select(CommunicationMessage)
                .where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.channel == "email",
                    CommunicationMessage.dedup_key.in_(
                        [confirmation_dedup_key(rid) for rid in request_ids]
                    ),
                    CommunicationMessage.to_address != ERASED_PLACEHOLDER,
                )
                .order_by(CommunicationMessage.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    for message in rows:
        message.to_address = ERASED_PLACEHOLDER
        message.subject = None
        message.body_text = None
        message.context_data = None
        message.error_message = None
        if message.status in ("queued", "sending", "failed", "awaiting_manual"):
            message.status = "skipped"
