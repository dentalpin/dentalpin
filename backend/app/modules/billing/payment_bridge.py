"""Budget ↔ invoice bridge (issue #178, ADR 0019).

Rule: *money allocated to a budget is money for that budget's invoices.*
Whenever a payment's allocations change (``payment.allocated``) or an
invoice is issued from a budget, billing reconciles its own
``invoice_payments`` rows so the invoice axis mirrors the allocation
axis — FIFO over the budget's open invoices, capped by each balance
due, inside the caller's transaction.

Everything here is idempotent: it compares the *objective* (Σ budget
allocations of the payment) with the *current* imputations and only
moves the difference. Payments allocated ``on_account`` are left alone
by design (ADR 0010) — they are the patient's credit until reassigned.

Links carry the gross part of the payment; the payment's refunds are
split over its links afterwards (``allocate_refunds``, #1315). So each
new link is sized by what it will be worth *net* of that split, not by
its gross amount: 1000 collected and 500 refunded pays a 500 invoice in
full with a 1000 link (#1030).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.budget.models import Budget
from app.modules.payments.models import Payment, PaymentAllocation, Refund
from app.modules.payments.workflow import PaymentWorkflowError

from .models import Invoice, InvoicePayment
from .service import allocate_refunds, compute_paid_summary, open_receivable_conditions
from .workflow import InvoiceWorkflowService

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


async def lock_budget(db: AsyncSession, clinic_id: UUID, budget_id: UUID) -> None:
    """Serialize every imputation touching ``budget_id``.

    Lock order everywhere is *budget row → invoice rows* so two cobros
    on the same budget (one from the invoice page, one from the quote)
    can't deadlock across each other's invoice locks.
    """
    await db.execute(
        select(Budget.id)
        .where(Budget.id == budget_id, Budget.clinic_id == clinic_id)
        .with_for_update()
    )


async def _open_invoices(
    db: AsyncSession, clinic_id: UUID, budget_id: UUID, prefer_invoice_id: UUID | None
) -> list[Invoice]:
    """Issued/partial invoices of a budget, locked, in imputation order.

    Rows are locked in a stable order (issue_date, created_at, id); the
    preferred invoice — the one the user is collecting on — is then
    moved to the front so the cobro lands where reception expects it,
    remainder FIFO.

    Each row's columns are re-read after the lock (another transaction
    may have just paid it). Only the columns: a ``populate_existing``
    reload of the whole row would also reset relationships the caller
    eager-loaded — the invoice being issued is one of these rows, and its
    router then serialised ``patient``/``budget`` with a lazy load
    outside the greenlet (500 on issue after an anticipo).
    """
    # Lock the bare ids (a lock reads nothing), then re-read each row's
    # columns: the same post-lock read populate_existing gives, without it.
    locked = await db.execute(
        select(Invoice.id)
        .where(
            Invoice.clinic_id == clinic_id,
            Invoice.budget_id == budget_id,
            *open_receivable_conditions(),
            Invoice.deleted_at.is_(None),
        )
        .order_by(Invoice.issue_date, Invoice.created_at, Invoice.id)
        .with_for_update()
    )
    invoices = [await db.get(Invoice, invoice_id) for invoice_id in locked.scalars().all()]
    columns = [attr.key for attr in inspect(Invoice).column_attrs]
    for invoice in invoices:
        await db.refresh(invoice, attribute_names=columns)
    if prefer_invoice_id is not None:
        invoices.sort(key=lambda inv: inv.id != prefer_invoice_id)  # stable: preferred first
    return invoices


async def _payment_refunds(
    db: AsyncSession, clinic_id: UUID, payment_id: UUID
) -> tuple[Decimal, list[tuple[UUID, Decimal]]]:
    """The payment's amount and its refunds in ``(refunded_at, id)`` order."""
    amount = (
        await db.execute(
            select(Payment.amount).where(Payment.id == payment_id, Payment.clinic_id == clinic_id)
        )
    ).scalar_one()
    rows = await db.execute(
        select(Refund.id, Refund.amount)
        .where(Refund.clinic_id == clinic_id, Refund.payment_id == payment_id)
        .order_by(Refund.refunded_at, Refund.id)
    )
    return amount, [(row[0], row[1]) for row in rows.all()]


