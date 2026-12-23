"""GDPR erasure contributor for the budget module (#657).

Owns the ``budget`` coverage scope: clears the patient's email from the
quote send history and retains the signer's email on signed quotes, which
is evidence of an accepted estimate. Registered via
``BudgetModule.get_erasure_contributors``; pulled by ``gdpr`` inside the
erasure transaction (ADR 0038).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor, ErasureCoverage

from .models import Budget, BudgetHistory, BudgetSignature

#: The history-state key ``BudgetWorkflowService.send_budget`` writes the
#: patient's email under.
_RECIPIENT_KEY = "recipient_email"

_ERASED_DETAIL = "Recipient emails in the patient's quote send history."
_RETAINED_DETAIL = (
    "Signed quotes keep the signer's email so the signature stays bound to the "
    "document (Art. 17(3)(e)); the quote send history no longer holds the patient's email."
)
_POLICY_RETAINED_DETAIL = (
    "Quote send history and signed quotes keep their email copies while the email is retained."
)


class BudgetErasureContributor(ErasureContributor):
    """Clear the send-history email, retain the signer's email, on a GDPR erasure.

    This module copies the patient's email in two places, and no phone or
    national id — so ``email`` is the only category it acts on and a
    phone-only or identity-only run reports ``not_applicable``:

    - ``budget_history`` ``recipient_email`` (the ``sent`` row of an email
      send, returned by ``GET /budgets/{id}/history``). Cleared: it is a
      delivery record, not evidence of acceptance. The row itself stays.
    - ``BudgetSignature.signed_by_email``. Retained: the signature binds a
      named signer to a document hash; blanking its email would break that
      binding, which is what makes the acceptance provable (Art. 17(3)(e),
      establishment of legal claims).
    """

    @property
    def scope(self) -> str:
        return "budget"

    async def erase(
        self,
        clinic_id: UUID,
        patient_id: UUID,
        erased: list[str],
        retained: list[str],
        db: AsyncSession,
    ) -> ErasureCoverage:
        """Blank ``recipient_email`` in the patient's quote history.

        Runs inside the erasure's transaction (no commit). Only when
        ``email`` was erased from the patient record: a policy that retains
        the email retains this scope's copies too.
        """
        status: Literal["erased", "retained", "not_applicable"]
        if "email" not in erased:
            if "email" in retained:
                return ErasureCoverage(
                    scope=self.scope, status="retained", detail=_POLICY_RETAINED_DETAIL
                )
            return ErasureCoverage(scope=self.scope, status="not_applicable", detail=_ERASED_DETAIL)

        budget_ids = select(Budget.id).where(
            Budget.clinic_id == clinic_id, Budget.patient_id == patient_id
        )
        rows = (
            await db.execute(
                select(BudgetHistory).where(
                    BudgetHistory.clinic_id == clinic_id,
                    BudgetHistory.budget_id.in_(budget_ids),
                    or_(
                        BudgetHistory.new_state.has_key(_RECIPIENT_KEY),
                        BudgetHistory.previous_state.has_key(_RECIPIENT_KEY),
                    ),
                )
            )
        ).scalars()
        for row in rows:
            # Reassign a new dict: JSONB columns don't track in-place edits.
            for attr in ("new_state", "previous_state"):
                state = getattr(row, attr)
                if isinstance(state, dict) and state.get(_RECIPIENT_KEY) is not None:
                    setattr(row, attr, {**state, _RECIPIENT_KEY: None})

        signer_email_kept = await db.scalar(
            select(BudgetSignature.id)
            .where(
                BudgetSignature.clinic_id == clinic_id,
                BudgetSignature.budget_id.in_(budget_ids),
                BudgetSignature.signed_by_email.is_not(None),
            )
            .limit(1)
        )
        if signer_email_kept is not None:
            status = "retained"
            detail = _RETAINED_DETAIL
        else:
            status = "erased"
            detail = _ERASED_DETAIL
        return ErasureCoverage(scope=self.scope, status=status, detail=detail)
