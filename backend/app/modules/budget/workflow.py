"""Budget workflow service - state machine and status transitions."""

import hashlib
import logging
import secrets
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import bcrypt
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.events import EventType, event_bus
from app.core.utils.clinic_settings import read_budget_days_setting
from app.core.utils.dates import clinic_today_for

from .models import Budget, BudgetAccessLog, BudgetSignature
from .pricing import allocate_global_discount, net_line_amount
from .service import BudgetHistoryService, BudgetService

logger = logging.getLogger(__name__)

# Valid status transitions. ``completed`` is no longer a reachable
# status — kept as a no-op terminal entry so existing rows persisted
# from older versions still satisfy the can_transition lookup
# without surfacing in any new flow.
VALID_TRANSITIONS: dict[str, list[str]] = {
    "draft": ["sent", "accepted", "rejected", "cancelled"],
    "sent": ["accepted", "rejected", "expired", "cancelled"],
    "accepted": ["cancelled"],
    "completed": [],  # Legacy terminal state — no new transitions land here
    "rejected": [],  # Terminal state
    "expired": [],  # Terminal state
    "cancelled": [],  # Terminal state
}

# Public-link auth method values stored in ``Budget.public_auth_method``.
PUBLIC_AUTH_METHODS: set[str] = {"phone_last4", "dob", "manual_code", "none"}

# Patient-facing rejection reasons (closed catalogue from the public link).
PUBLIC_REJECTION_REASONS: set[str] = {"price", "time", "second_opinion", "other"}

# Lockout / rate-limit policy. See ADR 0006.
PUBLIC_AUTH_FAIL_LIMIT_WINDOW = 5  # failures inside the rolling window
PUBLIC_AUTH_FAIL_WINDOW = timedelta(minutes=15)
PUBLIC_AUTH_TOTAL_FAIL_LOCKOUT = 10  # total failures → token lock
PUBLIC_SESSION_TTL = timedelta(minutes=30)

# Default budget validity period when the clinic has no override.
DEFAULT_BUDGET_VALIDITY_DAYS = 30
# Default plan auto-close window after the budget has expired.
DEFAULT_PLAN_AUTO_CLOSE_DAYS = 30


