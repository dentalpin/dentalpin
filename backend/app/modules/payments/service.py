"""Read-side services for the payments module.

Write paths (create/refund/reallocate) live in ``workflow.py``. This
module hosts:
- ``PaymentService``      — list / get with eager loads
- ``PaymentReadService``  — narrow public surface other modules read
- ``LedgerService``       — patient ledger (KPIs + timeline)
- ``PaymentReportsService`` — clinic-wide reports
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Literal
from uuid import UUID

from sqlalchemy import and_, case, desc, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.auth.models import ClinicMembership, User
from app.core.events import EventType, event_bus
from app.core.i18n_names import catalog_name
from app.core.list_query import parse_sort
from app.core.text_search import fold_contains
from app.core.utils.dates import clinic_day_range, clinic_today_for, clinic_zone_for
from app.modules.budget.models import Budget
from app.modules.budget.service import BudgetService
from app.modules.patients.models import Patient

from .models import (
    PatientEarnedEntry,
    Payment,
    PaymentAllocation,
    Refund,
)
from .schemas import (
    AgingBucket,
    AgingBuckets,
    BudgetSummaryByIds,
    LedgerEntry,
    MethodBreakdown,
    PatientLedger,
    PatientSummaryByIds,
    PaymentsSummary,
    PaymentsTrends,
    ProfessionalBreakdown,
    RefundsReport,
    TrendPoint,
)

# Public sort fields for /payments list. amount + date are the two real
# use cases; everything else is too noisy to be useful in a list.
_PAYMENT_SORT_ALLOW = {
    "payment_date": Payment.payment_date,
    "amount": Payment.amount,
    "created_at": Payment.created_at,
}
_PAYMENT_SORT_DEFAULT = "payment_date:desc"

# Caps for the cross-module filter endpoints. Keep in sync with the
# contract in docs/technical/payments/cross-module-summaries.md.
_FILTER_IDS_CAP = 1000


def net_allocations(clinic_id: UUID, *payment_filters):
    """Every allocation of the clinic with its share of the payment's refunds.

    Subquery columns: ``id``, ``payment_id``, ``patient_id``,
    ``target_type``, ``budget_id``, ``amount`` (gross), ``refunded`` (this
    allocation's share of the payment's refunds) and ``net``
    (``amount − refunded``).

    A refund belongs to the payment, not to one allocation, so it is
    shared proportionally to each allocation's amount, the rule billing
    uses for invoice links (``billing.service.split_refund``, #1315): the
    share is the step of the rounded running total (ROUND_HALF_UP, cents)
    in ``(created_at, id)`` order, so the shares of a payment add up to
    its refunded total exactly and a full refund leaves every allocation
    at zero. Every read of "collected on a budget" or "money on account"
    goes through here so they all net refunds the same way (#1030).

    ``payment_filters`` are extra ``WHERE`` clauses on ``Payment`` (e.g.
    the patient) to narrow the scan. They must select whole payments,
    never single allocations: a payment's shares depend on all of its
    allocations.
    """
    refunded = (
        select(
            Refund.payment_id.label("payment_id"),
            func.sum(Refund.amount).label("refunded"),
        )
        .where(Refund.clinic_id == clinic_id)
        .group_by(Refund.payment_id)
        .subquery()
    )
    total_refunded = func.coalesce(refunded.c.refunded, Decimal("0"))
    running = func.sum(PaymentAllocation.amount).over(
        partition_by=PaymentAllocation.payment_id,
        order_by=(PaymentAllocation.created_at, PaymentAllocation.id),
    )
    payment_amount = func.nullif(Payment.amount, 0)
    share = func.coalesce(
        func.round(total_refunded * running / payment_amount, 2)
        - func.round(total_refunded * (running - PaymentAllocation.amount) / payment_amount, 2),
        Decimal("0"),
    )
    return (
        select(
            PaymentAllocation.id.label("id"),
            PaymentAllocation.payment_id.label("payment_id"),
            Payment.patient_id.label("patient_id"),
            PaymentAllocation.target_type.label("target_type"),
            PaymentAllocation.budget_id.label("budget_id"),
            PaymentAllocation.amount.label("amount"),
            share.label("refunded"),
            (PaymentAllocation.amount - share).label("net"),
        )
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .outerjoin(refunded, refunded.c.payment_id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.clinic_id == clinic_id,
            Payment.clinic_id == clinic_id,
            *payment_filters,
        )
        .subquery("net_allocations")
    )


def _pays_budgets(budget_ids: Sequence[UUID]):
    """``Payment`` filter: payments with an allocation to one of ``budget_ids``."""
    return Payment.id.in_(
        select(PaymentAllocation.payment_id).where(
            PaymentAllocation.target_type == "budget",
            PaymentAllocation.budget_id.in_(list(budget_ids)),
        )
    )


class PaymentService:
    """List / get for ``Payment``."""

    @staticmethod
    async def list(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        method: str | None = None,
        methods: Sequence[str] | None = None,
        search: str | None = None,
        patient_id: UUID | None = None,
        page: int = 1,
        page_size: int = 20,
        has_refunds: bool | None = None,
        has_unallocated: bool | None = None,
        amount_min: Decimal | None = None,
        amount_max: Decimal | None = None,
        sort: str | None = None,
    ) -> tuple[list[Payment], int]:
        filters = [Payment.clinic_id == clinic_id]
        if date_from is not None:
            filters.append(Payment.payment_date >= date_from)
        if date_to is not None:
            filters.append(Payment.payment_date <= date_to)
        if method:
            filters.append(Payment.method == method)
        if methods:
            filters.append(Payment.method.in_(list(methods)))
        if patient_id:
            filters.append(Payment.patient_id == patient_id)
        # Every term must match the patient's first or last name or the
        # payment reference, as in the patient search, so "First Last" and
        # "Last First" both find the patient (#1372). Case-insensitive
        # substring; ``autoescape`` keeps a typed ``%`` / ``_`` literal.
        for term in (search or "").split():
            filters.append(
                or_(
                    Payment.patient.has(
                        or_(
                            fold_contains(Patient.first_name, term),
                            fold_contains(Patient.last_name, term),
                        )
                    ),
                    Payment.reference.icontains(term, autoescape=True),
                )
            )
        if amount_min is not None:
            filters.append(Payment.amount >= amount_min)
        if amount_max is not None:
            filters.append(Payment.amount <= amount_max)

        if has_refunds is not None:
            refund_exists = select(Refund.id).where(Refund.payment_id == Payment.id).exists()
            filters.append(refund_exists if has_refunds else ~refund_exists)

        if has_unallocated is not None:
            # "unallocated" semantically means: at least one allocation
            # targets ``on_account``. The on_account balance is
            # reassignable, so it counts as not-yet-bound work.
            on_account_exists = (
                select(PaymentAllocation.id)
                .where(
                    PaymentAllocation.payment_id == Payment.id,
                    PaymentAllocation.target_type == "on_account",
                )
                .exists()
            )
            filters.append(on_account_exists if has_unallocated else ~on_account_exists)

        total_result = await db.execute(select(func.count(Payment.id)).where(*filters))
        total = total_result.scalar() or 0

        offset = (page - 1) * page_size
        query = (
            select(Payment)
            .where(*filters)
            .options(
                selectinload(Payment.allocations),
                selectinload(Payment.refunds),
                joinedload(Payment.recorder),
                joinedload(Payment.patient),
            )
            .order_by(
                parse_sort(sort, _PAYMENT_SORT_ALLOW, _PAYMENT_SORT_DEFAULT),
                desc(Payment.created_at),
                Payment.id,
            )
            .offset(offset)
            .limit(page_size)
        )
        result = await db.execute(query)
        items = list(result.scalars().unique().all())
        return items, total

    @staticmethod
    async def get(db: AsyncSession, clinic_id: UUID, payment_id: UUID) -> Payment | None:
        result = await db.execute(
            select(Payment)
            .where(Payment.id == payment_id, Payment.clinic_id == clinic_id)
            .options(
                selectinload(Payment.allocations),
                selectinload(Payment.refunds),
                joinedload(Payment.recorder),
                joinedload(Payment.patient),
            )
        )
        return result.scalars().unique().one_or_none()


class PaymentReadService:
    """Narrow public surface other modules read.

    Billing reads from here to render "cobrado del presupuesto" on
    budget detail. Keep this surface minimal — additions need an ADR.
    """

    # Billing supplies the link-aware reader when mounted. Payments can also
    # run alone, where every net on-account allocation is available.
    available_reader: ClassVar[
        Callable[[AsyncSession, UUID, list[UUID]], Awaitable[dict[UUID, Decimal]]] | None
    ] = None

    @staticmethod
    async def on_account_balances(
        db: AsyncSession, clinic_id: UUID, patient_ids: list[UUID]
    ) -> dict[UUID, Decimal]:
        if PaymentReadService.available_reader is not None:
            return await PaymentReadService.available_reader(db, clinic_id, patient_ids)
        net = net_allocations(clinic_id, Payment.patient_id.in_(patient_ids))
        rows = await db.execute(
            select(net.c.patient_id, func.sum(net.c.net))
            .where(net.c.target_type == "on_account")
            .group_by(net.c.patient_id)
        )
        return dict(rows.all())

    @staticmethod
    async def get_allocations_for_budget(
        db: AsyncSession, clinic_id: UUID, budget_id: UUID
    ) -> list[tuple[PaymentAllocation, Decimal]]:
        """The budget's allocations, each with its share of its payment's refunds."""
        net = net_allocations(clinic_id, _pays_budgets([budget_id]))
        result = await db.execute(
            select(PaymentAllocation, net.c.refunded)
            .join(net, net.c.id == PaymentAllocation.id)
            .where(
                PaymentAllocation.clinic_id == clinic_id,
                PaymentAllocation.target_type == "budget",
                PaymentAllocation.budget_id == budget_id,
            )
            .options(joinedload(PaymentAllocation.payment))
            .order_by(PaymentAllocation.created_at, PaymentAllocation.id)
        )
        return [(alloc, refunded) for alloc, refunded in result.unique().all()]

    @staticmethod
    async def total_collected_for_budget(
        db: AsyncSession, clinic_id: UUID, budget_id: UUID
    ) -> Decimal:
        """Net of refunds (``net_allocations``)."""
        net = net_allocations(clinic_id, _pays_budgets([budget_id]))
        result = await db.execute(
            select(func.coalesce(func.sum(net.c.net), Decimal("0"))).where(
                net.c.target_type == "budget",
                net.c.budget_id == budget_id,
            )
        )
        return result.scalar_one()

    # --- Cross-module bulk summaries (for /budgets and /patients lists) ---
    #
    # These are read-only, off-books-safe aggregates other modules' list
    # pages consume via slot fillers. The hosting modules never import
    # payments — they only know the slot name + the endpoint shape. See
    # docs/technical/payments/cross-module-summaries.md for contract.

    @staticmethod
    async def summaries_by_budgets(
        db: AsyncSession,
        clinic_id: UUID,
        budget_ids: list[UUID],
    ) -> dict[UUID, BudgetSummaryByIds]:
        """Bulk collected/pending/payment_status per budget id.

        Pure payments axis: ``collected = Σ allocation net of its refund
        share`` to this budget (``net_allocations``, #1030);
        ``pending = max(0, budget.total - collected)``. Never compared to
        invoiced totals (off-books safe).
        """
        if not budget_ids:
            return {}

        # Per-budget sum of allocations, net of refunds
        net = net_allocations(clinic_id, _pays_budgets(budget_ids))
        alloc_rows = await db.execute(
            select(net.c.budget_id, func.coalesce(func.sum(net.c.net), Decimal("0")))
            .where(net.c.target_type == "budget", net.c.budget_id.in_(budget_ids))
            .group_by(net.c.budget_id)
        )
        collected_per_budget: dict[UUID, Decimal] = {row[0]: row[1] for row in alloc_rows.all()}

        # Per-budget total_with_tax. ``Budget.total`` is the post-discount
        # tax-inclusive total in this codebase (see budget/models.py
        # comment and PDF service). Reads from budgets table — legal
        # because ``payments.depends`` includes ``budget``.
        budget_rows = await db.execute(
            select(Budget.id, Budget.total).where(
                Budget.clinic_id == clinic_id,
                Budget.id.in_(budget_ids),
                Budget.deleted_at.is_(None),
            )
        )
        out: dict[UUID, BudgetSummaryByIds] = {}
        for budget_id, total in budget_rows.all():
            total_dec = Decimal(total or 0)
            collected = collected_per_budget.get(budget_id, Decimal("0"))
            if collected <= 0:
                status_: Literal["unpaid", "partial", "paid"] = "unpaid"
            elif collected >= total_dec and total_dec > 0:
                status_ = "paid"
            else:
                status_ = "partial"
            pending = max(Decimal("0"), total_dec - collected)
            out[budget_id] = BudgetSummaryByIds(
                collected=collected,
                pending=pending,
                payment_status=status_,
            )
        return out

    @staticmethod
    async def summaries_by_patients(
        db: AsyncSession,
        clinic_id: UUID,
        patient_ids: list[UUID],
    ) -> dict[UUID, PatientSummaryByIds]:
        """Bulk total_paid/debt/on_account_balance per patient id.

        Mirrors ``LedgerService.get_patient_ledger`` aggregation but in
        bulk and without the timeline. ``debt = max(0, earned − net_paid)``
        — never compared to invoiced totals.
        """
        if not patient_ids:
            return {}

        paid_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
            )
            .where(Payment.clinic_id == clinic_id, Payment.patient_id.in_(patient_ids))
            .group_by(Payment.patient_id)
        )
        paid_per_patient: dict[UUID, Decimal] = dict(paid_rows.all())

        refunded_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
            )
            .join(Refund, Refund.payment_id == Payment.id)
            .where(Payment.clinic_id == clinic_id, Payment.patient_id.in_(patient_ids))
            .group_by(Payment.patient_id)
        )
        refunded_per_patient: dict[UUID, Decimal] = dict(refunded_rows.all())

        earned_rows = await db.execute(
            select(
                PatientEarnedEntry.patient_id,
                func.coalesce(func.sum(PatientEarnedEntry.amount), Decimal("0")),
            )
            .where(
                PatientEarnedEntry.clinic_id == clinic_id,
                PatientEarnedEntry.patient_id.in_(patient_ids),
            )
            .group_by(PatientEarnedEntry.patient_id)
        )
        earned_per_patient: dict[UUID, Decimal] = dict(earned_rows.all())

        on_account_per_patient = await PaymentReadService.on_account_balances(
            db, clinic_id, patient_ids
        )

        out: dict[UUID, PatientSummaryByIds] = {}
        for pid in patient_ids:
            paid = paid_per_patient.get(pid, Decimal("0"))
            refunded = refunded_per_patient.get(pid, Decimal("0"))
            earned = earned_per_patient.get(pid, Decimal("0"))
            net_paid = paid - refunded
            debt = max(Decimal("0"), earned - net_paid)
            out[pid] = PatientSummaryByIds(
                total_paid=net_paid,
                debt=debt,
                on_account_balance=on_account_per_patient.get(pid, Decimal("0")),
                credit=max(Decimal("0"), net_paid - earned),
            )
        return out

    @staticmethod
    async def budget_ids_by_payment_status(
        db: AsyncSession,
        clinic_id: UUID,
        statuses: list[Literal["unpaid", "partial", "paid"]],
        *,
        patient_id: UUID | None = None,
        assigned_professional_id: UUID | None = None,
        budget_statuses: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        expired: bool | None = None,
        search: str | None = None,
        valid_until_before: date | None = None,
        valid_until_after: date | None = None,
        cap: int = _FILTER_IDS_CAP,
    ) -> tuple[list[UUID], bool]:
        """Return budget ids whose payment status is in ``statuses``.

        Reads ``Budget.total`` / ``Budget.status`` (legal cross-read since
        budget ∈ payments.depends) and the allocations net of refunds
        (``net_allocations``, #1030) and combines them per budget, the
        same way ``summaries_by_budgets`` does. Off-books safe: never
        touches invoice tables. The budget list's own filters
        (``patient_id``, ``assigned_professional_id``, ``budget_statuses``
        — workflow status, OR-ed — dates, validity and search) narrow the
        set before the cap, so the caller's other list filters do not lose
        older matches behind newer ones (#1487, #1542). They come from
        ``BudgetService.list_filter_conditions``, the list's own
        definition, so the two cannot drift apart.
        """
        if not statuses:
            return [], False

        # Per-budget collected, joined to budgets for total + filters.
        net = net_allocations(clinic_id)
        alloc_subq = (
            select(
                net.c.budget_id.label("budget_id"),
                func.coalesce(func.sum(net.c.net), Decimal("0")).label("collected"),
            )
            .where(net.c.target_type == "budget", net.c.budget_id.isnot(None))
            .group_by(net.c.budget_id)
            .subquery()
        )

        # Classify every budget in SQL, filter by status, and only then
        # apply the cap (#1459). Capping before classifying looked at the
        # newest cap+1 budgets only, so older paid/partial budgets were
        # dropped with ``truncated=false``.
        collected = func.coalesce(alloc_subq.c.collected, Decimal("0"))
        total = func.coalesce(Budget.total, Decimal("0"))
        status_expr = case(
            (collected <= 0, literal("unpaid")),
            (and_(collected >= total, total > 0), literal("paid")),
            else_=literal("partial"),
        )

        budget_conditions = await BudgetService.list_filter_conditions(
            db,
            clinic_id,
            patient_id=patient_id,
            status=list(budget_statuses) if budget_statuses else None,
            assigned_professional_id=assigned_professional_id,
            date_from=date_from,
            date_to=date_to,
            expired=expired,
            search=search,
            valid_until_before=valid_until_before,
            valid_until_after=valid_until_after,
        )
        query = (
            select(Budget.id)
            .outerjoin(alloc_subq, alloc_subq.c.budget_id == Budget.id)
            .where(*budget_conditions, status_expr.in_(list(statuses)))
            .order_by(Budget.created_at.desc(), Budget.id)
        )

        # Over-fetch matches by one to know whether to set ``truncated``.
        rows = (await db.execute(query.limit(cap + 1))).scalars().all()
        truncated = len(rows) > cap
        return list(rows[:cap]), truncated

    @staticmethod
    async def patient_ids_with_debt(
        db: AsyncSession,
        clinic_id: UUID,
        min_debt: Decimal = Decimal("0.01"),
        cap: int = _FILTER_IDS_CAP,
    ) -> tuple[list[UUID], bool]:
        """Return patient ids whose ``earned − net_paid >= min_debt``.

        Off-books safe: debt is computed from the earned ledger and the
        net-of-refunds payment sum, exactly like
        ``LedgerService.get_patient_ledger.clinic_receivable``. Never
        joined to invoice tables.
        """
        # Per-patient aggregates (one pass each, hash-joined in Python —
        # same shape as PaymentReportsService._patient_totals).
        paid_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
            )
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        paid_per_patient: dict[UUID, Decimal] = dict(paid_rows.all())

        refunded_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
            )
            .join(Refund, Refund.payment_id == Payment.id)
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        refunded_per_patient: dict[UUID, Decimal] = dict(refunded_rows.all())

        earned_rows = await db.execute(
            select(
                PatientEarnedEntry.patient_id,
                func.coalesce(func.sum(PatientEarnedEntry.amount), Decimal("0")),
            )
            .where(PatientEarnedEntry.clinic_id == clinic_id)
            .group_by(PatientEarnedEntry.patient_id)
        )
        earned_per_patient: dict[UUID, Decimal] = dict(earned_rows.all())

        ids: list[UUID] = []
        truncated = False
        # Patients with earned > 0 are the only ones that could possibly
        # have debt (debt = max(0, earned - net_paid)).
        for pid, earned in earned_per_patient.items():
            net_paid = paid_per_patient.get(pid, Decimal("0")) - refunded_per_patient.get(
                pid, Decimal("0")
            )
            debt = earned - net_paid
            if debt >= min_debt:
                if len(ids) >= cap:
                    truncated = True
                    break
                ids.append(pid)
        return ids, truncated


# --- Ledger -----------------------------------------------------------


class LedgerService:
    """Patient-level KPIs + chronological timeline."""

    @staticmethod
    async def reassign_session_performer(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
        treatment_id: UUID,
        source_session_id: UUID,
        new_performed_by: UUID,
        changed_by: UUID,
        batch_id: UUID,
    ) -> bool | None:
        """Correct one session for a validated professional. None means missing, False means unchanged."""
        entry = await db.scalar(
            select(PatientEarnedEntry)
            .where(
                PatientEarnedEntry.clinic_id == clinic_id,
                PatientEarnedEntry.patient_id == patient_id,
                PatientEarnedEntry.treatment_id == treatment_id,
                PatientEarnedEntry.source_session_id == source_session_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if entry is None:
            return None
        previous = entry.professional_id
        if previous == new_performed_by:
            return False
        entry.professional_id = new_performed_by
        await db.flush()
        users = await db.scalars(
            select(User)
            .join(ClinicMembership, ClinicMembership.user_id == User.id)
            .where(
                ClinicMembership.clinic_id == clinic_id,
                User.id.in_([previous, new_performed_by, changed_by]),
            )
        )
        names = {user.id: user.full_name.strip() for user in users}
        await event_bus.publish(
            EventType.PAYMENTS_SESSION_PERFORMER_CHANGED,
            {
                "clinic_id": str(clinic_id),
                "patient_id": str(patient_id),
                "treatment_id": str(treatment_id),
                "source_session_id": str(source_session_id),
                "batch_id": str(batch_id),
                "old_performed_by": str(previous) if previous else None,
                "new_performed_by": str(new_performed_by),
                "old_performed_by_name": names.get(previous),
                "new_performed_by_name": names.get(new_performed_by),
                "changed_by": str(changed_by),
                "changed_by_name": names.get(changed_by),
                "occurred_at": datetime.now(UTC).isoformat(),
            },
            db=db,
        )
        return True

    @staticmethod
    async def get_patient_ledger(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID, currency: str
    ) -> PatientLedger:
        total_paid_row = await db.execute(
            select(
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
            ).where(Payment.clinic_id == clinic_id, Payment.patient_id == patient_id)
        )
        total_paid: Decimal = total_paid_row.scalar_one()

        total_refunded_row = await db.execute(
            select(func.coalesce(func.sum(Refund.amount), Decimal("0")))
            .join(Payment, Payment.id == Refund.payment_id)
            .where(Payment.clinic_id == clinic_id, Payment.patient_id == patient_id)
        )
        total_refunded: Decimal = total_refunded_row.scalar_one()

        net_paid = total_paid - total_refunded

        total_earned_row = await db.execute(
            select(func.coalesce(func.sum(PatientEarnedEntry.amount), Decimal("0"))).where(
                PatientEarnedEntry.clinic_id == clinic_id,
                PatientEarnedEntry.patient_id == patient_id,
            )
        )
        total_earned: Decimal = total_earned_row.scalar_one()

        balances = await PaymentReadService.on_account_balances(db, clinic_id, [patient_id])
        on_account_balance = balances.get(patient_id, Decimal("0"))

        timeline = await LedgerService._build_timeline(db, clinic_id, patient_id)

        return PatientLedger(
            patient_id=patient_id,
            currency=currency,
            total_paid=net_paid,
            total_earned=total_earned,
            patient_credit=max(Decimal("0"), net_paid - total_earned),
            clinic_receivable=max(Decimal("0"), total_earned - net_paid),
            on_account_balance=on_account_balance,
            timeline=timeline,
        )

    @staticmethod
    async def _build_timeline(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[LedgerEntry]:
        entries: list[LedgerEntry] = []
        zone = await clinic_zone_for(db, clinic_id)

        # Payments. ``payment_date`` is the clinic's calendar day: anchor it at
        # the clinic's midnight. UTC midnight is the evening before in every
        # zone behind UTC, so the panel showed the payment a day early.
        result = await db.execute(
            select(Payment)
            .where(Payment.clinic_id == clinic_id, Payment.patient_id == patient_id)
            .order_by(Payment.payment_date)
        )
        for p in result.scalars().all():
            entries.append(
                LedgerEntry(
                    entry_type="payment",
                    occurred_at=datetime.combine(p.payment_date, datetime.min.time(), tzinfo=zone),
                    amount=p.amount,
                    reference_id=p.id,
                    description=p.method,
                )
            )

        # Refunds
        result = await db.execute(
            select(Refund)
            .join(Payment, Payment.id == Refund.payment_id)
            .where(Payment.clinic_id == clinic_id, Payment.patient_id == patient_id)
        )
        for r in result.scalars().all():
            entries.append(
                LedgerEntry(
                    entry_type="refund",
                    occurred_at=r.refunded_at,
                    amount=-r.amount,
                    reference_id=r.id,
                    description=r.reason_code,
                )
            )

        # Earned — enriched with treatment + catalog + performer data
        # in one round-trip so the patient timeline can show "Empaste
        # composite · realizado · Dra. García" instead of the bare
        # ``source_event`` string. Raw text() keeps the payments
        # module's CLAUDE.md contract (no Python imports from
        # ``odontogram`` / ``treatment_plan`` / ``auth``); we read the
        # shared tables via SQL only.
        from sqlalchemy import text

        result = await db.execute(
            text(
                """
                SELECT pe.id, pe.amount, pe.performed_at, pe.source_event,
                       pe.description AS row_description,
                       pe.treatment_id, pe.professional_id,
                       t.status AS treatment_status,
                       ci.names AS catalog_names,
                       u.first_name AS prof_first_name,
                       u.last_name AS prof_last_name
                FROM patient_earned_entries pe
                LEFT JOIN treatments t ON t.id = pe.treatment_id
                LEFT JOIN treatment_catalog_items ci ON ci.id = pe.catalog_item_id
                LEFT JOIN users u ON u.id = pe.professional_id
                WHERE pe.clinic_id = :clinic_id AND pe.patient_id = :patient_id
                """
            ),
            {"clinic_id": str(clinic_id), "patient_id": str(patient_id)},
        )
        for row in result.mappings():
            catalog_names = row["catalog_names"] or {}
            # Catalog names are stored as i18n JSONB; resolve through the
            # shared priority chain (es → en → … → any non-empty).
            treatment_name: str | None = None
            if isinstance(catalog_names, dict):
                treatment_name = catalog_name(catalog_names)
            prof_first = row["prof_first_name"] or ""
            prof_last = row["prof_last_name"] or ""
            prof_name = f"{prof_first} {prof_last}".strip() or None
            # Display label fallback chain: catalog name (joined) →
            # snapshot ``description`` (writer-supplied human label,
            # e.g. multi-session label or migration debt context) →
            # bare ``source_event`` so the row is never label-less.
            display_description = treatment_name or row["row_description"] or row["source_event"]
            entries.append(
                LedgerEntry(
                    entry_type="earned",
                    occurred_at=row["performed_at"],
                    amount=row["amount"],
                    reference_id=row["id"],
                    description=display_description,
                    treatment_id=row["treatment_id"],
                    treatment_name=treatment_name,
                    treatment_status=row["treatment_status"],
                    professional_id=row["professional_id"],
                    professional_name=prof_name,
                )
            )

        entries.sort(key=lambda x: x.occurred_at)
        return entries

    @staticmethod
    async def compute_pending_charges(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[dict]:
        """Return earned entries that are not yet covered by net payments.

        FIFO virtual settle: walk earned entries in chronological order,
        deduct net paid; whatever remains uncovered is the patient's
        outstanding balance. No FK between Payment and earned entries —
        the order alone implies the assignment. Reception uses this
        directly from the patient "Pagos" tab to know what to charge
        when the patient leaves the box.
        """
        total_paid_row = await db.execute(
            select(func.coalesce(func.sum(Payment.amount), Decimal("0"))).where(
                Payment.clinic_id == clinic_id, Payment.patient_id == patient_id
            )
        )
        total_refunded_row = await db.execute(
            select(func.coalesce(func.sum(Refund.amount), Decimal("0")))
            .join(Payment, Payment.id == Refund.payment_id)
            .where(Payment.clinic_id == clinic_id, Payment.patient_id == patient_id)
        )
        net_paid = total_paid_row.scalar_one() - total_refunded_row.scalar_one()

        result = await db.execute(
            select(PatientEarnedEntry)
            .where(
                PatientEarnedEntry.clinic_id == clinic_id,
                PatientEarnedEntry.patient_id == patient_id,
            )
            .order_by(PatientEarnedEntry.performed_at)
        )
        earned = list(result.scalars().all())

        remaining = net_paid
        pending: list[dict] = []
        for entry in earned:
            if remaining >= entry.amount:
                remaining -= entry.amount
                continue
            # Partial cover: report the remainder so reception can charge it.
            unpaid = entry.amount - max(Decimal("0"), remaining)
            remaining = Decimal("0")
            pending.append(
                {
                    "entry_id": str(entry.id),
                    "treatment_id": str(entry.treatment_id),
                    "session_id": (
                        str(entry.source_session_id) if entry.source_session_id else None
                    ),
                    "description": entry.description,
                    "amount": str(unpaid),
                    "occurred_at": entry.performed_at.isoformat(),
                }
            )
        return pending


# --- Reports ----------------------------------------------------------


async def _clinic_day_range(
    db: AsyncSession, clinic_id: UUID, date_from: date, date_to: date
) -> tuple[datetime, datetime]:
    """Report window over a timestamp column, on the clinic's calendar days."""
    return clinic_day_range(await clinic_zone_for(db, clinic_id), date_from, date_to)


# Upper bound on the points /reports/trends returns: every bucket in the
# range is listed, so an unbounded day range would build a huge response.
# Ten years by day; any range a clinic charts fits at week/month/year.
MAX_TREND_BUCKETS = 3660


class PaymentReportsService:
    """Clinic-wide payment reports.

    Aggregations are paginated/bounded by the date range — never scan
    unbounded. Indexes ``idx_payments_clinic_date`` /
    ``idx_refund_clinic_date`` / ``idx_earned_clinic_performed``
    support the where-clauses.
    """

    @staticmethod
    async def summary(
        db: AsyncSession,
        clinic_id: UUID,
        currency: str,
        date_from: date,
        date_to: date,
    ) -> PaymentsSummary:
        # Refunds are instants; cut them on the clinic's days like payment_date.
        dt_from, dt_to = await _clinic_day_range(db, clinic_id, date_from, date_to)

        # Collected (gross)
        result = await db.execute(
            select(
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
                func.count(Payment.id),
            ).where(
                Payment.clinic_id == clinic_id,
                Payment.payment_date >= date_from,
                Payment.payment_date <= date_to,
            )
        )
        total_collected, payment_count = result.one()

        # Refunded
        result = await db.execute(
            select(
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
                func.count(Refund.id),
            ).where(
                Refund.clinic_id == clinic_id,
                Refund.refunded_at >= dt_from,
                Refund.refunded_at < dt_to,
            )
        )
        total_refunded, refund_count = result.one()

        # Patient credit / clinic receivable totals — sum across patients
        # who fall on each side of the (paid − earned) inequality.
        # Implemented in app code from per-patient aggregates.
        patient_credit_total, clinic_receivable_total = await PaymentReportsService._patient_totals(
            db, clinic_id
        )

        net = total_collected - total_refunded
        refund_ratio = float(total_refunded / total_collected) if total_collected else 0.0

        return PaymentsSummary(
            period_start=date_from,
            period_end=date_to,
            currency=currency,
            total_collected=total_collected,
            total_refunded=total_refunded,
            net_collected=net,
            patient_credit_total=patient_credit_total,
            clinic_receivable_total=clinic_receivable_total,
            refund_ratio=refund_ratio,
            payment_count=payment_count,
            refund_count=refund_count,
        )

    @staticmethod
    async def _patient_totals(db: AsyncSession, clinic_id: UUID) -> tuple[Decimal, Decimal]:
        """Sum per-patient credit and receivable across the clinic.

        Computed via Python aggregation over per-patient subtotals to
        avoid a heavier window query — clinic-scale row counts make this
        cheap and avoids SQL portability concerns.
        """
        paid_by_patient = await db.execute(
            select(Payment.patient_id, func.coalesce(func.sum(Payment.amount), Decimal("0")))
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        paid = dict(paid_by_patient.all())

        refunded_by_patient = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
            )
            .join(Refund, Refund.payment_id == Payment.id)
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        refunded = dict(refunded_by_patient.all())

        earned_by_patient = await db.execute(
            select(
                PatientEarnedEntry.patient_id,
                func.coalesce(func.sum(PatientEarnedEntry.amount), Decimal("0")),
            )
            .where(PatientEarnedEntry.clinic_id == clinic_id)
            .group_by(PatientEarnedEntry.patient_id)
        )
        earned = dict(earned_by_patient.all())

        patient_credit = Decimal("0")
        clinic_receivable = Decimal("0")
        patient_ids = set(paid.keys()) | set(earned.keys())
        for pid in patient_ids:
            net_paid = paid.get(pid, Decimal("0")) - refunded.get(pid, Decimal("0"))
            net_earned = earned.get(pid, Decimal("0"))
            if net_paid > net_earned:
                patient_credit += net_paid - net_earned
            elif net_earned > net_paid:
                clinic_receivable += net_earned - net_paid

        return patient_credit, clinic_receivable

    @staticmethod
    async def by_method(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[MethodBreakdown]:
        result = await db.execute(
            select(
                Payment.method,
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
                func.count(Payment.id),
            )
            .where(
                Payment.clinic_id == clinic_id,
                Payment.payment_date >= date_from,
                Payment.payment_date <= date_to,
            )
            .group_by(Payment.method)
            .order_by(desc(func.sum(Payment.amount)))
        )
        return [MethodBreakdown(method=row[0], total=row[1], count=row[2]) for row in result.all()]

    @staticmethod
    async def by_professional(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[ProfessionalBreakdown]:
        """Earned breakdown by professional (using earned ledger)."""
        dt_from, dt_to = await _clinic_day_range(db, clinic_id, date_from, date_to)
        result = await db.execute(
            select(
                PatientEarnedEntry.professional_id,
                func.coalesce(func.sum(PatientEarnedEntry.amount), Decimal("0")),
                func.count(PatientEarnedEntry.id),
            )
            .where(
                PatientEarnedEntry.clinic_id == clinic_id,
                PatientEarnedEntry.performed_at >= dt_from,
                PatientEarnedEntry.performed_at < dt_to,
            )
            .group_by(PatientEarnedEntry.professional_id)
        )
        rows = list(result.all())
        prof_ids = [r[0] for r in rows if r[0] is not None]
        names: dict[UUID, str] = {}
        if prof_ids:
            users_result = await db.execute(select(User).where(User.id.in_(prof_ids)))
            for u in users_result.scalars():
                names[u.id] = f"{u.first_name} {u.last_name}".strip()
        return [
            ProfessionalBreakdown(
                professional_id=row[0],
                professional_name=names.get(row[0]) if row[0] else None,
                total_earned=row[1],
                count=row[2],
            )
            for row in rows
        ]

    @staticmethod
    async def aging_receivables(
        db: AsyncSession,
        clinic_id: UUID,
        currency: str,
    ) -> AgingBuckets:
        """Bucket clinic_receivable per patient by oldest unpaid earned entry.

        For each patient with ``earned > paid``, apply the net paid amount
        to the earned entries oldest first and bucket by the age (in clinic
        days) of the first entry it does not fully cover. Receivable amount
        is ``earned − paid`` for that patient (positive only).
        """
        # Per-patient net paid (paid − refunded)
        paid_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Payment.amount), Decimal("0")),
            )
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        paid_per_patient = dict(paid_rows.all())

        refund_rows = await db.execute(
            select(
                Payment.patient_id,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
            )
            .join(Refund, Refund.payment_id == Payment.id)
            .where(Payment.clinic_id == clinic_id)
            .group_by(Payment.patient_id)
        )
        refunded_per_patient = dict(refund_rows.all())

        # Earned entries oldest first: what the patient paid covers the
        # oldest work first, so the age is the first entry it doesn't cover.
        earned_rows = await db.execute(
            select(
                PatientEarnedEntry.patient_id,
                PatientEarnedEntry.amount,
                PatientEarnedEntry.performed_at,
            )
            .where(PatientEarnedEntry.clinic_id == clinic_id)
            .order_by(PatientEarnedEntry.performed_at, PatientEarnedEntry.id)
        )
        earned_per_patient: dict[UUID, list[tuple[Decimal, datetime]]] = defaultdict(list)
        for pid, amount, performed_at in earned_rows.all():
            earned_per_patient[pid].append((amount, performed_at))

        zone = await clinic_zone_for(db, clinic_id)
        today = await clinic_today_for(db, clinic_id)
        buckets_data: dict[str, dict[str, object]] = {
            "0-30": {"total": Decimal("0"), "patients": set()},
            "31-60": {"total": Decimal("0"), "patients": set()},
            "61-90": {"total": Decimal("0"), "patients": set()},
            "90+": {"total": Decimal("0"), "patients": set()},
        }

        for pid, entries in earned_per_patient.items():
            net_paid = paid_per_patient.get(pid, Decimal("0")) - refunded_per_patient.get(
                pid, Decimal("0")
            )
            receivable = sum((amount for amount, _ in entries), Decimal("0")) - net_paid
            if receivable <= 0:
                continue

            # Oldest entry the net paid amount does not fully cover (FIFO).
            covered = net_paid
            oldest_unpaid_at = entries[-1][1]
            for amount, performed_at in entries:
                if covered < amount:
                    oldest_unpaid_at = performed_at
                    break
                covered -= amount
            # ``performed_at`` is an instant; age it on the clinic's calendar.
            age_days = (today - oldest_unpaid_at.astimezone(zone).date()).days
            if age_days <= 30:
                key = "0-30"
            elif age_days <= 60:
                key = "31-60"
            elif age_days <= 90:
                key = "61-90"
            else:
                key = "90+"

            buckets_data[key]["total"] = buckets_data[key]["total"] + receivable
            buckets_data[key]["patients"].add(pid)  # type: ignore[union-attr]

        return AgingBuckets(
            currency=currency,
            buckets=[
                AgingBucket(
                    label=label,
                    total=data["total"],  # type: ignore[arg-type]
                    patient_count=len(data["patients"]),  # type: ignore[arg-type]
                )
                for label, data in buckets_data.items()
            ],
        )

    @staticmethod
    async def refunds_report(
        db: AsyncSession,
        clinic_id: UUID,
        currency: str,
        date_from: date,
        date_to: date,
    ) -> RefundsReport:
        dt_from, dt_to = await _clinic_day_range(db, clinic_id, date_from, date_to)

        # By reason
        by_reason_rows = await db.execute(
            select(
                Refund.reason_code,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
                func.count(Refund.id),
            )
            .where(
                Refund.clinic_id == clinic_id,
                Refund.refunded_at >= dt_from,
                Refund.refunded_at < dt_to,
            )
            .group_by(Refund.reason_code)
            .order_by(desc(func.sum(Refund.amount)))
        )
        by_reason = [
            {"reason_code": row[0], "total": row[1], "count": row[2]}
            for row in by_reason_rows.all()
        ]

        # By method
        by_method_rows = await db.execute(
            select(
                Refund.method,
                func.coalesce(func.sum(Refund.amount), Decimal("0")),
                func.count(Refund.id),
            )
            .where(
                Refund.clinic_id == clinic_id,
                Refund.refunded_at >= dt_from,
                Refund.refunded_at < dt_to,
            )
            .group_by(Refund.method)
        )
        by_method = [
            MethodBreakdown(method=row[0], total=row[1], count=row[2])
            for row in by_method_rows.all()
        ]

        total_refunded = sum((r["total"] for r in by_reason), Decimal("0"))

        # Compare against gross collected in period for ratio
        collected_row = await db.execute(
            select(func.coalesce(func.sum(Payment.amount), Decimal("0"))).where(
                Payment.clinic_id == clinic_id,
                Payment.payment_date >= date_from,
                Payment.payment_date <= date_to,
            )
        )
        total_collected: Decimal = collected_row.scalar_one()
        refund_ratio = float(total_refunded / total_collected) if total_collected else 0.0

        return RefundsReport(
            period_start=date_from,
            period_end=date_to,
            currency=currency,
            total_refunded=total_refunded,
            refund_ratio=refund_ratio,
            by_reason=by_reason,
            by_method=by_method,
        )

    @staticmethod
    async def trends(
        db: AsyncSession,
        clinic_id: UUID,
        currency: str,
        date_from: date,
        date_to: date,
        granularity: str,
    ) -> PaymentsTrends:
        # Compute bucket starts in Python from raw rows; portable across
        # SQL dialects and avoids dialect-specific date_trunc usage.
        def bucket(d: date) -> date:
            if granularity == "week":
                return d - timedelta(days=d.weekday())
            if granularity == "month":
                return d.replace(day=1)
            if granularity == "year":
                return d.replace(month=1, day=1)
            return d

        def next_bucket(b: date) -> date:
            if granularity == "week":
                return b + timedelta(days=7)
            if granularity == "month":
                return (b.replace(day=28) + timedelta(days=4)).replace(day=1)
            if granularity == "year":
                return b.replace(year=b.year + 1)
            return b + timedelta(days=1)

        # Every bucket in the range comes back, empty ones as zero: the
        # charts and sparklines place points by index, so a skipped day
        # would close the gap and space the rest evenly (#1317). Buckets
        # are clinic calendar dates, so stepping them never meets DST.
        first = bucket(date_from)
        if date_to < first:
            count = 0
        elif granularity == "week":
            count = (date_to - first).days // 7 + 1
        elif granularity == "month":
            count = (date_to.year - first.year) * 12 + date_to.month - first.month + 1
        elif granularity == "year":
            count = date_to.year - first.year + 1
        else:
            count = (date_to - first).days + 1
        if count > MAX_TREND_BUCKETS:
            raise ValueError(
                f"Range spans {count} {granularity} buckets; "
                f"the maximum is {MAX_TREND_BUCKETS}. Use a coarser granularity."
            )

        zone = await clinic_zone_for(db, clinic_id)
        dt_from, dt_to = clinic_day_range(zone, date_from, date_to)
        coll_rows = await db.execute(
            select(Payment.payment_date, Payment.amount).where(
                Payment.clinic_id == clinic_id,
                Payment.payment_date >= date_from,
                Payment.payment_date <= date_to,
            )
        )
        refunds_rows = await db.execute(
            select(Refund.refunded_at, Refund.amount).where(
                Refund.clinic_id == clinic_id,
                Refund.refunded_at >= dt_from,
                Refund.refunded_at < dt_to,
            )
        )

        agg: dict[date, dict[str, Decimal]] = defaultdict(
            lambda: {"collected": Decimal("0"), "refunded": Decimal("0")}
        )
        for dt, amount in coll_rows.all():
            agg[bucket(dt)]["collected"] += amount
        for refunded_at, amount in refunds_rows.all():
            agg[bucket(refunded_at.astimezone(zone).date())]["refunded"] += amount

        points: list[TrendPoint] = []
        b = first
        for i in range(count):
            v = agg.get(b)
            collected = v["collected"] if v else Decimal("0")
            refunded = v["refunded"] if v else Decimal("0")
            points.append(
                TrendPoint(
                    bucket_start=b,
                    collected=collected,
                    refunded=refunded,
                    net=collected - refunded,
                )
            )
            if i < count - 1:
                b = next_bucket(b)

        return PaymentsTrends(
            granularity=granularity,  # type: ignore[arg-type]
            currency=currency,
            points=points,
        )