async def _gross_for_net(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    payment_id: UUID,
    payment_amount: Decimal,
    refunds: list[tuple[UUID, Decimal]],
    wanted: Decimal,
    cap: Decimal,
) -> Decimal:
    """Smallest gross link (cents, ≤ ``cap``) whose net reaches ``wanted``.

    The new link is the payment's last one, so its refund share is what
    ``allocate_refunds`` gives it after every existing link of the payment
    (any budget, or a manual invoice). Its net grows by 0 or 0.01 per cent
    of gross, so a binary search lands on ``wanted`` exactly. When even
    ``cap`` does not reach it, all of ``cap`` goes (0 when it nets nothing:
    a fully refunded payment is not imputed).
    """
    if not refunds:
        return min(wanted, cap)
    rows = await db.execute(
        select(InvoicePayment.id, InvoicePayment.amount)
        .where(InvoicePayment.clinic_id == clinic_id, InvoicePayment.payment_id == payment_id)
        .order_by(InvoicePayment.created_at, InvoicePayment.id)
    )
    links = [(row[0], row[1]) for row in rows.all()]
    new = uuid4()

    def net(gross: Decimal) -> Decimal:
        shares = allocate_refunds(refunds, payment_amount, [*links, (new, gross)])
        return gross - sum(shares[new].values(), ZERO)

    if net(cap) < wanted:
        return cap if net(cap) > ZERO else ZERO
    lo, hi = 0, int(cap / _CENT)  # in cents; net(hi) >= wanted > net(lo)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if net(mid * _CENT) >= wanted:
            hi = mid
        else:
            lo = mid
    return hi * _CENT


