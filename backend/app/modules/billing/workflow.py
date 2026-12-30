"""Invoice workflow service - state machine and status transitions."""

from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import EventType, event_bus

from .hooks import BillingHookRegistry
from .models import Invoice, InvoiceItem

# Valid status transitions
VALID_TRANSITIONS: dict[str, list[str]] = {
    "draft": ["issued", "voided"],
    "issued": ["paid", "partial", "cancelled"],
    "partial": ["paid", "cancelled"],
    "paid": [],  # Terminal (can emit credit note)
    "cancelled": [],  # Terminal
    "voided": [],  # Terminal
}


def clinic_national_id_is_tax_id(clinic) -> bool:  # noqa: ANN001 - core Clinic
    """The clinic's country hook decides; without one a DNI/NIE counts."""
    hook = BillingHookRegistry.get_for_clinic(clinic) if clinic else None
    return hook.national_id_is_tax_id if hook else True


def patient_billing_snapshot(patient, *, national_id_is_tax_id: bool = True) -> dict:  # noqa: ANN001 - patients.Patient
    """The billing columns ``issue_invoice`` freezes from the patient.

    Drafts store no billing data; the draft PDF renders this same dict so
    the copy a patient checks matches what issuing will print (#1103).
    ``national_id_is_tax_id`` comes from the clinic's country hook: False
    copies only the explicit billing tax ID, never the national ID (#1684).
    """
    tax_id = patient.effective_billing_tax_id if national_id_is_tax_id else patient.billing_tax_id
    return {
        "billing_name": patient.effective_billing_name,
        "billing_tax_id": tax_id or None,
        # Same fallback as name / tax id / email: a patient who pays for
        # themselves keeps one address, not a copy in "billing data" (#1622).
        "billing_address": patient.billing_address or patient.address,
        "billing_email": patient.billing_email or patient.email,
    }


def _credited_discount(original: InvoiceItem, quantity: int) -> Decimal | None:
    """The discount a credit note of ``quantity`` units carries (#1013).

    An absolute discount covers the whole line, so a partial note takes its
    share, rounded up so the notes of one line never add up past the invoice.
    """
    value = original.discount_value
    if not value or original.discount_type == "percentage" or quantity == original.quantity:
        return value
    share = min(value, original.line_subtotal) * quantity / original.quantity
    return share.quantize(Decimal("0.01"), rounding=ROUND_CEILING)


class InvoiceWorkflowError(Exception):
    """Exception for workflow validation errors."""

    pass


