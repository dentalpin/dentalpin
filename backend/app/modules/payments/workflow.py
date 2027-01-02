"""Transactional payment workflows.

Service-level invariants:
- ``Σ allocation.amount == payment.amount``
- ``Σ refund.amount ≤ payment.amount``
- The patient belongs to the payment's ``clinic_id``.
- Allocations to ``target_type='budget'`` must reference a budget in
  the same clinic and for the same patient.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import EventType, event_bus
from app.core.utils.dates import clinic_today_for
from app.modules.budget.models import Budget
from app.modules.patients.models import Patient

from .models import Payment, PaymentAllocation, PaymentHistory, Refund

CLOSED_BUDGET_STATUSES: frozenset[str] = frozenset({"cancelled", "rejected", "expired"})


class PaymentWorkflowError(ValueError):
    """Raised when a payment workflow precondition fails (400/422)."""


def _now() -> datetime:
    return datetime.now(UTC)


async def _validate_allocations_for_clinic(
    db: AsyncSession,
    clinic_id: UUID,
    allocations: list[dict],
    *,
    patient_id: UUID,
    allow_closed_budget: bool = False,
    existing: list[PaymentAllocation] | None = None,
) -> None:
    """Check ownership even for issued invoices and captured funds."""
    requested: dict[UUID, Decimal] = {}
    for item in allocations:
        if item["target_type"] != "budget":
            continue
        bid = item.get("target_id")
        if bid is None:
            raise PaymentWorkflowError("Budget allocation requires a target")
        requested[bid] = requested.get(bid, Decimal("0")) + Decimal(str(item["amount"]))
    if not requested:
        return

    # Compare totals per budget so splitting a row cannot bypass the cap.
    previous: dict[UUID, Decimal] = {}
    for allocation in existing or []:
        if allocation.budget_id is not None:
            bid = allocation.budget_id
            previous[bid] = previous.get(bid, Decimal("0")) + allocation.amount

    result = await db.execute(
        select(
            Budget.id,
            Budget.clinic_id,
            Budget.patient_id,
            Budget.status,
            Budget.deleted_at,
        ).where(Budget.id.in_(list(requested)))
    )
    rows = {row.id: row for row in result.all()}

    for bid, amount in requested.items():
        row = rows.get(bid)
        if row is None or row.deleted_at is not None:
            raise PaymentWorkflowError(f"Budget {bid} not found")
        if row.clinic_id != clinic_id:
            raise PaymentWorkflowError(f"Budget {bid} belongs to another clinic")
        if row.patient_id != patient_id:
            raise PaymentWorkflowError(
                f"Budget {bid} belongs to another patient. "
                "Choose an active budget for this patient or keep the payment on account."
            )
        if (
            row.status in CLOSED_BUDGET_STATUSES
            and not allow_closed_budget
            and amount > previous.get(bid, Decimal("0"))
        ):
            raise PaymentWorkflowError(
                f"Budget {bid} is {row.status} and cannot receive payments. "
                "Choose an active budget or keep the payment on account."
            )


def _allocations_sum(allocations: list[dict]) -> Decimal:
    return sum((Decimal(str(a["amount"])) for a in allocations), Decimal("0"))


async def _publish_allocated(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    payment_id: UUID,
    patient_id: UUID,
    actor_id: UUID,
    allocation: PaymentAllocation,
    context: dict | None = None,
    previous_target_type: str | None = None,
    previous_target_id: UUID | None = None,
) -> None:
    # Published *transactionally* (ADR 0019): subscribers that declare a
    # ``db`` parameter (billing's budget↔invoice bridge) run inside this
    # session and their failure rolls the payment back.
    await event_bus.publish(
        EventType.PAYMENT_ALLOCATED,
        {
            "clinic_id": str(clinic_id),
            "payment_id": str(payment_id),
            "patient_id": str(patient_id),
            "actor_id": str(actor_id),
            "allocation_id": str(allocation.id),
            "target_type": allocation.target_type,
            "target_id": str(allocation.budget_id) if allocation.budget_id else None,
            "amount": str(allocation.amount),
            "previous_target_type": previous_target_type,
            "previous_target_id": str(previous_target_id) if previous_target_id else None,
            # Opaque caller context echoed verbatim; payments never reads it.
            "context": context or {},
            "occurred_at": _now().isoformat(),
        },
        db=db,
    )


async def record_payment(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    currency: str,
    patient_id: UUID,
    amount: Decimal,
    method: str,
    payment_date: date | None,
    recorded_by: UUID,
    allocations: list[dict],
    reference: str | None = None,
    notes: str | None = None,
    context: dict | None = None,
    idempotency_key: str | None = None,
    allow_closed_budget: bool = False,
) -> Payment:
    """Create a Payment with its allocations transactionally.

    ``idempotency_key`` (#365): when set and a payment with the same key
    already exists for the clinic, that payment is returned and nothing
    is written — a gateway callback / agent retry / public-API retry can
    never double-record money.

    Only issued-invoice collection and confirmed gateway captures may set
    ``allow_closed_budget``. Never derive this from user-supplied context.

    Each item of ``allocations`` is ``{target_type, target_id?, amount}``.
    ``context`` is an opaque dict echoed into every ``payment.allocated``
    payload for transactional subscribers (e.g. billing passes the
    invoice the user is collecting on); payments never interprets it.

    ``payment_date`` ``None`` is the clinic's today (not the server's).
    """
    if payment_date is None:
        payment_date = await clinic_today_for(db, clinic_id)
    if idempotency_key:
        existing = (
            await db.execute(
                select(Payment).where(
                    Payment.clinic_id == clinic_id,
                    Payment.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    if not allocations:
        raise PaymentWorkflowError("At least one allocation required")
    allocated_total = _allocations_sum(allocations)
    if allocated_total != amount:
        raise PaymentWorkflowError(
            f"Allocations sum {allocated_total} does not match payment amount {amount}"
        )

    # Archived patients stay payable: they can still settle a debt.
    patient = await db.scalar(
        select(Patient.id).where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
    )
    if patient is None:
        raise PaymentWorkflowError("Patient not found")

    await _validate_allocations_for_clinic(
        db, clinic_id, allocations, patient_id=patient_id, allow_closed_budget=allow_closed_budget
    )

    payment = Payment(
        clinic_id=clinic_id,
        patient_id=patient_id,
        amount=amount,
        currency=currency,
        method=method,
        payment_date=payment_date,
        reference=reference,
        notes=notes,
        recorded_by=recorded_by,
        idempotency_key=idempotency_key or None,
    )
    if idempotency_key:
        # Two *concurrent* calls with the same key both miss the pre-check
        # above; the partial unique index arbitrates. Savepoint so the
        # loser's failed INSERT doesn't poison the caller's transaction,
        # then adopt the winner's row — same shape as telephony's ingest.
        try:
            async with db.begin_nested():
                db.add(payment)
                await db.flush()
        except IntegrityError:
            winner = (
                await db.execute(
                    select(Payment).where(
                        Payment.clinic_id == clinic_id,
                        Payment.idempotency_key == idempotency_key,
                    )
                )
            ).scalar_one()
            return winner
    else:
        db.add(payment)
        await db.flush()  # need payment.id for allocations

    created_allocations: list[PaymentAllocation] = []
    for spec in allocations:
        alloc = PaymentAllocation(
            clinic_id=clinic_id,
            payment_id=payment.id,
            target_type=spec["target_type"],
            budget_id=spec.get("target_id") if spec["target_type"] == "budget" else None,
            amount=Decimal(str(spec["amount"])),
            created_by=recorded_by,
        )
        db.add(alloc)
        created_allocations.append(alloc)

    db.add(
        PaymentHistory(
            clinic_id=clinic_id,
            payment_id=payment.id,
            action="created",
            changed_by=recorded_by,
            changed_at=_now(),
            previous_state=None,
            new_state={
                "amount": str(amount),
                "method": method,
                "allocations": [
                    {
                        "target_type": spec["target_type"],
                        "target_id": str(spec["target_id"]) if spec.get("target_id") else None,
                        "amount": str(spec["amount"]),
                    }
                    for spec in allocations
                ],
            },
        )
    )

    await db.flush()

    await event_bus.publish(
        EventType.PAYMENT_RECORDED,
        {
            "clinic_id": str(clinic_id),
            "payment_id": str(payment.id),
            "patient_id": str(patient_id),
            "amount": str(amount),
            "currency": currency,
            "method": method,
            "payment_date": payment_date.isoformat(),
            "occurred_at": _now().isoformat(),
        },
    )
    for alloc in created_allocations:
        await _publish_allocated(
            db,
            clinic_id=clinic_id,
            payment_id=payment.id,
            patient_id=patient_id,
            actor_id=recorded_by,
            allocation=alloc,
            context=context,
        )

    return payment


async def reallocate_payment(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    payment: Payment,
    new_allocations: list[dict],
    changed_by: UUID,
) -> Payment:
    """Replace a payment's allocations atomically.

    New allocations must sum to ``payment.amount``. Previous allocation
    rows are deleted; new rows are created. One ``payment.allocated``
    event per new row carries the previous target so subscribers can
    reconcile budget/on_account/invoice balances.
    """
    if not new_allocations:
        raise PaymentWorkflowError("At least one allocation required")
    if _allocations_sum(new_allocations) != payment.amount:
        raise PaymentWorkflowError("New allocations must sum to payment.amount")

    await _validate_allocations_for_clinic(
        db, clinic_id, new_allocations, patient_id=payment.patient_id, existing=payment.allocations
    )

    previous_state = [
        {
            "id": str(a.id),
            "target_type": a.target_type,
            "target_id": str(a.budget_id) if a.budget_id else None,
            "amount": str(a.amount),
        }
        for a in payment.allocations
    ]

    # ``delete-orphan`` on ``Payment.allocations`` issues the DELETEs;
    # keeping the collection authoritative avoids a double delete.
    payment.allocations.clear()
    await db.flush()

    created_allocations: list[PaymentAllocation] = []
    for spec in new_allocations:
        alloc = PaymentAllocation(
            clinic_id=clinic_id,
            payment_id=payment.id,
            target_type=spec["target_type"],
            budget_id=spec.get("target_id") if spec["target_type"] == "budget" else None,
            amount=Decimal(str(spec["amount"])),
            created_by=changed_by,
        )
        payment.allocations.append(alloc)
        created_allocations.append(alloc)

    db.add(
        PaymentHistory(
            clinic_id=clinic_id,
            payment_id=payment.id,
            action="reallocated",
            changed_by=changed_by,
            changed_at=_now(),
            previous_state={"allocations": previous_state},
            new_state={
                "allocations": [
                    {
                        "target_type": spec["target_type"],
                        "target_id": str(spec["target_id"]) if spec.get("target_id") else None,
                        "amount": str(spec["amount"]),
                    }
                    for spec in new_allocations
                ]
            },
        )
    )

    await db.flush()

    for alloc in created_allocations:
        await _publish_allocated(
            db,
            clinic_id=clinic_id,
            payment_id=payment.id,
            patient_id=payment.patient_id,
            actor_id=changed_by,
            allocation=alloc,
        )

    return payment


async def refund_payment(
    db: AsyncSession,
    *,
    clinic_id: UUID,
    payment: Payment,
    amount: Decimal,
    method: str,
    reason_code: str,
    reason_note: str | None,
    refunded_by: UUID,
) -> Refund:
    """Create a Refund row, enforcing the per-payment cap."""
    if amount <= 0:
        raise PaymentWorkflowError("Refund amount must be > 0")

    # Serialize concurrent refunds on the same payment (audit S3/C1, #97):
    # lock the payment row so the sum-and-cap check below can't race with
    # another refund and let Σrefund exceed payment.amount.
    await db.execute(select(Payment.id).where(Payment.id == payment.id).with_for_update())

    result = await db.execute(
        select(func.coalesce(func.sum(Refund.amount), Decimal("0"))).where(
            Refund.payment_id == payment.id
        )
    )
    already_refunded: Decimal = result.scalar_one()
    if already_refunded + amount > payment.amount:
        raise PaymentWorkflowError(
            f"Refund {amount} exceeds remaining cap "
            f"{payment.amount - already_refunded} for payment {payment.id}"
        )

    now = _now()
    refund = Refund(
        clinic_id=clinic_id,
        payment_id=payment.id,
        amount=amount,
        method=method,
        reason_code=reason_code,
        reason_note=reason_note,
        refunded_at=now,
        refunded_by=refunded_by,
    )
    db.add(refund)

    db.add(
        PaymentHistory(
            clinic_id=clinic_id,
            payment_id=payment.id,
            action="refunded",
            changed_by=refunded_by,
            changed_at=now,
            previous_state={"refunded_total": str(already_refunded)},
            new_state={
                "refunded_total": str(already_refunded + amount),
                "refund_amount": str(amount),
                "reason_code": reason_code,
            },
        )
    )

    await db.flush()

    # Transactional publish (ADR 0019): billing recomputes the status of
    # invoices this payment was imputed to, inside this same session.
    await event_bus.publish(
        EventType.PAYMENT_REFUNDED,
        {
            "clinic_id": str(clinic_id),
            "payment_id": str(payment.id),
            "refund_id": str(refund.id),
            "amount": str(amount),
            "reason_code": reason_code,
            "refunded_by": str(refunded_by),
            "occurred_at": now.isoformat(),
        },
        db=db,
    )

    return refund


__all__ = [
    "PaymentWorkflowError",
    "record_payment",
    "reallocate_payment",
    "refund_payment",
]