async def reconcile_payment(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    payment_id: UUID,
    actor_id: UUID,
    prefer_invoice_id: UUID | None = None,
) -> None:
    """Make ``invoice_payments`` for ``payment_id`` mirror its budget allocations.

    For every budget the payment targets *or used to target* (still has
    links to that budget's invoices): impute the shortfall FIFO over the
    budget's open invoices, or unlink the excess LIFO. Invoices whose
    ``budget_id`` is NULL (manual invoices linked by the billing
    orchestrator) are never touched. Recomputes the status of every
    invoice whose links changed.
    """
    objective_rows = await db.execute(
        select(PaymentAllocation.budget_id, func.sum(PaymentAllocation.amount))
        .where(
            PaymentAllocation.clinic_id == clinic_id,
            PaymentAllocation.payment_id == payment_id,
            PaymentAllocation.target_type == "budget",
        )
        .group_by(PaymentAllocation.budget_id)
    )
    objective: dict[UUID, Decimal] = {row[0]: row[1] for row in objective_rows.all()}

    manual_linked = (
        await db.execute(
            select(func.coalesce(func.sum(InvoicePayment.amount), ZERO))
            .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
            .where(
                InvoicePayment.clinic_id == clinic_id,
                InvoicePayment.payment_id == payment_id,
                Invoice.budget_id.is_(None),
            )
        )
    ).scalar_one()
    if manual_linked > ZERO and objective:
        on_account_total = (
            await db.execute(
                select(func.coalesce(func.sum(PaymentAllocation.amount), ZERO)).where(
                    PaymentAllocation.clinic_id == clinic_id,
                    PaymentAllocation.payment_id == payment_id,
                    PaymentAllocation.target_type == "on_account",
                )
            )
        ).scalar_one()
        if on_account_total < manual_linked:
            raise PaymentWorkflowError(
                f"Cannot reallocate payment {payment_id}: "
                f"{manual_linked} is already linked to manual invoice(s)"
            )

    linked_rows = await db.execute(
        select(InvoicePayment, Invoice.budget_id, Invoice.status, Invoice.is_historical)
        .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
        .where(
            InvoicePayment.clinic_id == clinic_id,
            InvoicePayment.payment_id == payment_id,
            Invoice.budget_id.is_not(None),
        )
        .order_by(InvoicePayment.created_at, InvoicePayment.id)
    )
    linked: dict[UUID, list[tuple[InvoicePayment, str, bool]]] = defaultdict(list)
    for link, budget_id, inv_status, is_historical in linked_rows.all():
        linked[budget_id].append((link, inv_status, bool(is_historical)))

    touched: set[UUID] = set()
    refund_state: tuple[Decimal, list[tuple[UUID, Decimal]]] | None = None
    for budget_id in sorted(objective.keys() | linked.keys()):  # stable lock order
        await lock_budget(db, clinic_id, budget_id)
        target = objective.get(budget_id, ZERO)
        current = sum((link.amount for link, _, _ in linked[budget_id]), ZERO)

        if target > current:
            remaining = target - current
            if refund_state is None:
                refund_state = await _payment_refunds(db, clinic_id, payment_id)
            payment_amount, refunds = refund_state
            for invoice in await _open_invoices(db, clinic_id, budget_id, prefer_invoice_id):
                _, balance_due = await compute_paid_summary(db, clinic_id, invoice.id)
                if balance_due <= ZERO:
                    continue
                # Gross part of the payment whose net (after its share of the
                # refunds) covers the balance (#1030).
                take = await _gross_for_net(
                    db,
                    clinic_id=clinic_id,
                    payment_id=payment_id,
                    payment_amount=payment_amount,
                    refunds=refunds,
                    wanted=balance_due,
                    cap=remaining,
                )
                if take <= ZERO:
                    continue
                db.add(
                    InvoicePayment(
                        clinic_id=clinic_id,
                        invoice_id=invoice.id,
                        payment_id=payment_id,
                        amount=take,
                        created_by=actor_id,
                    )
                )
                touched.add(invoice.id)
                remaining -= take
                if remaining <= ZERO:
                    break
            # Anything left stays on the budget until more of it is invoiced.

        elif target < current:
            excess = current - target
            for link, inv_status, is_historical in reversed(linked[budget_id]):  # LIFO
                if excess <= ZERO:
                    break
                if is_historical or inv_status in ("cancelled", "voided"):
                    raise PaymentWorkflowError(
                        f"Cannot unlink payment {payment_id} from locked invoice {link.invoice_id}"
                    )
                touched.add(link.invoice_id)
                if link.amount <= excess:
                    excess -= link.amount
                    await db.delete(link)
                else:
                    link.amount -= excess
                    excess = ZERO

    if not touched:
        return
    await db.flush()

    # A refund of this payment is split in cents over all its links in link
    # order (``split_refund``, #1315): a link that changed can move a cent
    # between the other invoices' shares, so recompute all of them.
    still_linked = await db.execute(
        select(InvoicePayment.invoice_id).where(
            InvoicePayment.clinic_id == clinic_id, InvoicePayment.payment_id == payment_id
        )
    )
    touched.update(still_linked.scalars().all())

    invoices = await db.execute(select(Invoice).where(Invoice.id.in_(list(touched))))
    for invoice in invoices.scalars():
        await InvoiceWorkflowService.recalc_invoice_status(db, invoice, actor_id=actor_id)


async def sweep_budget_into_invoice(db: AsyncSession, *, invoice: Invoice, actor_id: UUID) -> None:
    """On issue: pull anticipos already collected on the budget into this invoice.

    Reconciles every payment that has an allocation to ``invoice.budget_id``,
    oldest first, preferring the freshly issued invoice. No-op for
    invoices without a budget.
    """
    if invoice.budget_id is None or invoice.credit_note_for_id is not None:
        return
    rows = await db.execute(
        select(PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.clinic_id == invoice.clinic_id,
            PaymentAllocation.budget_id == invoice.budget_id,
            PaymentAllocation.target_type == "budget",
        )
        .group_by(PaymentAllocation.payment_id)
        .order_by(func.min(PaymentAllocation.created_at))
    )
    for (payment_id,) in rows.all():
        await reconcile_payment(
            db,
            clinic_id=invoice.clinic_id,
            payment_id=payment_id,
            actor_id=actor_id,
            prefer_invoice_id=invoice.id,
        )