class InvoiceWorkflowService:
    """Service for invoice status transitions and workflow operations."""

    @staticmethod
    def can_transition(current_status: str, new_status: str) -> bool:
        """Check if a status transition is valid."""
        allowed = VALID_TRANSITIONS.get(current_status, [])
        return new_status in allowed

    @staticmethod
    def can_edit(invoice: Invoice) -> bool:
        """Check if invoice can be edited."""
        return not invoice.is_historical and invoice.status == "draft"

    @staticmethod
    def can_issue(invoice: Invoice) -> bool:
        """Check if invoice can be issued."""
        return InvoiceWorkflowService.can_edit(invoice) and len(invoice.items) > 0

    @staticmethod
    def can_record_payment(invoice: Invoice) -> bool:
        """Check if payment can be recorded for invoice."""
        return not invoice.is_historical and invoice.status in ["issued", "partial"]

    @staticmethod
    def can_void(invoice: Invoice) -> bool:
        """Check if invoice can be voided (before issue)."""
        return not invoice.is_historical and invoice.status == "draft"

    @staticmethod
    def can_create_credit_note(invoice: Invoice) -> bool:
        """Check if credit note can be created for invoice.

        Credit notes cannot be created for:
        - Invoices that are not issued/partial/paid
        - Invoices that are already credit notes (rectificativas)
        """
        if invoice.is_historical or invoice.credit_note_for_id is not None:
            return False
        return invoice.status in ["issued", "partial", "paid"]

    @staticmethod
    async def assert_within_creditable(db: AsyncSession, credit_note: Invoice) -> None:
        """Refuse a credit note that would credit more than its invoice's total.

        Counts every other live credit note of the same invoice, drafts
        included, so two drafts cannot each take the whole amount. The
        original invoice row is locked first, so concurrent credit notes on
        one invoice are checked one after the other.
        """
        original_total = (
            await db.execute(
                select(Invoice.total)
                .where(
                    Invoice.id == credit_note.credit_note_for_id,
                    Invoice.clinic_id == credit_note.clinic_id,
                )
                .with_for_update()
            )
        ).scalar_one()
        # Credit note totals are negative.
        already_credited = -(
            await db.execute(
                select(func.coalesce(func.sum(Invoice.total), 0)).where(
                    Invoice.credit_note_for_id == credit_note.credit_note_for_id,
                    Invoice.id != credit_note.id,
                    Invoice.status.notin_(("voided", "cancelled")),
                    Invoice.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        remaining = original_total - already_credited
        # The fresh note's total is unrounded in memory, the stored ones are
        # cents (Postgres rounds half away from zero): compare in cents (#1013).
        crediting = (-credit_note.total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if crediting > remaining:
            raise InvoiceWorkflowError(
                f"Credit note of {crediting} exceeds the amount still creditable "
                f"on this invoice ({remaining}); other credit notes, drafts included, "
                f"already cover {already_credited}"
            )

    @staticmethod
    async def snapshot_billing_party(db: AsyncSession, invoice: Invoice) -> None:
        """Copy the patient's billing data to a draft (drafts don't store it).

        No-op once copied. The issue route calls it before the country hook,
        which decides on the recipient's tax ID.
        """
        if invoice.billing_name is not None:
            return
        from sqlalchemy import select

        from app.modules.patients.models import Patient

        result = await db.execute(
            select(Patient).where(
                Patient.id == invoice.patient_id, Patient.clinic_id == invoice.clinic_id
            )
        )
        patient = result.scalar_one_or_none()
        if not patient:
            raise InvoiceWorkflowError("Patient not found")
        snapshot = patient_billing_snapshot(
            patient, national_id_is_tax_id=clinic_national_id_is_tax_id(invoice.clinic)
        )
        for field, value in snapshot.items():
            setattr(invoice, field, value)

    @staticmethod
    async def _release_credit_payments(
        db: AsyncSession, credit: Invoice, original: Invoice, actor_id: UUID
    ) -> None:
        """Release unrefunded links LIFO, retaining every unrelated allocation."""
        from sqlalchemy.orm import selectinload

        from app.modules.payments.models import Payment, Refund
        from app.modules.payments.workflow import reallocate_payment

        from .models import InvoicePayment

        remaining = abs(credit.total)
        links = (
            (
                await db.execute(
                    select(InvoicePayment)
                    .where(
                        InvoicePayment.clinic_id == credit.clinic_id,
                        InvoicePayment.invoice_id == original.id,
                    )
                    .order_by(InvoicePayment.created_at.desc(), InvoicePayment.id.desc())
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        for link in links:
            if remaining <= 0:
                break
            payment = await db.scalar(
                select(Payment)
                .where(Payment.id == link.payment_id, Payment.clinic_id == credit.clinic_id)
                .options(selectinload(Payment.allocations))
                .with_for_update()
            )
            if payment is None:
                continue
            await db.refresh(payment, ["allocations"])
            refunded = await db.scalar(
                select(func.count(Refund.id)).where(
                    Refund.clinic_id == credit.clinic_id, Refund.payment_id == payment.id
                )
            )
            if refunded:
                continue
            take = min(remaining, link.amount)
            if take == link.amount:
                await db.delete(link)
            else:
                link.amount -= take
            await db.flush()
            if original.budget_id:
                assigned = sum(
                    (a.amount for a in payment.allocations if a.budget_id == original.budget_id),
                    Decimal("0"),
                )
                linked = await db.scalar(
                    select(func.coalesce(func.sum(InvoicePayment.amount), Decimal("0")))
                    .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
                    .where(
                        InvoicePayment.clinic_id == credit.clinic_id,
                        Invoice.clinic_id == credit.clinic_id,
                        InvoicePayment.payment_id == payment.id,
                        Invoice.budget_id == original.budget_id,
                    )
                )
                move = min(take, max(Decimal("0"), assigned - linked))
                if move:
                    left = move
                    specs = []
                    for allocation in payment.allocations:
                        amount = allocation.amount
                        if allocation.budget_id == original.budget_id:
                            reduction = min(left, amount)
                            amount -= reduction
                            left -= reduction
                        if amount:
                            specs.append(
                                {
                                    "target_type": allocation.target_type,
                                    "target_id": allocation.budget_id,
                                    "amount": amount,
                                }
                            )
                    specs.append({"target_type": "on_account", "amount": move})
                    await reallocate_payment(
                        db,
                        clinic_id=credit.clinic_id,
                        payment=payment,
                        new_allocations=specs,
                        changed_by=actor_id,
                        reason="credit note issued",
                        preserve_closed_allocations=True,
                    )
            remaining -= take
        await InvoiceWorkflowService.recalc_invoice_status(db, original, actor_id=actor_id)

    @staticmethod
    async def issue_invoice(
        db: AsyncSession,
        invoice: Invoice,
        issued_by: UUID,
        issue_date: date | None = None,
        hook_callback=None,
        today: date | None = None,
        *,
        apply_on_account: bool = False,
        on_account_amount: Decimal | None = None,
        payment_disposition: str = "leave",
    ) -> Invoice:
        """Issue an invoice or credit note (transition from draft to issued).

        For regular invoices:
            - Status becomes "issued", "partial" or "paid" depending on the payments applied.

        For credit notes (rectificativas):
            - Status changes to "issued"
            - balance_due is NEGATIVE (represents credit in patient's favor)
            - Original invoice status is NOT changed (both documents coexist)
            - Country-specific hooks can modify original invoice if needed

        Args:
            db: Database session
            invoice: Invoice or credit note to issue
            issued_by: User ID issuing the invoice
            issue_date: Issue date (defaults to ``today``)
            hook_callback: Optional compliance hook callback for regular invoices.
                          For credit notes, use on_credit_note_issued hook instead.
            today: The clinic's calendar date (``clinic_today``). Used for the
                default issue date and the year in the number, so the two
                always agree. Defaults to the server's date.
            apply_on_account: Whether the caller opted into applying payments on account.
            on_account_amount: Optional maximum net amount approved by the caller.

        Returns:
            Updated invoice with its post-issue status

        Raises:
            InvoiceWorkflowError: If transition is not valid

        See Also:
            create_credit_note: For creating credit notes in draft status
            hooks.BillingComplianceHook.on_credit_note_issued: For country-specific behavior
        """
        if invoice.is_historical:
            raise InvoiceWorkflowError("Historical invoices cannot be issued")
        if not InvoiceWorkflowService.can_issue(invoice):
            if invoice.status != "draft":
                raise InvoiceWorkflowError(f"Cannot issue invoice from status '{invoice.status}'")
            if not invoice.items:
                raise InvoiceWorkflowError("Cannot issue empty invoice")

        await InvoiceWorkflowService.snapshot_billing_party(db, invoice)

        # Validate billing data completeness.
        #
        # ``billing_tax_id`` is required by default for plain invoicing, but
        # delegated to the country compliance hook when one is registered
        # for the clinic — Spanish Verifactu, for example, accepts F2
        # simplified invoices without recipient NIF up to 400 €. The hook
        # already ran ``validate_before_issue`` upstream, so when a hook
        # is in charge we trust its decision and skip the strict default.
        billing_errors = []
        if not invoice.billing_name:
            billing_errors.append("billing_name is required")
        if not invoice.billing_tax_id:
            clinic = invoice.clinic
            hook = BillingHookRegistry.get_for_clinic(clinic) if clinic else None
            if hook is None:
                billing_errors.append("billing_tax_id is required (update patient billing info)")
        if billing_errors:
            raise InvoiceWorkflowError(
                f"Cannot issue invoice: incomplete billing data. {', '.join(billing_errors)}"
            )

        if invoice.credit_note_for_id is not None:
            await InvoiceWorkflowService.assert_within_creditable(db, invoice)

        # Assign invoice number if not already assigned (drafts don't have numbers)
        if invoice.invoice_number is None:
            from .service import InvoiceNumberService, InvoiceSeriesService

            # Determine series to use
            series_id = invoice.series_id
            if not series_id:
                # Get default series based on invoice type
                series_type = "credit_note" if invoice.credit_note_for_id else "invoice"
                series = await InvoiceSeriesService.get_default_series(
                    db, invoice.clinic_id, series_type
                )
                if not series:
                    raise InvoiceWorkflowError(f"No default {series_type} series configured")
                series_id = series.id

            # Generate number
            (
                invoice_number,
                sequential_number,
                fiscal_year,
            ) = await InvoiceNumberService.generate_number(
                db, invoice.clinic_id, series_id, today=today
            )
            invoice.invoice_number = invoice_number
            invoice.sequential_number = sequential_number
            invoice.fiscal_year = fiscal_year
            invoice.series_id = series_id

        previous_status = invoice.status
        invoice.status = "issued"
        invoice.issue_date = issue_date or today or date.today()
        invoice.issued_by = issued_by

        # Calculate due date if not set
        if not invoice.due_date:
            from datetime import timedelta

            invoice.due_date = invoice.issue_date + timedelta(days=invoice.payment_term_days)

        # ``total_paid`` and ``balance_due`` are computed on read from
        # ``invoice_payments`` (see ``compute_paid_summary``). No state to
        # initialize here.

        # Execute compliance hook if provided
        if hook_callback:
            compliance_data = await hook_callback(invoice, db)
            if compliance_data:
                invoice.compliance_data = invoice.compliance_data or {}
                invoice.compliance_data.update(compliance_data)

        # Add history
        from .service import InvoiceHistoryService, InvoicePaymentService

        issued_state = {
            "status": "issued",
            "issue_date": invoice.issue_date.isoformat(),
            "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        }
        issue_history = await InvoiceHistoryService.add_entry(
            db,
            clinic_id=invoice.clinic_id,
            invoice_id=invoice.id,
            action="issued",
            changed_by=issued_by,
            previous_state={"status": previous_status},
            new_state=issued_state,
        )

        # =======================================================================
        # Credit Note (Rectificativa) Special Logic
        # =======================================================================
        #
        # When issuing a credit note, the following applies:
        #
        # 1. ORIGINAL INVOICE: Does NOT change status.
        #    - Both invoices are valid fiscal documents that coexist.
        #    - The patient's balance is calculated by summing all invoices.
        #    - This is the standard behavior in most countries (Spain, EU, USA, UK).
        #
        # 2. CREDIT NOTE: Stays in "issued" status with NEGATIVE balance.
        #    - total: negative amount (e.g., -100.00)
        #    - total_paid: 0.00 (nothing has been paid yet)
        #    - balance_due: negative (e.g., -100.00) = credit in patient's favor
        #
        # 3. BALANCE CALCULATION:
        #    - Patient balance = sum of all invoice balance_due values
        #    - Positive = patient owes money
        #    - Negative = clinic owes patient (refund or credit for future)
        #
        # 4. COUNTRY-SPECIFIC BEHAVIOR:
        #    - Some countries (e.g., Mexico, Argentina) may require cancelling
        #      the original invoice. This should be handled by the compliance
        #      hook (on_credit_note_issued) which receives both invoices and
        #      can modify the original invoice's status if required.
        #
        # =======================================================================
        if invoice.credit_note_for_id:
            # Credit note stays in "issued" status. Its negative ``total``
            # already represents the credit in the patient's favour; no
            # cached paid columns exist anymore.

            # Add history to original invoice (informational, no status change)
            from sqlalchemy import select

            result = await db.execute(
                select(Invoice).where(Invoice.id == invoice.credit_note_for_id)
            )
            original_invoice = result.scalar_one_or_none()
            if original_invoice:
                await InvoiceHistoryService.add_entry(
                    db,
                    clinic_id=original_invoice.clinic_id,
                    invoice_id=original_invoice.id,
                    action="credit_note_issued",
                    changed_by=issued_by,
                    previous_state={},
                    new_state={
                        "credit_note_id": str(invoice.id),
                        "credit_note_number": invoice.invoice_number,
                        "credit_note_total": str(invoice.total),
                    },
                    notes="Credit note issued. Original invoice status unchanged.",
                )

                if payment_disposition == "keep_on_account":
                    await InvoiceWorkflowService._release_credit_payments(
                        db, invoice, original_invoice, issued_by
                    )

        await db.flush()

        issued_event: dict = {
            "clinic_id": str(invoice.clinic_id),
            "invoice_id": str(invoice.id),
            "patient_id": str(invoice.patient_id),
            "invoice_number": invoice.invoice_number,
            "total": str(invoice.total) if invoice.total is not None else None,
            "issued_by": str(issued_by),
            "occurred_at": issue_history.changed_at.isoformat(),
        }
        if apply_on_account and invoice.budget_id is None and invoice.credit_note_for_id is None:
            # This transaction already owns the draft. Other transactions
            # cannot apply payments to it until issue commits.
            links, _, _, _, applied_amount = await InvoicePaymentService.apply_on_account(
                db, invoice.clinic_id, invoice.id, issued_by, amount=on_account_amount
            )
            if applied_amount > 0:
                application = {
                    "applied_amount": str(applied_amount),
                    "links": [
                        {"payment_id": str(link.payment_id), "gross_amount": str(link.amount)}
                        for link in links
                    ],
                }
                issue_history.new_state = {
                    **issued_state,
                    "on_account_application": application,
                }
                issued_event["on_account_application"] = application

        await event_bus.publish(EventType.INVOICE_ISSUED, issued_event, db=db)

        # Anticipos already collected on the quote land on this invoice
        # now (issue #178). May flip it straight to ``paid``.
        if invoice.budget_id is not None and invoice.credit_note_for_id is None:
            from .payment_bridge import sweep_budget_into_invoice

            await sweep_budget_into_invoice(db, invoice=invoice, actor_id=issued_by)

        return invoice

    @staticmethod
    async def update_billing_party(
        db: AsyncSession,
        invoice: Invoice,
        *,
        new_name: str | None,
        new_tax_id: str | None,
        new_address: dict | None,
        expected_updated_at: datetime | None,
        changed_by: UUID,
    ) -> Invoice:
        """Edit billing-party fields on an issued invoice with compliance gate.

        Drafts: open editing (no fiscal commitment yet).

        Issued + compliance hook present: only allowed when the hook's
        latest fiscal record reports a correctable state. For Verifactu
        that means ``rejected`` / ``failed_validation`` — AEAT never
        registered the original data, so the spec admits Subsanación
        with corrected data. ``accepted`` invoices require a credit
        note instead and are rejected here.

        On success, triggers the compliance hook's regenerate path so
        the user does not have to re-trigger from the compliance queue.
        """

        if invoice.is_historical:
            raise InvoiceWorkflowError("Historical invoices are read-only")

        if expected_updated_at is not None and invoice.updated_at is not None:
            # Treat both as UTC; the DB stores TIMESTAMPTZ so updated_at
            # is timezone-aware. The frontend echoes whatever was served.
            if abs((invoice.updated_at - expected_updated_at).total_seconds()) > 1:
                raise InvoiceWorkflowError("concurrent edit detected — refresh and try again")

        if invoice.status != "draft":
            hook = BillingHookRegistry.get_for_clinic(invoice.clinic) if invoice.clinic else None
            if hook is None:
                raise InvoiceWorkflowError(
                    f"Cannot edit billing party on invoice with status '{invoice.status}'"
                )
            allowed, reason = await hook.can_edit_billing_party(invoice, db)
            if not allowed:
                raise InvoiceWorkflowError(
                    reason or "Edición no permitida por la normativa de cumplimiento de este país."
                )

        previous = {
            "billing_name": invoice.billing_name,
            "billing_tax_id": invoice.billing_tax_id,
            "billing_address": invoice.billing_address,
        }
        if new_name is not None:
            invoice.billing_name = new_name.strip() or None
        if new_tax_id is not None:
            invoice.billing_tax_id = new_tax_id.strip().upper() or None
        if new_address is not None:
            invoice.billing_address = new_address

        from .service import InvoiceHistoryService

        await InvoiceHistoryService.add_entry(
            db,
            clinic_id=invoice.clinic_id,
            invoice_id=invoice.id,
            action="billing_party_updated",
            changed_by=changed_by,
            previous_state=previous,
            new_state={
                "billing_name": invoice.billing_name,
                "billing_tax_id": invoice.billing_tax_id,
                "billing_address": invoice.billing_address,
            },
        )

        await db.flush()

        # Auto-regenerate compliance record so the user does not have
        # to chase the compliance queue. Drafts have no fiscal record
        # yet; the hook signals a no-op via the default impl.
        if invoice.status != "draft":
            hook = BillingHookRegistry.get_for_clinic(invoice.clinic) if invoice.clinic else None
            if hook is not None:
                regenerated = await hook.regenerate_after_party_change(invoice, db)
                if regenerated:
                    # New dict, not an in-place update: plain JSONB only
                    # persists on reassignment.
                    invoice.compliance_data = {**(invoice.compliance_data or {}), **regenerated}

        return invoice

    @staticmethod
    async def void_invoice(
        db: AsyncSession,
        invoice: Invoice,
        voided_by: UUID,
        reason: str | None = None,
    ) -> Invoice:
        """Void an invoice (only allowed for drafts)."""
        if not InvoiceWorkflowService.can_void(invoice):
            raise InvoiceWorkflowError(f"Cannot void invoice from status '{invoice.status}'")

        previous_status = invoice.status
        invoice.status = "voided"
        invoice.deleted_at = datetime.now(UTC)

        # Add history
        from .service import InvoiceHistoryService, resync_invoiced_quantities_for_invoice

        await InvoiceHistoryService.add_entry(
            db,
            clinic_id=invoice.clinic_id,
            invoice_id=invoice.id,
            action="voided",
            changed_by=voided_by,
            previous_state={"status": previous_status},
            new_state={"status": "voided", "reason": reason},
        )

        await db.flush()
        await resync_invoiced_quantities_for_invoice(db, invoice)

        return invoice

    @staticmethod
    async def recalc_invoice_status(
        db: AsyncSession,
        invoice: Invoice,
        *,
        actor_id: UUID,
    ) -> str:
        """Recalculate ``invoice.status`` from current invoice_payments.

        Called by the billing-side orchestration endpoint (after creating
        a Payment + InvoicePayment via the payments module) and by the
        ``payment.refunded`` event handler. Returns the new status.

        - ``balance_due <= 0`` → ``paid`` (also emits ``INVOICE_PAID``).
        - ``0 < total_paid < total`` → ``partial``.
        - ``total_paid <= 0`` → ``issued`` (no payment registered).
        Never moves a ``draft`` / ``cancelled`` / ``voided`` invoice.
        """
        from .service import InvoiceHistoryService, compute_paid_summary

        if invoice.is_historical or invoice.status in ("draft", "cancelled", "voided"):
            return invoice.status

        total_paid, balance_due = await compute_paid_summary(db, invoice.clinic_id, invoice.id)

        # Fiscal status reflects actual collections only, never credit notes (#1844):
        # a credited unpaid invoice stays ``issued`` in the database.
        unpaid = invoice.total - total_paid
        previous_status = invoice.status
        if unpaid <= Decimal("0.00") and invoice.total > 0:
            invoice.status = "paid"
        elif total_paid > 0:
            invoice.status = "partial"
        else:
            invoice.status = "issued"

        if invoice.status != previous_status:
            await InvoiceHistoryService.add_entry(
                db,
                clinic_id=invoice.clinic_id,
                invoice_id=invoice.id,
                action="status_recomputed",
                changed_by=actor_id,
                previous_state={"status": previous_status},
                new_state={
                    "status": invoice.status,
                    "total_paid": str(total_paid),
                    "balance_due": str(balance_due),
                },
            )
            await db.flush()

            if invoice.status == "paid":
                await event_bus.publish(
                    EventType.INVOICE_PAID,
                    {
                        "clinic_id": str(invoice.clinic_id),
                        "invoice_id": str(invoice.id),
                        "patient_id": str(invoice.patient_id),
                        "invoice_number": invoice.invoice_number,
                        "total": str(invoice.total),
                        "total_paid": str(total_paid),
                        "occurred_at": datetime.now(UTC).isoformat(),
                    },
                    db=db,
                )

        return invoice.status

    @staticmethod
    async def create_credit_note(
        db: AsyncSession,
        original_invoice: Invoice,
        created_by: UUID,
        reason: str,
        items: list[dict] | None = None,
        series_id: UUID | None = None,
    ) -> Invoice:
        """Create a credit note (rectificativa) for an invoice in draft status.

        The credit note is created in draft status so it can be reviewed and
        edited before being issued via issue_invoice().

        IMPORTANT - Fiscal treatment:
            - The original invoice does NOT change status when the credit note
              is issued. Both documents are valid and coexist.
            - The patient's balance is calculated by summing all invoices
              (original + credit notes). A negative balance means the clinic
              owes the patient (refund or credit for future invoices).
            - This is the standard behavior in most countries (Spain, EU, UK, USA).
            - For countries that require cancelling the original invoice
              (e.g., Mexico, Argentina), use the on_credit_note_issued hook.

        Args:
            db: Database session
            original_invoice: Invoice to rectify
            created_by: User creating the credit note
            reason: Reason for the credit note
            items: Optional list of items to rectify (partial credit note).
                   If None, rectifies the entire invoice amount.
            series_id: Optional series ID for credit note (uses default if not provided)

        Returns:
            New credit note invoice in draft status

        See Also:
            issue_invoice: To issue the credit note after editing
            hooks.BillingComplianceHook.on_credit_note_issued: For country-specific behavior
        """
        if original_invoice.is_historical:
            raise InvoiceWorkflowError("Cannot create a credit note for a historical invoice")
        if not InvoiceWorkflowService.can_create_credit_note(original_invoice):
            raise InvoiceWorkflowError(
                f"Cannot create credit note for invoice with status '{original_invoice.status}'"
            )

        from .service import InvoiceService, resync_invoiced_quantities_for_invoice

        # Create credit note in draft status WITHOUT assigning number
        # Number will be assigned when the credit note is issued via issue_invoice()
        # The series_id can be pre-selected but number is generated on issue
        credit_note = Invoice(
            clinic_id=original_invoice.clinic_id,
            patient_id=original_invoice.patient_id,
            invoice_number=None,  # Assigned when issued
            series_id=series_id,  # Can be pre-selected, defaults to credit_note series on issue
            sequential_number=None,  # Assigned when issued
            credit_note_for_id=original_invoice.id,
            status="draft",
            payment_term_days=0,
            billing_name=original_invoice.billing_name,
            billing_tax_id=original_invoice.billing_tax_id,
            billing_address=original_invoice.billing_address,
            billing_email=original_invoice.billing_email,
            internal_notes=f"Nota de crédito por: {reason}",
            # No public note: the PDF already prints the localized
            # "corrects invoice X" reference line (#1179).
            created_by=created_by,
        )
        db.add(credit_note)
        await db.flush()

        # Create credit note items (negative amounts)
        if items:
            # Partial credit note: only specified items
            for item_spec in items:
                original_item = next(
                    (i for i in original_invoice.items if i.id == item_spec["invoice_item_id"]),
                    None,
                )
                if not original_item:
                    raise InvoiceWorkflowError(
                        f"Item {item_spec['invoice_item_id']} not found in original invoice"
                    )

                quantity = item_spec.get("quantity") or original_item.quantity
                if quantity > original_item.quantity:
                    raise InvoiceWorkflowError(
                        f"Credit note quantity ({quantity}) exceeds original ({original_item.quantity})"
                    )

                credit_item = InvoiceItem(
                    clinic_id=original_invoice.clinic_id,
                    invoice_id=credit_note.id,
                    budget_item_id=original_item.budget_item_id,
                    catalog_item_id=original_item.catalog_item_id,
                    description=original_item.description,
                    internal_code=original_item.internal_code,
                    unit_price=-original_item.unit_price,  # Negative
                    quantity=quantity,
                    discount_type=original_item.discount_type,
                    discount_value=_credited_discount(original_item, quantity),
                    vat_type_id=original_item.vat_type_id,
                    vat_rate=original_item.vat_rate,
                    vat_exempt_reason=original_item.vat_exempt_reason,
                    tooth_number=original_item.tooth_number,
                    surfaces=original_item.surfaces,
                    display_order=original_item.display_order,
                )
                db.add(credit_item)
                await InvoiceService.calculate_item_totals(credit_item)
        else:
            # Full credit note: all items
            for idx, original_item in enumerate(original_invoice.items):
                credit_item = InvoiceItem(
                    clinic_id=original_invoice.clinic_id,
                    invoice_id=credit_note.id,
                    budget_item_id=original_item.budget_item_id,
                    catalog_item_id=original_item.catalog_item_id,
                    description=original_item.description,
                    internal_code=original_item.internal_code,
                    unit_price=-original_item.unit_price,  # Negative
                    quantity=original_item.quantity,
                    discount_type=original_item.discount_type,
                    discount_value=original_item.discount_value,
                    vat_type_id=original_item.vat_type_id,
                    vat_rate=original_item.vat_rate,
                    vat_exempt_reason=original_item.vat_exempt_reason,
                    tooth_number=original_item.tooth_number,
                    surfaces=original_item.surfaces,
                    display_order=idx,
                )
                db.add(credit_item)
                await InvoiceService.calculate_item_totals(credit_item)

        await db.flush()

        # Calculate credit note totals
        await InvoiceService.recalculate_totals(db, credit_note)
        await InvoiceWorkflowService.assert_within_creditable(db, credit_note)

        # Add history to credit note
        from .service import InvoiceHistoryService

        await InvoiceHistoryService.add_entry(
            db,
            clinic_id=credit_note.clinic_id,
            invoice_id=credit_note.id,
            action="created",
            changed_by=created_by,
            new_state={
                "status": "draft",
                "credit_note_for": original_invoice.invoice_number,
                "reason": reason,
            },
        )

        await db.flush()
        await resync_invoiced_quantities_for_invoice(db, credit_note)

        return credit_note