def _hash_password(plaintext: str) -> str:
    """Hash a manual-code with bcrypt. Returns the encoded hash string."""
    return bcrypt.hashpw(plaintext.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(plaintext: str, hashed: str) -> bool:
    """Constant-time bcrypt verification. False on any error."""
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(plaintext.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def _hash_ip(raw_ip: str | None) -> str:
    """SHA-256 of the requester IP (privacy-preserving). Empty string
    when no IP is available (e.g. unit tests)."""
    payload = (raw_ip or "").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


async def _resolve_clinic_settings(db: AsyncSession, clinic_id: UUID) -> dict:
    """Read ``clinic.settings`` JSONB for budget-related toggles.

    Implemented with raw SQL to avoid importing the auth.Clinic model
    (which is core, but the lookup is settings-specific and we want a
    single small read).
    """
    row = (
        await db.execute(
            text("SELECT settings FROM clinics WHERE id = :id"),
            {"id": clinic_id},
        )
    ).first()
    return (row.settings if row and row.settings else {}) or {}


async def fresh_valid_until(db: AsyncSession, source: Budget) -> date | None:
    """``valid_until`` for a new draft cloned from ``source`` (resend/duplicate).

    The window restarts today with the clinic's ``budget_expiry_days``,
    the same rule ``create_from_plan_snapshot`` uses for a new quote.
    Copying the source's date gave an expired quote's resend a window
    that had already ended (issue #1113). A source with no expiry keeps
    none.
    """
    if source.valid_until is None:
        return None
    clinic_settings = await _resolve_clinic_settings(db, source.clinic_id)
    validity_days = read_budget_days_setting(
        clinic_settings, "budget_expiry_days", DEFAULT_BUDGET_VALIDITY_DAYS
    )
    return await clinic_today_for(db, source.clinic_id) + timedelta(days=validity_days)


class BudgetWorkflowError(Exception):
    """Exception for workflow validation errors."""

    pass


class BudgetWorkflowService:
    """Service for budget status transitions and workflow operations."""

    @staticmethod
    def can_transition(current_status: str, new_status: str) -> bool:
        """Check if a status transition is valid."""
        allowed = VALID_TRANSITIONS.get(current_status, [])
        return new_status in allowed

    @staticmethod
    async def _lock_status(db: AsyncSession, budget: Budget) -> None:
        """Lock the budget row and re-read its status before a transition.

        The router loaded ``budget`` without a lock, so two clicks at once
        both saw the old status and both transitioned: two signatures on one
        budget, ``budget.accepted`` published twice.
        """
        await db.refresh(budget, attribute_names=["status"], with_for_update=True)

    @staticmethod
    async def send_budget(
        db: AsyncSession,
        budget: Budget,
        sent_by: UUID,
        send_method: str = "manual",  # "manual" | "email" | "whatsapp"
        recipient_email: str | None = None,
        custom_message: str | None = None,
    ) -> Budget:
        """Mark budget as sent to patient.

        Args:
            db: Database session.
            budget: Budget to send.
            sent_by: User ID who triggered the send.
            send_method: How it was sent ("manual" for printed/handed,
                "email" / "whatsapp" for a gateway send on that channel).
                Another send of the same sent version records delivery
                history and publishes ``budget.sent`` without a transition.
            recipient_email: Email address if sent by email.
        """
        if send_method not in ("manual", "email", "whatsapp"):
            raise BudgetWorkflowError(f"Invalid send_method '{send_method}'")
        await BudgetWorkflowService._lock_status(db, budget)
        if budget.status != "sent" and not BudgetWorkflowService.can_transition(
            budget.status, "sent"
        ):
            raise BudgetWorkflowError(f"Cannot send budget from status '{budget.status}'")

        # Check budget has items
        if not budget.items:
            raise BudgetWorkflowError("Cannot send empty budget")

        # Resolve how the patient proves who they are on the public link
        # (ADR 0006). A code reception already set and shared stays valid.
        if budget.public_auth_secret_hash is None:
            budget.public_auth_method = await BudgetWorkflowService.resolve_public_auth_method(
                db, budget.clinic_id, budget.patient_id
            )

        if budget.status != "sent":
            previous_status = budget.status
            budget.status = "sent"

            # Add history
            await BudgetHistoryService.add_entry(
                db,
                clinic_id=budget.clinic_id,
                budget_id=budget.id,
                action="status_changed",
                changed_by=sent_by,
                previous_state={"status": previous_status},
                new_state={"status": "sent"},
            )

        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="sent",
            changed_by=sent_by,
            new_state={
                "sent_at": datetime.now(UTC).isoformat(),
                "send_method": send_method,
                "recipient_email": recipient_email,
            },
        )

        await db.flush()

        # Publish event for notifications + timeline modules
        await event_bus.publish(
            EventType.BUDGET_SENT,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "budget_number": budget.budget_number,
                "total": str(budget.total) if budget.total is not None else None,
                "send_method": send_method,
                "recipient_email": recipient_email,
                "custom_message": custom_message,
                "sent_by": str(sent_by) if sent_by else None,
            },
            db=db,
        )

        return budget

    @staticmethod
    async def accept_budget(
        db: AsyncSession,
        budget: Budget,
        signature_data: dict,
        accepted_by: UUID | None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        accepted_via: str = "manual",
    ) -> Budget:
        """Accept budget with signature.

        Args:
            accepted_by: the staff user who recorded the acceptance, or
                ``None`` when no user acted (the patient accepted on the
                public link). ``None`` publishes ``accepted_by: null`` so
                activity_journal records no actor; the budget history,
                whose ``changed_by`` is required, falls back to the
                budget's creator as ``reject_budget`` does (#1420).
            accepted_via: ``remote_link`` | ``in_clinic`` | ``manual``.
                Persisted on ``Budget.accepted_via`` so reception can
                see how each acceptance was captured without joining
                signatures.
        """
        await BudgetWorkflowService._lock_status(db, budget)
        if not BudgetWorkflowService.can_transition(budget.status, "accepted"):
            raise BudgetWorkflowError(f"Cannot accept budget from status '{budget.status}'")

        # Check budget has items
        if not budget.items:
            raise BudgetWorkflowError("Cannot accept empty budget")

        previous_status = budget.status
        budget.status = "accepted"
        budget.accepted_via = accepted_via

        # Create signature record
        signature = BudgetSignature(
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            signature_type="full_acceptance",
            signed_items=[str(item.id) for item in budget.items],
            signed_by_name=signature_data["signed_by_name"],
            signed_by_email=signature_data.get("signed_by_email"),
            relationship_to_patient=signature_data.get("relationship_to_patient", "patient"),
            signature_method=signature_data.get("signature_method", "click_accept"),
            signature_data=signature_data.get("signature_data"),
            ip_address=ip_address,
            user_agent=user_agent,
            signed_at=datetime.now(UTC),
        )
        db.add(signature)

        # Add history
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="status_changed",
            changed_by=accepted_by or budget.created_by,
            previous_state={"status": previous_status},
            new_state={"status": "accepted"},
        )

        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="signed",
            changed_by=accepted_by or budget.created_by,
            new_state={
                "signature_type": "full_acceptance",
                "signed_by": signature_data["signed_by_name"],
            },
        )

        await db.flush()

        # Store the fingerprint of the PDF rendered at acceptance. Downloads
        # are rendered separately. Rendering failures must not block acceptance.
        try:
            from .pdf import BudgetPDFService

            clinic = await db.get(Clinic, budget.clinic_id)
            if clinic is not None:
                clinic_settings = (
                    clinic.settings if isinstance(clinic.settings, dict) else {}
                ) or {}
                locale = str(clinic_settings.get("communication_language") or "es")
                hydrated = await BudgetService.get_budget(db, budget.clinic_id, budget.id)
                if hydrated is not None:
                    pdf_bytes = await BudgetPDFService.generate_pdf(
                        hydrated,
                        clinic,
                        is_preview=False,
                        locale=locale,
                        signature=signature,
                    )
                    signature.document_hash = BudgetPDFService.generate_pdf_hash(pdf_bytes)
                    await db.flush()
        except Exception as exc:
            logger.warning(
                "Could not compute document_hash for budget %s: %s",
                budget.id,
                exc,
            )

        plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
        # Per-line snapshot so subscribers (treatment_plan) can reprice
        # what the patient actually agreed to pay without reading budget
        # rows: net_amount is ex-tax, after line discount + prorated
        # global discount (see pricing.allocate_global_discount).
        shares = allocate_global_discount(
            budget.global_discount_type, budget.global_discount_value, budget.items
        )
        items_snapshot = [
            {
                "budget_item_id": str(item.id),
                "treatment_id": str(item.treatment_id) if item.treatment_id else None,
                "catalog_item_id": str(item.catalog_item_id),
                "quantity": item.quantity,
                "net_amount": str(net_line_amount(item, share)),
            }
            for item, share in zip(budget.items, shares, strict=True)
        ]
        await event_bus.publish(
            EventType.BUDGET_ACCEPTED,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "budget_number": budget.budget_number,
                "total": str(budget.total) if budget.total is not None else None,
                "accepted_by": str(accepted_by) if accepted_by else None,
                "accepted_via": accepted_via,
                "plan_id": str(plan_id) if plan_id else None,
                "items": items_snapshot,
                "occurred_at": datetime.now(UTC).isoformat(),
            },
            db=db,
        )

        return budget

    @staticmethod
    async def reject_budget(
        db: AsyncSession,
        budget: Budget,
        rejected_by: UUID | None = None,
        reason: str | None = None,
        note: str | None = None,
        signature_data: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Budget:
        """Reject a budget.

        Persists the rejection reason in ``Budget.rejection_reason`` and
        ``Budget.rejection_note`` (in addition to the history entry) so
        analytics queries do not need to parse history JSON. Publishes
        ``budget.rejected`` so the treatment_plan module can close the
        companion plan with ``closure_reason='rejected_by_patient'``.
        """
        await BudgetWorkflowService._lock_status(db, budget)
        if not BudgetWorkflowService.can_transition(budget.status, "rejected"):
            raise BudgetWorkflowError(f"Cannot reject budget from status '{budget.status}'")

        previous_status = budget.status
        budget.status = "rejected"
        if reason is not None:
            budget.rejection_reason = reason
        if note is not None:
            budget.rejection_note = note

        # Create signature record if provided
        if signature_data:
            signature = BudgetSignature(
                clinic_id=budget.clinic_id,
                budget_id=budget.id,
                signature_type="rejection",
                signed_by_name=signature_data["signed_by_name"],
                signed_by_email=signature_data.get("signed_by_email"),
                relationship_to_patient=signature_data.get("relationship_to_patient", "patient"),
                signature_method=signature_data.get("signature_method", "click_accept"),
                signature_data=signature_data.get("signature_data"),
                ip_address=ip_address,
                user_agent=user_agent,
                signed_at=datetime.now(UTC),
            )
            db.add(signature)

        # Add history
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="status_changed",
            changed_by=rejected_by or budget.created_by,
            previous_state={"status": previous_status},
            new_state={"status": "rejected", "reason": reason, "note": note},
        )

        await db.flush()

        plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
        await event_bus.publish(
            EventType.BUDGET_REJECTED,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "budget_number": budget.budget_number,
                "plan_id": str(plan_id) if plan_id else None,
                "rejection_reason": reason,
                "rejection_note": note,
                # Null on a public-link reject: the patient acted.
                "rejected_by": str(rejected_by) if rejected_by else None,
                "occurred_at": datetime.now(UTC).isoformat(),
            },
            db=db,
        )

        return budget

    @staticmethod
    async def cancel_budget(
        db: AsyncSession,
        budget: Budget,
        cancelled_by: UUID,
        reason: str | None = None,
        publish_event: bool = True,
    ) -> Budget:
        """Cancel a budget.

        Publishes ``budget.cancelled`` so the companion pending plan can
        reopen to ``draft`` (issue #162). ``publish_event=False`` is for
        callers that already own the plan transition — namely
        ``TreatmentPlanService.reopen()``, which cancels the budget from
        inside its own transaction: the echoed event would send the plan
        back through a reopen it is already performing.
        """
        await BudgetWorkflowService._lock_status(db, budget)
        if not BudgetWorkflowService.can_transition(budget.status, "cancelled"):
            raise BudgetWorkflowError(f"Cannot cancel budget from status '{budget.status}'")

        previous_status = budget.status
        budget.status = "cancelled"

        # Add history
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="status_changed",
            changed_by=cancelled_by,
            previous_state={"status": previous_status},
            new_state={"status": "cancelled", "reason": reason},
        )

        await db.flush()

        if publish_event:
            plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
            await event_bus.publish(
                EventType.BUDGET_CANCELLED,
                {
                    "clinic_id": str(budget.clinic_id),
                    "budget_id": str(budget.id),
                    "patient_id": str(budget.patient_id),
                    "budget_number": budget.budget_number,
                    "plan_id": str(plan_id) if plan_id else None,
                    "reason": reason,
                    "cancelled_by": str(cancelled_by),
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
                db=db,
            )

        return budget

    @staticmethod
    async def check_expired_budgets(
        db: AsyncSession,
        clinic_id: UUID,
    ) -> list[Budget]:
        """Check for and mark expired budgets.

        Should be called periodically (e.g., daily cron job).
        Draft and sent budgets can expire (accepted budgets don't expire).
        Publishes ``budget.expired`` for each expired budget so the
        treatment_plan module can keep its pending plans visible with a
        "presupuesto caducado" badge until the auto-close cron kicks in.
        """
        today = await clinic_today_for(db, clinic_id)

        # Find draft or sent budgets past their valid_until date
        result = await db.execute(
            select(Budget).where(
                Budget.clinic_id == clinic_id,
                Budget.status.in_(["draft", "sent"]),
                Budget.valid_until.isnot(None),
                Budget.valid_until < today,
                Budget.deleted_at.is_(None),
            )
        )

        expired_budgets = list(result.scalars().all())

        for budget in expired_budgets:
            previous_status = budget.status
            budget.status = "expired"

            # Add history (use creator as fallback)
            await BudgetHistoryService.add_entry(
                db,
                clinic_id=budget.clinic_id,
                budget_id=budget.id,
                action="status_changed",
                changed_by=budget.created_by,
                previous_state={"status": previous_status},
                new_state={"status": "expired", "expired_at": today.isoformat()},
                notes="Automatically expired due to validity period",
            )

        await db.flush()

        # Publish events for subscribers (treatment_plan, patient_timeline).
        for budget in expired_budgets:
            plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
            days_overdue = (today - budget.valid_until).days if budget.valid_until else None
            await event_bus.publish(
                EventType.BUDGET_EXPIRED,
                {
                    "clinic_id": str(budget.clinic_id),
                    "budget_id": str(budget.id),
                    "patient_id": str(budget.patient_id),
                    "budget_number": budget.budget_number,
                    "plan_id": str(plan_id) if plan_id else None,
                    "valid_until": budget.valid_until.isoformat() if budget.valid_until else None,
                    "days_overdue": days_overdue,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
                db=db,
            )

        return expired_budgets

    # ---------------------------------------------------------------------
    # Renegotiation, public-link helpers and resend
    # ---------------------------------------------------------------------

    @staticmethod
    async def _lookup_plan(db: AsyncSession, budget: Budget):
        """Plan (id, plan_number, title, status) referencing ``budget``, or None."""
        from .service import lookup_linked_plan

        return await lookup_linked_plan(db, budget.clinic_id, budget.id)

    @staticmethod
    async def _lookup_plan_id(db: AsyncSession, budget: Budget) -> UUID | None:
        """Reverse-lookup the id of the plan that references a budget."""
        row = await BudgetWorkflowService._lookup_plan(db, budget)
        return row.id if row else None

    @staticmethod
    async def cancel_for_renegotiation(
        db: AsyncSession,
        budget: Budget,
        cancelled_by: UUID,
    ) -> Budget:
        """Cancel a sent budget so reception can renegotiate.

        Publishes ``budget.renegotiated`` carrying ``plan_id`` so the
        treatment_plan handler can reopen the companion plan back to
        ``draft``. The reopen is event-driven specifically because
        ``treatment_plan`` is not in budget's ``manifest.depends`` —
        the reverse direction is correctly the bus.
        """
        await BudgetWorkflowService._lock_status(db, budget)
        if not BudgetWorkflowService.can_transition(budget.status, "cancelled"):
            raise BudgetWorkflowError(f"Cannot renegotiate budget in status '{budget.status}'")

        previous_status = budget.status
        budget.status = "cancelled"

        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="status_changed",
            changed_by=cancelled_by,
            previous_state={"status": previous_status},
            new_state={"status": "cancelled", "reason": "renegotiation"},
        )
        await db.flush()

        plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
        await event_bus.publish(
            EventType.BUDGET_RENEGOTIATED,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "plan_id": str(plan_id) if plan_id else None,
                "version": budget.version,
                "cancelled_at": datetime.now(UTC).isoformat(),
                "cancelled_by": str(cancelled_by),
            },
            db=db,
        )
        return budget

    @staticmethod
    async def mark_viewed(
        db: AsyncSession,
        budget: Budget,
        ip_hash: str | None = None,
    ) -> Budget:
        """Idempotently record the first time the patient opened the
        public link. Publishes ``budget.viewed`` only on the first call.
        """
        if budget.viewed_at is not None:
            return budget
        budget.viewed_at = datetime.now(UTC)
        await db.flush()
        plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
        await event_bus.publish(
            EventType.BUDGET_VIEWED,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "plan_id": str(plan_id) if plan_id else None,
                "viewed_at": budget.viewed_at.isoformat(),
                "ip_hash": ip_hash,
            },
        )
        return budget

    @staticmethod
    async def send_reminder(
        db: AsyncSession,
        budget: Budget,
        milestone_days: int,
        automatic: bool = False,
    ) -> Budget:
        """Stamp a reminder dispatch and publish ``budget.reminder_sent``.

        ``automatic`` marks the cron's 7d / 14d milestones; the
        notifications handler queues those at most once per budget and
        milestone. Manual reminders are never deduplicated.

        Does not put anything on the wire itself — the notifications
        module subscribes to the event and queues the message through
        the gateway (transactional, so ``db=db`` is offered to the
        subscriber; the outbox tick owns the network I/O).
        """
        budget.last_reminder_sent_at = datetime.now(UTC)
        await db.flush()
        plan_id = await BudgetWorkflowService._lookup_plan_id(db, budget)
        await event_bus.publish(
            EventType.BUDGET_REMINDER_SENT,
            {
                "clinic_id": str(budget.clinic_id),
                "budget_id": str(budget.id),
                "patient_id": str(budget.patient_id),
                "plan_id": str(plan_id) if plan_id else None,
                "budget_number": budget.budget_number,
                "milestone_days": milestone_days,
                "automatic": automatic,
                "sent_at": budget.last_reminder_sent_at.isoformat(),
            },
            db=db,
        )
        return budget

    @staticmethod
    async def set_public_code(
        db: AsyncSession,
        budget: Budget,
        code: str,
    ) -> Budget:
        """Configure the manual code for a budget whose patient has no
        phone or DOB on file. The code is hashed (bcrypt) so the
        plaintext never lives at rest. Reception is expected to share
        the code with the patient verbally.
        """
        if not (4 <= len(code) <= 6) or not code.isdigit():
            raise BudgetWorkflowError("Manual code must be 4-6 numeric digits")
        budget.public_auth_method = "manual_code"
        budget.public_auth_secret_hash = _hash_password(code)
        await db.flush()
        return budget

    @staticmethod
    async def unlock_public(
        db: AsyncSession,
        budget: Budget,
    ) -> Budget:
        """Clear ``public_locked_at`` so the existing token works again.

        Also drops the budget's *failed* access rows: the lockout counts
        retained failures, so without this the next wrong guess would
        re-lock instantly and the recovery would be one-shot. Success
        rows (views, downloads, decisions) stay for audit. The staff
        endpoint records the unlock itself in ``BudgetHistory``.
        """
        budget.public_locked_at = None
        await db.execute(
            delete(BudgetAccessLog).where(
                BudgetAccessLog.budget_id == budget.id,
                BudgetAccessLog.success.is_(False),
            )
        )
        await db.flush()
        return budget

    @staticmethod
    async def resolve_public_auth_method(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        clinic_settings: dict | None = None,
    ) -> str:
        """Determine the auth method for a new public link based on the
        patient record and the clinic toggle.

        Cascade (see ADR 0006):

        1. Clinic opt-out (``budget_public_auth_disabled=true``) → ``none``.
        2. Patient phone has ≥4 digits → ``phone_last4``.
        3. Patient has ``date_of_birth`` → ``dob``.
        4. Otherwise → ``manual_code`` (caller must call
           ``set_public_code`` before sending the budget).
        """
        settings = (
            clinic_settings
            if clinic_settings is not None
            else (await _resolve_clinic_settings(db, clinic_id))
        )
        if settings.get("budget_public_auth_disabled"):
            return "none"

        # Patient lookup via ORM — patients is in budget.depends.
        from app.modules.patients.models import Patient

        patient = await db.get(Patient, patient_id)
        if patient is None:
            return "manual_code"
        digits = "".join(ch for ch in (patient.phone or "") if ch.isdigit())
        if len(digits) >= 4:
            return "phone_last4"
        if patient.date_of_birth is not None:
            return "dob"
        return "manual_code"

    @staticmethod
    async def verify_public_access(
        db: AsyncSession,
        budget: Budget,
        method: str,
        value: str,
        ip_hash: str,
    ) -> tuple[bool, str | None]:
        """Validate a verification attempt for the public link.

        Returns ``(ok, error_code)``. Error codes:

        - ``locked``  — token is permanently locked (``public_locked_at`` set).
        - ``expired`` — budget past ``valid_until``.
        - ``rate_limited`` — too many attempts in the rolling window.
        - ``method_mismatch`` — caller used the wrong method.
        - ``invalid`` — wrong value.

        On the 10th retained failed attempt the function sets
        ``public_locked_at`` and returns ``(False, "locked")``.
        """
        if budget.public_locked_at is not None:
            return False, "locked"
        if budget.valid_until is not None and budget.valid_until < await clinic_today_for(
            db, budget.clinic_id
        ):
            return False, "expired"
        if method != budget.public_auth_method:
            return False, "method_mismatch"

        # Rate limit: failures in the rolling window.
        now = datetime.now(UTC)
        window_start = now - PUBLIC_AUTH_FAIL_WINDOW
        recent_fail_count = (
            await db.execute(
                select(func.count(BudgetAccessLog.id)).where(
                    BudgetAccessLog.budget_id == budget.id,
                    BudgetAccessLog.attempted_at >= window_start,
                    BudgetAccessLog.success.is_(False),
                )
            )
        ).scalar() or 0
        if recent_fail_count >= PUBLIC_AUTH_FAIL_LIMIT_WINDOW:
            return False, "rate_limited"

        ok = await BudgetWorkflowService._compare_method_value(db, budget, method, value)

        # Log the attempt regardless of outcome.
        db.add(
            BudgetAccessLog(
                budget_id=budget.id,
                ip_hash=ip_hash,
                success=ok,
                method_attempted=method,
            )
        )
        await db.flush()

        if not ok:
            # The permanent lockout stays budget-wide on purpose: the token
            # URL is a secret only the patient holds, so for health data a
            # staff-recoverable lock beats a weaker brute-force bound (#531).
            total_fail_count = (
                await db.execute(
                    select(func.count(BudgetAccessLog.id)).where(
                        BudgetAccessLog.budget_id == budget.id,
                        BudgetAccessLog.success.is_(False),
                    )
                )
            ).scalar() or 0
            if total_fail_count >= PUBLIC_AUTH_TOTAL_FAIL_LOCKOUT:
                budget.public_locked_at = now
                await db.flush()
                return False, "locked"
            return False, "invalid"
        return True, None

    @staticmethod
    async def _compare_method_value(
        db: AsyncSession,
        budget: Budget,
        method: str,
        value: str,
    ) -> bool:
        """Constant-time-ish comparison of the verification value
        against the patient record / hashed code.
        """
        if method == "none":
            return True
        if method == "manual_code":
            return _verify_password(value, budget.public_auth_secret_hash or "")

        from app.modules.patients.models import Patient

        patient = await db.get(Patient, budget.patient_id)
        if patient is None:
            return False
        if method == "phone_last4":
            digits = "".join(ch for ch in (patient.phone or "") if ch.isdigit())
            if len(digits) < 4:
                return False
            value_digits = "".join(ch for ch in value if ch.isdigit())
            return secrets.compare_digest(digits[-4:], value_digits)
        if method == "dob":
            if patient.date_of_birth is None:
                return False
            return secrets.compare_digest(patient.date_of_birth.isoformat(), value.strip())
        return False

    @staticmethod
    async def clone_to_new_draft(
        db: AsyncSession,
        budget: Budget,
        cloned_by: UUID,
    ) -> Budget:
        """Clone a finished (rejected/expired/cancelled) budget to a new
        draft. Used by reception to "Resend" a budget.

        The new draft inherits the line items and plan snapshots; its
        validity window restarts today (``fresh_valid_until``). It gets a
        fresh ``public_token`` and re-resolves the ``public_auth_method``
        against the current Patient record.
        """
        from .service import BudgetItemService, BudgetService

        # Refresh the plan-status snapshot from the live plan (the one
        # copied from a terminal budget is stale by definition).
        plan_ref = await BudgetWorkflowService._lookup_plan(db, budget)

        new_budget = Budget(
            clinic_id=budget.clinic_id,
            patient_id=budget.patient_id,
            budget_number=budget.budget_number,
            version=await BudgetService.next_version(db, budget.clinic_id, budget.budget_number),
            parent_budget_id=budget.id,
            status="draft",
            valid_from=await clinic_today_for(db, budget.clinic_id),
            valid_until=await fresh_valid_until(db, budget),
            created_by=cloned_by,
            assigned_professional_id=budget.assigned_professional_id,
            global_discount_type=budget.global_discount_type,
            global_discount_value=budget.global_discount_value,
            plan_number_snapshot=budget.plan_number_snapshot,
            plan_status_snapshot=plan_ref.status if plan_ref else budget.plan_status_snapshot,
        )
        # Resolve public auth method against current patient record.
        new_budget.public_auth_method = await BudgetWorkflowService.resolve_public_auth_method(
            db, budget.clinic_id, budget.patient_id
        )
        db.add(new_budget)
        await db.flush()

        # Clone items (snapshot of catalog/treatment refs).
        for item in budget.items:
            await BudgetItemService.create_item(
                db,
                budget.clinic_id,
                new_budget.id,
                {
                    "catalog_item_id": item.catalog_item_id,
                    "quantity": item.quantity,
                    "treatment_id": item.treatment_id,
                    "tooth_number": item.tooth_number,
                    "surfaces": item.surfaces,
                    "unit_price": item.unit_price,
                    "discount_type": item.discount_type,
                    "discount_value": item.discount_value,
                    "vat_type_id": item.vat_type_id,
                    "vat_rate": item.vat_rate,
                    "display_order": item.display_order,
                    "notes": item.notes,
                },
            )
        await BudgetService._recalculate_totals(db, new_budget)

        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=new_budget.id,
            action="created",
            changed_by=cloned_by,
            previous_state={"parent_budget_id": str(budget.id)},
            new_state={"status": "draft", "version": new_budget.version},
            notes="Cloned from budget for resend",
        )
        await db.flush()
        return new_budget
