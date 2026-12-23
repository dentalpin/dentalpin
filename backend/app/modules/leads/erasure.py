"""GDPR erasure contributor for the leads module.

Owns the ``leads`` coverage scope: blanks the phone and email a converted
lead still holds for the erased patient and reports its own
:class:`~app.core.erasure.types.ErasureCoverage`. Registered via
``LeadsModule.get_erasure_contributors``; pulled by ``gdpr`` inside the
erasure transaction (ADR 0038). Depends only on core, so ``leads`` does
not need ``gdpr`` installed.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage

from .models import Lead

#: Left in place of an erased phone: ``leads.phone`` is NOT NULL, and the
#: card should read as deliberately cleared, not merely empty. Same marker
#: the notifications contributor writes.
ERASED_PLACEHOLDER = "[erased]"

#: The erasure categories a lead holds a copy of.
_CATEGORIES = frozenset({"email", "phone"})


class LeadsErasureContributor(ErasureContributor):
    """Blank the contact copies on the leads linked to an erased patient."""

    @property
    def scope(self) -> str:
        return "leads"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Clear ``phone`` / ``email`` on the patient's converted leads.

        Only leads linked through ``patient_id`` (set by conversion) are
        touched: an unconverted lead that happens to share a number may be
        a different person. The lead row, its name, motive and status stay —
        the enquiry history is kept, only the erased contact copies go,
        mirroring what the erasure blanks on the patient record.
        """
        erased_set = set(erased) & _CATEGORIES
        if erased_set:
            leads = (
                (
                    await db.execute(
                        select(Lead).where(
                            Lead.clinic_id == clinic_id,
                            Lead.patient_id == patient_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for lead in leads:
                if "phone" in erased_set:
                    lead.phone = ERASED_PLACEHOLDER
                if "email" in erased_set:
                    lead.email = None
                # The sender's reference points at a record of this person
                # outside DentalPin (a call, a chat). Retries are long over
                # by the time a lead is converted, so nothing needs it.
                lead.external_ref = None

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
            detail="Phone, email and the sender's reference on the leads converted into this patient.",
        )
