"""GDPR erasure contributor for the telephony module.

Owns the ``telephony`` coverage scope: replaces the erased patient's
number on their call log rows and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`. Registered via
``TelephonyModule.get_erasure_contributors``; pulled by ``gdpr`` inside
the erasure transaction (ADR 0038). Depends only on core, so
``telephony`` does not need ``gdpr`` installed.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage

from .models import CallLog

#: Left in place of an erased number: ``from_number`` is NOT NULL, and the
#: log should read as deliberately cleared. Same marker the notifications
#: contributor writes.
ERASED_PLACEHOLDER = "[erased]"


class TelephonyErasureContributor(ErasureContributor):
    """Anonymise the patient's number on their call log rows."""

    @property
    def scope(self) -> str:
        return "telephony"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Replace the patient's number on calls matched to them.

        The patient is the far end of the call: ``from_number`` on an
        inbound call, ``to_number`` on an outbound one (whose
        ``from_number`` is the clinic's own line and stays). The rows are
        anonymised, not deleted: the log is the clinic's record that the
        call happened, and the timestamps, status and staff note carry no
        copy of a patient contact field.
        """
        if "phone" in erased:
            calls = (
                (
                    await db.execute(
                        select(CallLog).where(
                            CallLog.clinic_id == clinic_id,
                            CallLog.patient_id == patient_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for call in calls:
                if call.direction == "outbound":
                    if call.to_number is not None:
                        call.to_number = ERASED_PLACEHOLDER
                else:
                    call.from_number = ERASED_PLACEHOLDER

        # A call log holds a phone number only, so an email- or
        # identity-only run has nothing here.
        status: Literal["erased", "retained", "not_applicable"]
        if "phone" in erased:
            status = "erased"
        elif "phone" in retained:
            status = "retained"
        else:
            status = "not_applicable"
        return ErasureCoverage(
            scope=self.scope,
            status=status,
            detail="Caller / dialled number on the patient's call log rows.",
        )
