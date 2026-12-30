"""Billing event handlers.

Transactional (ADR 0019 — declare ``db`` and run inside the payments
module's transaction; a failure rolls the payment back):

* ``payment.allocated`` — reconcile ``invoice_payments`` with the
  payment's budget allocations (issue #178, ``payment_bridge``).
* ``payment.refunded`` — re-impute the payment's budget allocations net
  of the refund (#1030), then recompute the status of any invoices whose
  ``invoice_payments`` link the refunded Payment (``paid → partial`` /
  ``partial → issued``).

Own-session:

* ``clinic.created`` — create the default invoice / credit-note series so
  the first invoice can be issued without visiting settings.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import async_session_maker

from .models import Invoice, InvoicePayment
from .service import InvoiceSeriesService
from .workflow import InvoiceWorkflowService

logger = logging.getLogger(__name__)


async def on_budget_closed(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Release only money not linked to an issued invoice of the closed budget."""
    from app.modules.budget.models import Budget
    from app.modules.payments.models import Payment, PaymentAllocation, Refund
    from app.modules.payments.workflow import reallocate_payment

    clinic_id, budget_id = _uuid(data.get("clinic_id")), _uuid(data.get("budget_id"))
    if clinic_id is None or budget_id is None:
        raise ValueError("budget closure payload missing clinic_id/budget_id")
    budget = await db.scalar(
        select(Budget).where(Budget.id == budget_id, Budget.clinic_id == clinic_id)
    )
    if budget is None:
        raise ValueError("Closed budget not found")
    actor_id = _uuid(data.get("cancelled_by")) or budget.created_by
    payments = (
        (
            await db.execute(
                select(Payment)
                .join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
                .where(
                    Payment.clinic_id == clinic_id,
                    PaymentAllocation.clinic_id == clinic_id,
                    PaymentAllocation.budget_id == budget_id,
                )
                .options(selectinload(Payment.allocations))
                .order_by(Payment.id)
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    for payment in payments:
        await db.execute(select(Payment.id).where(Payment.id == payment.id).with_for_update())
        await db.refresh(payment, ["allocations"])
        refunded = await db.scalar(
            select(func.count(Refund.id)).where(
                Refund.clinic_id == clinic_id, Refund.payment_id == payment.id
            )
        )
        if refunded:
            logger.info("Budget closure: refunded payment left unchanged")
            continue
        assigned = sum(
            (a.amount for a in payment.allocations if a.budget_id == budget_id), Decimal("0")
        )
        invoiced = await db.scalar(
            select(func.coalesce(func.sum(InvoicePayment.amount), Decimal("0")))
            .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
            .where(
                InvoicePayment.clinic_id == clinic_id,
                Invoice.clinic_id == clinic_id,
                InvoicePayment.payment_id == payment.id,
                Invoice.budget_id == budget_id,
                Invoice.issue_date.is_not(None),
            )
        )
        free = max(Decimal("0"), assigned - invoiced)
        if free <= 0:
            continue
        specs = [
            {"target_type": a.target_type, "target_id": a.budget_id, "amount": a.amount}
            for a in payment.allocations
            if a.budget_id != budget_id
        ]
        if assigned > free:
            specs.append(
                {"target_type": "budget", "target_id": budget_id, "amount": assigned - free}
            )
        specs.append({"target_type": "on_account", "amount": free})
        await reallocate_payment(
            db,
            clinic_id=clinic_id,
            payment=payment,
            new_allocations=specs,
            changed_by=actor_id,
            reason="budget closed",
            preserve_closed_allocations=True,
        )


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except (ValueError, TypeError):
        return None


async def on_payment_allocated(data: dict[str, Any], *, db: AsyncSession) -> None:
    """A payment's allocations were created or replaced — mirror them
    onto this budget's invoices (see ``payment_bridge.reconcile_payment``).

    Runs for every allocation row (budget *and* on_account) because a
    reallocation away from a budget must unlink too; the reconcile is
    idempotent so repeated calls per payment are harmless.
    """
    from .payment_bridge import reconcile_payment

    clinic_id, payment_id, actor_id = (
        _uuid(data.get("clinic_id")),
        _uuid(data.get("payment_id")),
        _uuid(data.get("actor_id")),
    )
    if clinic_id is None or payment_id is None or actor_id is None:
        raise ValueError("payment.allocated payload missing clinic_id/payment_id/actor_id")
    context = data.get("context") or {}
    await reconcile_payment(
        db,
        clinic_id=clinic_id,
        payment_id=payment_id,
        actor_id=actor_id,
        prefer_invoice_id=_uuid(context.get("prefer_invoice_id")),
    )


async def on_payment_refunded(data: dict[str, Any], *, db: AsyncSession) -> None:
    """Refund happened upstream — re-evaluate any invoice the payment
    was imputed against, in the same transaction.

    The bridge imputes net of refunds (#1030): when part of the payment
    is still unimputed on a budget, that part now covers less, so the
    reconcile moves more of it onto the budget's open invoices (1000
    collected, a 500 invoice, 500 refunded: the invoice stays paid).

    Idempotent: ``recalc_invoice_status`` is a no-op when status
    matches reality.
    """
    from app.modules.payments.models import PaymentAllocation

    from .payment_bridge import lock_budget, reconcile_payment

    clinic_id, payment_id = _uuid(data.get("clinic_id")), _uuid(data.get("payment_id"))
    if clinic_id is None or payment_id is None:
        raise ValueError("payment.refunded payload missing clinic_id/payment_id")

    linked_q = await db.execute(
        select(InvoicePayment.invoice_id, Invoice.budget_id)
        .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
        .where(InvoicePayment.payment_id == payment_id, InvoicePayment.clinic_id == clinic_id)
        .distinct()
    )
    linked = linked_q.all()
    invoice_ids = [row[0] for row in linked]
    if not invoice_ids:
        return

    # Lock order is budget → invoice (``payment_bridge.lock_budget``): take
    # the budget locks the reconcile below needs before the status recalc
    # writes invoice rows.
    allocated_q = await db.execute(
        select(PaymentAllocation.budget_id).where(
            PaymentAllocation.clinic_id == clinic_id,
            PaymentAllocation.payment_id == payment_id,
            PaymentAllocation.budget_id.is_not(None),
        )
    )
    budget_ids = {row[1] for row in linked if row[1] is not None}
    budget_ids.update(allocated_q.scalars().all())
    for budget_id in sorted(budget_ids):
        await lock_budget(db, clinic_id, budget_id)

    invoices_q = await db.execute(select(Invoice).where(Invoice.id.in_(invoice_ids)))
    for invoice in invoices_q.scalars():
        actor_id = _uuid(data.get("refunded_by")) or invoice.created_by
        await InvoiceWorkflowService.recalc_invoice_status(db, invoice, actor_id=actor_id)

    # After the status recalc: an invoice the refund took from ``paid`` back
    # to ``partial`` is open again and can take the rest of the payment.
    refunded_by = _uuid(data.get("refunded_by"))
    if refunded_by is not None:
        await reconcile_payment(
            db, clinic_id=clinic_id, payment_id=payment_id, actor_id=refunded_by
        )


async def on_clinic_created(data: dict[str, Any]) -> None:
    """Seed ``FAC`` (invoice) + ``RECT`` (credit note) default series.

    Idempotent: skipped when the clinic already has any series.

    own-session (issue #183): ``clinic.created`` is published after
    ``POST /auth/setup`` commits, so there is nothing uncommitted to miss —
    and seeding must not stretch the signup transaction.
    """
    clinic_id_raw = data.get("clinic_id")
    if not clinic_id_raw:
        return
    try:
        clinic_id = UUID(str(clinic_id_raw))
    except (ValueError, TypeError):
        return

    async with async_session_maker() as db:
        try:
            existing = await InvoiceSeriesService.list_series(db, clinic_id, active_only=False)
            if existing:
                return
            await InvoiceSeriesService.create_series(
                db,
                clinic_id,
                {"prefix": "FAC", "series_type": "invoice", "is_default": True},
            )
            await InvoiceSeriesService.create_series(
                db,
                clinic_id,
                {"prefix": "RECT", "series_type": "credit_note", "is_default": True},
            )
            await db.commit()
        except Exception as exc:  # pragma: no cover - defensive
            logger.error("billing.on_clinic_created failed: %s", exc, exc_info=True)
            await db.rollback()
