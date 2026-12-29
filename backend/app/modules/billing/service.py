"""Billing module service layer - business logic."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import Date, String, Subquery, case, cast, desc, exists, func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload, selectinload

from app.core.i18n_names import catalog_name
from app.core.list_query import parse_sort
from app.core.text_search import fold_contains
from app.core.utils.dates import clinic_today_for
from app.modules.budget.pricing import check_percentage_cap
from app.modules.payments.models import Payment as PaymentModel
from app.modules.payments.models import PaymentAllocation as PaymentAllocationModel
from app.modules.payments.models import Refund as RefundModel

from .hooks import BillingHookRegistry
from .models import (
    Invoice,
    InvoiceHistory,
    InvoiceItem,
    InvoicePayment,
    InvoiceSeries,
    InvoiceSeriesHistory,
)

# Public sort field → SQL column. balance_due is computed (not stored), so
# it is handled apart (``_BALANCE_SORT``) instead of living in this list.
# ``date`` is the date the lists show: the issue date, or the creation date
# for drafts. ``status`` follows the workflow, not the alphabet.
_INVOICE_DISPLAY_DATE = func.coalesce(Invoice.issue_date, cast(Invoice.created_at, Date))
_INVOICE_SORT_ALLOW = {
    "date": _INVOICE_DISPLAY_DATE,
    "status": case(
        {
            "draft": 0,
            "issued": 1,
            "partial": 2,
            "paid": 3,
            "cancelled": 4,
            "voided": 5,
        },
        value=Invoice.status,
        else_=6,
    ),
    "issue_date": Invoice.issue_date,
    "due_date": Invoice.due_date,
    "total": Invoice.total,
    "created_at": Invoice.created_at,
    "invoice_number": Invoice.invoice_number,
}
_INVOICE_SORT_DEFAULT = "created_at:desc"
_BALANCE_SORT = "balance_due"

_ZERO = Decimal("0.00")
_CENT = Decimal("0.01")
_PRICE_TOLERANCE = Decimal("0.005")
_LIVE_CREDIT_NOTE_EXCLUDED_STATUSES = ("draft", "cancelled", "voided")
_TERMINAL_BUDGET_STATUSES = frozenset({"cancelled", "rejected", "expired"})


def credited_totals_subquery(clinic_id: UUID | None = None) -> Subquery:
    """Subquery with ``(clinic_id, invoice_id, credited_total)`` for live credit notes.

    ``credited_total`` is a positive ``Decimal`` (``-SUM(credit_note.total)``)
    covering every credit note targeting an original invoice whose status is
    outside ``("draft", "cancelled", "voided")`` and ``deleted_at IS NULL``.
    Shared by ``compute_credited_totals``, ``open_receivables``,
    ``open_receivable_conditions``, and ``overdue_invoice_conditions`` so every
    billing and report surface uses one definition (#1312, #1844).
    """
    credit_note = aliased(Invoice)
    conditions = [
        credit_note.credit_note_for_id.is_not(None),
        credit_note.status.notin_(_LIVE_CREDIT_NOTE_EXCLUDED_STATUSES),
        credit_note.deleted_at.is_(None),
    ]
    if clinic_id is not None:
        conditions.append(credit_note.clinic_id == clinic_id)
    return (
        select(
            credit_note.clinic_id.label("clinic_id"),
            credit_note.credit_note_for_id.label("invoice_id"),
            (-func.sum(credit_note.total)).label("credited_total"),
        )
        .where(*conditions)
        .group_by(credit_note.clinic_id, credit_note.credit_note_for_id)
        .subquery()
    )


def not_fully_credited_condition():
    """SQL condition excluding invoices fully covered by live credit notes (#1844)."""
    credited = credited_totals_subquery()
    return ~exists(
        select(1).where(
            credited.c.clinic_id == Invoice.clinic_id,
            credited.c.invoice_id == Invoice.id,
            Invoice.total > Decimal("0"),
            credited.c.credited_total >= Invoice.total,
        )
    )


def is_invoice_fully_credited(
    *,
    total: Decimal,
    credited_total: Decimal,
    is_historical: bool = False,
    credit_note_for_id: UUID | None = None,
) -> bool:
    """True when live credit notes cover the full positive total of an operational invoice."""
    if is_historical or credit_note_for_id is not None:
        return False
    return total > _ZERO and credited_total >= total


def open_receivable_conditions() -> tuple:
    """SQL conditions for an open receivable, the base of every overdue surface.

    Open receivable = still chasing payment (``issued``/``partial``), not
    imported history, not a credit note, and not fully credited by live credit
    notes. A credit note is issued with a 0-day term and stays ``issued`` with
    a negative total (it is a credit in the patient's favour, never a debt),
    and a rectified original stays ``issued`` in the DB for fiscal fidelity
    (#1090, #1201, #1844). The reports' aging buckets use this directly (they
    include not-yet-due invoices); ``overdue_invoice_conditions`` adds the
    due-date cut. Callers add ``clinic_id`` / ``deleted_at`` themselves.
    """
    return (
        Invoice.status.in_(["issued", "partial"]),
        Invoice.is_historical.is_(False),
        Invoice.credit_note_for_id.is_(None),
        not_fully_credited_condition(),
    )


def overdue_invoice_conditions(today: date) -> tuple:
    """SQL conditions for an overdue invoice, shared by every overdue surface.

    Overdue = an open receivable (``open_receivable_conditions``: chasing
    payment, not history, not a credit note, not fully credited, #1090, #1844)
    past its due date. Callers add ``clinic_id`` / ``deleted_at`` themselves.
    """
    return (
        *open_receivable_conditions(),
        Invoice.due_date < today,
    )


def open_receivables(clinic_id: UUID) -> Subquery:
    """The clinic's open receivables, each netted with its live credit notes.

    One row per invoice: ``id``, ``patient_id``, ``due_date`` and ``net``
    (invoice total less its live credit notes). Open = ``open_receivable_conditions``
    (issued or partial, not imported history, never a credit note, not fully
    credited, #1201, #1844); soft-deleted rows never count, and an invoice
    credited down to zero or below drops out. The aging buckets and the billing
    summary's ``total_pending`` both read this, so the two never disagree (#1312).
    Invoice axis only: the netting uses no payment data.
    """
    credited = credited_totals_subquery(clinic_id)
    net = Invoice.total - func.coalesce(credited.c.credited_total, Decimal("0"))
    return (
        select(
            Invoice.id,
            Invoice.patient_id,
            Invoice.due_date,
            net.label("net"),
        )
        .outerjoin(credited, credited.c.invoice_id == Invoice.id)
        .where(
            Invoice.clinic_id == clinic_id,
            *open_receivable_conditions(),
            Invoice.deleted_at.is_(None),
            net > 0,
        )
        .subquery()
    )


async def compute_credited_totals(
    db: AsyncSession, clinic_id: UUID, invoice_ids: Sequence[UUID]
) -> dict[UUID, Decimal]:
    """Batch helper returning ``{invoice_id: positive Decimal}`` of live credit notes.

    Sums ``-total`` of credit notes targeting each invoice whose status is
    outside ``("draft", "cancelled", "voided")`` and ``deleted_at IS NULL``,
    scoped to ``clinic_id`` via ``credited_totals_subquery``.
    """
    if not invoice_ids:
        return {}
    unique_ids = list(dict.fromkeys(invoice_ids))
    totals: dict[UUID, Decimal] = dict.fromkeys(unique_ids, _ZERO)
    credited = credited_totals_subquery(clinic_id)
    rows = await db.execute(
        select(credited.c.invoice_id, credited.c.credited_total).where(
            credited.c.invoice_id.in_(unique_ids)
        )
    )
    for invoice_id, credited_total in rows.all():
        amount = (credited_total or _ZERO).quantize(_CENT, rounding=ROUND_HALF_UP)
        totals[invoice_id] = max(_ZERO, amount)
    return totals


# --- VAT legal notes for the invoice PDF -----------------------------------


async def vat_legal_notes_for_invoice(
    db: AsyncSession, clinic_id: UUID, invoice: Invoice
) -> list[str]:
    """Distinct ``VatType.legal_note`` texts for the invoice's lines.

    Statutory clauses the PDF must print — e.g. the Spanish dental
    exemption (art. 20.Uno.5º LIVA) carried by the exempt VAT type
    (#204). ``catalog`` is in ``manifest.depends``.
    """
    from app.modules.catalog.models import VatType

    vat_type_ids = {item.vat_type_id for item in invoice.items if item.vat_type_id}
    if not vat_type_ids:
        return []
    rows = await db.execute(
        select(VatType.legal_note)
        .where(
            VatType.clinic_id == clinic_id,
            VatType.id.in_(vat_type_ids),
            VatType.legal_note.is_not(None),
            VatType.legal_note != "",
        )
        .distinct()
        .order_by(VatType.legal_note)
    )
    return [row[0] for row in rows.all()]


# --- Invoice ↔ Payment computed summary -----------------------------------


async def compute_paid_summary(
    db: AsyncSession, clinic_id: UUID, invoice_id: UUID
) -> tuple[Decimal, Decimal]:
    """Return the operational payment summary for one invoice."""
    summaries = await compute_paid_summaries_for_invoices(db, clinic_id, [invoice_id])
    return summaries[invoice_id]


def split_refund(
    refund: Decimal, payment_amount: Decimal, links: Sequence[tuple[UUID, Decimal]]
) -> dict[UUID, Decimal]:
    """Split a refunded amount of a payment over its invoice links, in cents (#1315).

    Each link carries its share of the payment (``link amount / payment
    amount``). Rounding every share on its own lost or invented cents: a
    50.00 refund over three thirds became 16.67 × 3. Shares are instead
    the steps of the rounded running total (ROUND_HALF_UP), so they add up
    to ``refund`` exactly when the links cover the whole payment, and to
    the rounded share of the links otherwise (the rest stays with the
    unimputed part of the payment). Never above a link's own amount.

    ``links`` is ``(link_id, amount)`` in a stable order, oldest link first
    (``created_at, id``): a link added later never moves the cents of the
    earlier ones. Several refunds go through ``allocate_refunds``, which
    splits their running total, not each refund on its own.
    """
    if not payment_amount or payment_amount <= 0:
        return {link_id: Decimal("0.00") for link_id, _ in links}
    shares: dict[UUID, Decimal] = {}
    running = Decimal("0")
    allocated = Decimal("0.00")
    for link_id, amount in links:
        running += amount
        target = (refund * running / payment_amount).quantize(_CENT, rounding=ROUND_HALF_UP)
        shares[link_id] = shares.get(link_id, Decimal("0.00")) + target - allocated
        allocated = target
    return shares


def allocate_refunds(
    refunds: Sequence[tuple[UUID, Decimal]],
    payment_amount: Decimal,
    links: Sequence[tuple[UUID, Decimal]],
) -> dict[UUID, dict[UUID, Decimal]]:
    """``{link_id: {refund_id: share}}`` for the refunds of one payment.

    ``refunds`` in the order they happened (``refunded_at, id``). Splitting
    each refund on its own lets the half-up cent land on the same early link
    every time, so a payment refunded in parts drifted: a fully refunded
    invoice showed -0.01 paid. Each link's running total is instead
    ``split_refund`` of the refunds' running total, so after a full refund
    every link is back to zero. A refund's shares are the steps of that
    total, never negative: where a step would be -0.01 the link keeps its
    cent and the largest share of that refund gives it up, so the shares of
    every refund still add up to it.
    """
    given = {link_id: Decimal("0.00") for link_id, _ in links}
    result: dict[UUID, dict[UUID, Decimal]] = {link_id: {} for link_id in given}
    refunded = Decimal("0")
    for refund_id, amount in refunds:
        refunded += amount
        target = split_refund(refunded, payment_amount, links)
        step = {link_id: target[link_id] - given[link_id] for link_id in given}
        debt = sum((-v for v in step.values() if v < 0), Decimal("0"))
        step = {link_id: max(v, Decimal("0.00")) for link_id, v in step.items()}
        order = list(given)
        while debt > 0:
            link_id = max(order, key=lambda k: (step[k], -order.index(k)))
            take = min(debt, step[link_id])
            step[link_id] -= take
            debt -= take
        for link_id, share in step.items():
            given[link_id] += share
            result[link_id][refund_id] = share
    return result


async def refund_shares_for_payments(
    db: AsyncSession, clinic_id: UUID, payment_ids: Iterable[UUID]
) -> dict[UUID, dict[UUID, Decimal]]:
    """``{link_id: {refund_id: share}}`` for every invoice link of the payments.

    The split needs *all* links of a payment, not only those of the
    invoices on screen or in the export period, or the cents would land
    differently per caller. See ``allocate_refunds``.
    """
    payment_ids = list(set(payment_ids))
    if not payment_ids:
        return {}
    refund_rows = await db.execute(
        select(RefundModel.id, RefundModel.payment_id, RefundModel.amount)
        .where(RefundModel.clinic_id == clinic_id, RefundModel.payment_id.in_(payment_ids))
        .order_by(RefundModel.refunded_at, RefundModel.id)
    )
    refunds_by_payment: dict[UUID, list[tuple[UUID, Decimal]]] = {}
    for refund_id, payment_id, amount in refund_rows.all():
        refunds_by_payment.setdefault(payment_id, []).append((refund_id, amount))
    if not refunds_by_payment:
        return {}

    pay_rows = await db.execute(
        select(PaymentModel.id, PaymentModel.amount).where(
            PaymentModel.clinic_id == clinic_id, PaymentModel.id.in_(list(refunds_by_payment))
        )
    )
    payment_amount = dict(pay_rows.all())
    link_rows = await db.execute(
        select(InvoicePayment.id, InvoicePayment.payment_id, InvoicePayment.amount)
        .where(
            InvoicePayment.clinic_id == clinic_id,
            InvoicePayment.payment_id.in_(list(refunds_by_payment)),
        )
        .order_by(InvoicePayment.created_at, InvoicePayment.id)
    )
    links_by_payment: dict[UUID, list[tuple[UUID, Decimal]]] = {}
    for link_id, payment_id, amount in link_rows.all():
        links_by_payment.setdefault(payment_id, []).append((link_id, amount))

    result: dict[UUID, dict[UUID, Decimal]] = {}
    for payment_id, links in links_by_payment.items():
        full = payment_amount.get(payment_id, Decimal("0"))
        result.update(allocate_refunds(refunds_by_payment[payment_id], full, links))
    return result


def refund_predates_link(refund_created_at: datetime, link_created_at: datetime) -> bool:
    """A refund recorded before a link existed never passed through that invoice.

    The bridge sizes a link net of the refunds its payment already had
    (#1030), so a 500 invoice can carry a 1000 link of which 500 is the
    share of an earlier refund. That share is not money collected via the
    invoice: readers of a link's amount (reports, accounting export, the
    invoice's payment rows) take it off the link and show no refund for it.
    Refunds made after the link stay what they were: a collection that was
    later refunded.

    Compares when the rows were written (``created_at``), not the refund's
    ``refunded_at``: an imported or backdated refund recorded after the
    link still came out of money the invoice had collected.
    """
    return refund_created_at < link_created_at


async def imputed_link_amounts(
    db: AsyncSession,
    clinic_id: UUID,
    links: Iterable[tuple[UUID, UUID, Decimal, datetime]],
) -> dict[UUID, Decimal]:
    """``{link_id: amount}`` collected via the invoice, per ``(id, payment_id, amount, created_at)``.

    The link's amount less its share (``refund_shares_for_payments``) of
    the refunds that predate it (``refund_predates_link``).
    """
    links = list(links)
    shares = await refund_shares_for_payments(db, clinic_id, {link[1] for link in links})
    refund_ids = {refund_id for by_refund in shares.values() for refund_id in by_refund}
    recorded_at: dict[UUID, datetime] = {}
    if refund_ids:
        rows = await db.execute(
            select(RefundModel.id, RefundModel.created_at).where(
                RefundModel.clinic_id == clinic_id, RefundModel.id.in_(list(refund_ids))
            )
        )
        recorded_at = dict(rows.all())
    result: dict[UUID, Decimal] = {}
    for link_id, _payment_id, amount, created_at in links:
        prior = sum(
            (
                share
                for refund_id, share in shares.get(link_id, {}).items()
                if refund_predates_link(recorded_at[refund_id], created_at)
            ),
            Decimal("0"),
        )
        result[link_id] = amount - prior
    return result


class InvoiceNumberService:
    """Service for generating invoice numbers."""

    @staticmethod
    async def generate_number(
        db: AsyncSession,
        clinic_id: UUID,
        series_id: UUID,
        today: date | None = None,
    ) -> tuple[str, int, int]:
        """Generate the next invoice number for a series.

        Handles yearly reset if configured.

        Args:
            db: Database session
            clinic_id: Clinic ID
            series_id: Series ID
            today: The clinic's calendar date (``clinic_today``); its year
                goes into the number. Defaults to the server's date.

        Returns:
            Tuple of (invoice_number, sequential_number, fiscal_year). The
            sequential is unique per (series, fiscal_year): a
            ``reset_yearly`` series starts again at 1 each year.

        Example:
            "FAC-2024-0001", 1, 2024
        """
        # Get series with lock for update
        result = await db.execute(
            select(InvoiceSeries)
            .where(
                InvoiceSeries.id == series_id,
                InvoiceSeries.clinic_id == clinic_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        series = result.scalar_one_or_none()

        if not series:
            raise ValueError(f"Series {series_id} not found")

        if not series.is_active:
            raise ValueError(f"Series {series.prefix} is not active")

        current_year = (today or date.today()).year

        # Check for yearly reset
        if series.reset_yearly and series.last_reset_year != current_year:
            series.current_number = 0
            series.last_reset_year = current_year

        # Increment number
        series.current_number += 1
        sequential_number = series.current_number

        # Format invoice number
        invoice_number = f"{series.prefix}-{current_year}-{sequential_number:04d}"

        await db.flush()

        return invoice_number, sequential_number, current_year


class InvoiceSeriesService:
    """Service for invoice series management."""

    @staticmethod
    async def list_series(
        db: AsyncSession,
        clinic_id: UUID,
        series_type: str | None = None,
        active_only: bool = True,
    ) -> list[InvoiceSeries]:
        """List invoice series for a clinic."""
        query = select(InvoiceSeries).where(InvoiceSeries.clinic_id == clinic_id)

        if series_type:
            query = query.where(InvoiceSeries.series_type == series_type)

        if active_only:
            query = query.where(InvoiceSeries.is_active.is_(True))

        query = query.order_by(InvoiceSeries.series_type, InvoiceSeries.prefix)

        result = await db.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def get_default_series(
        db: AsyncSession,
        clinic_id: UUID,
        series_type: str,
    ) -> InvoiceSeries | None:
        """Get default series for a type."""
        result = await db.execute(
            select(InvoiceSeries).where(
                InvoiceSeries.clinic_id == clinic_id,
                InvoiceSeries.series_type == series_type,
                InvoiceSeries.is_default.is_(True),
                InvoiceSeries.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create_series(
        db: AsyncSession,
        clinic_id: UUID,
        data: dict,
    ) -> InvoiceSeries:
        """Create a new invoice series."""
        # If this is default, unset other defaults
        if data.get("is_default"):
            result = await db.execute(
                select(InvoiceSeries)
                .where(
                    InvoiceSeries.clinic_id == clinic_id,
                    InvoiceSeries.series_type == data["series_type"],
                    InvoiceSeries.is_default.is_(True),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            for other_series in result.scalars().all():
                other_series.is_default = False

        series = InvoiceSeries(
            clinic_id=clinic_id,
            prefix=data["prefix"],
            series_type=data["series_type"],
            description=data.get("description"),
            reset_yearly=data.get("reset_yearly", True),
            is_default=data.get("is_default", False),
            last_reset_year=date.today().year,
        )
        db.add(series)
        await db.flush()

        return series

    @staticmethod
    async def update_series(
        db: AsyncSession,
        series: InvoiceSeries,
        data: dict,
        changed_by: UUID | None = None,
        today: date | None = None,
    ) -> InvoiceSeries:
        """Update an invoice series.

        Args:
            today: The clinic's calendar date (``clinic_today``). Defaults to
                ``clinic_today_for`` the series' clinic.
        """
        previous_state = {
            "prefix": series.prefix,
            "description": series.description,
            "reset_yearly": series.reset_yearly,
            "is_default": series.is_default,
            "is_active": series.is_active,
        }

        # If setting as default, unset others
        if data.get("is_default") and not series.is_default:
            result = await db.execute(
                select(InvoiceSeries).where(
                    InvoiceSeries.clinic_id == series.clinic_id,
                    InvoiceSeries.series_type == series.series_type,
                    InvoiceSeries.is_default.is_(True),
                    InvoiceSeries.id != series.id,
                )
            )
            for other_series in result.scalars().all():
                other_series.is_default = False

        if "prefix" in data and data["prefix"] is not None:
            series.prefix = data["prefix"]
        if "description" in data:
            series.description = data["description"]
        if "reset_yearly" in data:
            if data["reset_yearly"] and not series.reset_yearly:
                # A continuous series' last_reset_year is stale (its creation
                # year), so generate_number would restart this year's count
                # mid-year and collide with numbers already issued (#1184).
                # The count carries on this year; the reset starts next January.
                if today is None:
                    today = await clinic_today_for(db, series.clinic_id)
                series.last_reset_year = today.year
            series.reset_yearly = data["reset_yearly"]
        if "is_default" in data:
            series.is_default = data["is_default"]
        if "is_active" in data:
            series.is_active = data["is_active"]

        await db.flush()

        # Log change if changed_by provided
        if changed_by:
            new_state = {
                "prefix": series.prefix,
                "description": series.description,
                "reset_yearly": series.reset_yearly,
                "is_default": series.is_default,
                "is_active": series.is_active,
            }
            await InvoiceSeriesHistoryService.add_entry(
                db,
                clinic_id=series.clinic_id,
                series_id=series.id,
                action="updated",
                changed_by=changed_by,
                previous_state=previous_state,
                new_state=new_state,
            )

        return series

    @staticmethod
    async def reset_series_counter(
        db: AsyncSession,
        series: InvoiceSeries,
        new_number: int,
        changed_by: UUID,
    ) -> InvoiceSeries:
        """Reset series counter to a new number.

        Validates that new_number > max(sequential_number) for invoices in this
        series — within the current year when the series resets yearly, since
        last year's sequentials no longer compete with this year's.
        """
        query = select(func.max(Invoice.sequential_number)).where(
            Invoice.series_id == series.id,
            Invoice.clinic_id == series.clinic_id,
        )
        if series.reset_yearly:
            query = query.where(Invoice.fiscal_year == series.last_reset_year)
        max_result = await db.execute(query)
        max_sequential = max_result.scalar() or 0

        if new_number <= max_sequential:
            raise ValueError(
                f"New number must be greater than {max_sequential} (highest existing invoice number)"
            )

        previous_number = series.current_number
        series.current_number = new_number

        await db.flush()

        # Log the reset
        await InvoiceSeriesHistoryService.add_entry(
            db,
            clinic_id=series.clinic_id,
            series_id=series.id,
            action="reset",
            changed_by=changed_by,
            previous_state={"current_number": previous_number},
            new_state={"current_number": new_number},
            notes=f"Counter reset from {previous_number} to {new_number}",
        )

        return series


class InvoiceSeriesHistoryService:
    """Service for invoice series audit log."""

    @staticmethod
    async def add_entry(
        db: AsyncSession,
        clinic_id: UUID,
        series_id: UUID,
        action: str,
        changed_by: UUID,
        previous_state: dict | None = None,
        new_state: dict | None = None,
        notes: str | None = None,
    ) -> InvoiceSeriesHistory:
        """Add a history entry for a series change."""
        entry = InvoiceSeriesHistory(
            clinic_id=clinic_id,
            series_id=series_id,
            action=action,
            changed_by=changed_by,
            changed_at=datetime.now(UTC),
            previous_state=previous_state,
            new_state=new_state,
            notes=notes,
        )
        db.add(entry)
        await db.flush()
        return entry

    @staticmethod
    async def list_history(
        db: AsyncSession,
        clinic_id: UUID,
        series_id: UUID,
    ) -> list[InvoiceSeriesHistory]:
        """List history entries for a series."""
        result = await db.execute(
            select(InvoiceSeriesHistory)
            .where(
                InvoiceSeriesHistory.clinic_id == clinic_id,
                InvoiceSeriesHistory.series_id == series_id,
            )
            .options(joinedload(InvoiceSeriesHistory.user))
            .order_by(desc(InvoiceSeriesHistory.changed_at))
        )
        return list(result.scalars().all())


class InvoiceHistoryService:
    """Service for invoice audit log."""

    @staticmethod
    async def add_entry(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
        action: str,
        changed_by: UUID,
        previous_state: dict | None = None,
        new_state: dict | None = None,
        notes: str | None = None,
    ) -> InvoiceHistory:
        """Add a history entry for an invoice."""
        entry = InvoiceHistory(
            clinic_id=clinic_id,
            invoice_id=invoice_id,
            action=action,
            changed_by=changed_by,
            changed_at=datetime.now(UTC),
            previous_state=previous_state,
            new_state=new_state,
            notes=notes,
        )
        db.add(entry)
        await db.flush()
        return entry

    @staticmethod
    async def list_history(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
    ) -> list[InvoiceHistory]:
        """List history entries for an invoice."""
        result = await db.execute(
            select(InvoiceHistory)
            .where(
                InvoiceHistory.clinic_id == clinic_id,
                InvoiceHistory.invoice_id == invoice_id,
            )
            .options(joinedload(InvoiceHistory.user))
            .order_by(desc(InvoiceHistory.changed_at))
        )
        return list(result.scalars().all())


async def _clinic_vat_rate(db: AsyncSession, clinic_id: UUID, vat_type_id: UUID) -> float:
    """The rate of one of this clinic's VAT types.

    An id that isn't the clinic's used to be stored with a silent 0 % rate
    when it named another clinic's type, or fail as a 500 (FK) when unknown.
    """
    from app.modules.catalog.models import VatType

    rate = await db.scalar(
        select(VatType.rate).where(VatType.id == vat_type_id, VatType.clinic_id == clinic_id)
    )
    if rate is None:
        raise ValueError("VAT type not found")
    return rate


async def _check_clinic_catalog_item(db: AsyncSession, clinic_id: UUID, item_id: UUID) -> None:
    from app.modules.catalog.models import TreatmentCatalogItem

    found = await db.scalar(
        select(TreatmentCatalogItem.id).where(
            TreatmentCatalogItem.id == item_id, TreatmentCatalogItem.clinic_id == clinic_id
        )
    )
    if found is None:
        raise ValueError("Catalog item not found")


class InvoiceItemService:
    """Service for invoice item operations."""

    @staticmethod
    async def create_item(
        db: AsyncSession,
        clinic_id: UUID,
        invoice: Invoice,
        data: dict,
    ) -> InvoiceItem:
        """Create an invoice item."""
        # Get VAT rate from VAT type if provided
        vat_rate = 0.0
        if data.get("vat_type_id"):
            vat_rate = await _clinic_vat_rate(db, clinic_id, data["vat_type_id"])
        if data.get("catalog_item_id"):
            await _check_clinic_catalog_item(db, clinic_id, data["catalog_item_id"])

        budget_item_id = data.get("budget_item_id")
        if budget_item_id is not None:
            if invoice.budget_id is None:
                raise ValueError(
                    "Cannot link an item to a budget line on an invoice without a budget"
                )
            from app.modules.budget.models import BudgetItem

            bi = (
                await db.execute(
                    select(BudgetItem).where(
                        BudgetItem.id == budget_item_id,
                        BudgetItem.budget_id == invoice.budget_id,
                        BudgetItem.clinic_id == clinic_id,
                    )
                )
            ).scalar_one_or_none()
            if bi is None:
                raise ValueError("Budget item not found for this invoice's budget")
            qty = data.get("quantity", 1)
            if (bi.quantity - (bi.invoiced_quantity or 0)) < qty:
                raise ValueError("Budget item does not have enough remaining quantity to invoice")

        item = InvoiceItem(
            clinic_id=clinic_id,
            invoice_id=invoice.id,
            budget_item_id=budget_item_id,
            catalog_item_id=data.get("catalog_item_id"),
            description=data["description"],
            internal_code=data.get("internal_code"),
            unit_price=Decimal(str(data["unit_price"])),
            quantity=data.get("quantity", 1),
            discount_type=data.get("discount_type"),
            discount_value=Decimal(str(data["discount_value"]))
            if data.get("discount_value")
            else None,
            vat_type_id=data.get("vat_type_id"),
            vat_rate=vat_rate,
            vat_exempt_reason=data.get("vat_exempt_reason"),
            tooth_number=data.get("tooth_number"),
            surfaces=data.get("surfaces"),
            display_order=data.get("display_order", 0),
        )
        db.add(item)

        # Calculate line totals
        await InvoiceService.calculate_item_totals(item)

        await db.flush()

        # Recalculate invoice totals
        await InvoiceService.recalculate_totals(db, invoice)

        if budget_item_id is not None:
            await resync_invoiced_quantities(db, clinic_id, [budget_item_id])

        return item

    @staticmethod
    async def update_item(
        db: AsyncSession,
        clinic_id: UUID,
        item: InvoiceItem,
        invoice: Invoice,
        data: dict,
    ) -> InvoiceItem:
        """Update an invoice item."""
        # The schema caps a percentage sent with its type; a partial update
        # sending one half is checked against the stored other half (#1241).
        # An update that leaves the discount alone is not checked.
        if "discount_type" in data or "discount_value" in data:
            check_percentage_cap(
                data.get("discount_type", item.discount_type),
                data.get("discount_value", item.discount_value),
            )
        if "description" in data and data["description"] is not None:
            item.description = data["description"]
        if "unit_price" in data and data["unit_price"] is not None:
            item.unit_price = Decimal(str(data["unit_price"]))
        if "quantity" in data and data["quantity"] is not None:
            item.quantity = data["quantity"]
        catalog_changed = (
            "catalog_item_id" in data and data["catalog_item_id"] != item.catalog_item_id
        )
        if catalog_changed:
            if data["catalog_item_id"]:
                await _check_clinic_catalog_item(db, clinic_id, data["catalog_item_id"])
            item.catalog_item_id = data["catalog_item_id"]
        if "tooth_number" in data:
            item.tooth_number = data["tooth_number"]
        if "surfaces" in data:
            item.surfaces = data["surfaces"]
        if "discount_type" in data:
            item.discount_type = data["discount_type"]
        if "discount_value" in data:
            item.discount_value = (
                Decimal(str(data["discount_value"])) if data["discount_value"] else None
            )
        if "vat_type_id" in data:
            # Update VAT rate
            if data["vat_type_id"]:
                item.vat_rate = await _clinic_vat_rate(db, clinic_id, data["vat_type_id"])
            else:
                item.vat_rate = 0.0
            item.vat_type_id = data["vat_type_id"]
        if "vat_exempt_reason" in data:
            item.vat_exempt_reason = data["vat_exempt_reason"]
        if "display_order" in data and data["display_order"] is not None:
            item.display_order = data["display_order"]

        # Recalculate line totals
        await InvoiceService.calculate_item_totals(item)

        await db.flush()
        if catalog_changed:
            # The loaded relationship still points at the old treatment.
            await db.refresh(item, ["catalog_item"])

        # Recalculate invoice totals
        await InvoiceService.recalculate_totals(db, invoice)
        await resync_invoiced_quantities(db, clinic_id, [item.budget_item_id])

        return item

    @staticmethod
    async def delete_item(
        db: AsyncSession,
        item: InvoiceItem,
        invoice: Invoice,
    ) -> None:
        """Delete an invoice item."""
        budget_item_id = item.budget_item_id
        for hook in BillingHookRegistry.get_all().values():
            await hook.on_draft_item_deleted(item, db)
        await db.delete(item)
        await db.flush()

        # Recalculate invoice totals
        await InvoiceService.recalculate_totals(db, invoice)
        await resync_invoiced_quantities(db, invoice.clinic_id, [budget_item_id])


class InvoiceService:
    """Service for invoice operations."""

    @staticmethod
    async def calculate_item_totals(item: InvoiceItem) -> None:
        """Calculate line totals for an item."""
        # Line subtotal = unit_price * quantity
        item.line_subtotal = item.unit_price * item.quantity

        # Calculate discount
        item.line_discount = Decimal("0.00")
        if item.discount_type and item.discount_value:
            if item.discount_type == "percentage":
                item.line_discount = item.line_subtotal * item.discount_value / Decimal("100")
            else:  # absolute
                capped = min(item.discount_value, abs(item.line_subtotal))
                # A credit note's line is negative, and so is its discount (#1013).
                item.line_discount = -capped if item.line_subtotal < 0 else capped

        # Subtotal after discount
        taxable_amount = item.line_subtotal - item.line_discount

        # Calculate tax
        item.line_tax = taxable_amount * Decimal(str(item.vat_rate)) / Decimal("100")

        # Line total
        item.line_total = taxable_amount + item.line_tax

    @staticmethod
    async def recalculate_totals(db: AsyncSession, invoice: Invoice) -> None:
        """Recalculate invoice totals from items."""
        # Reload items to ensure fresh data
        await db.refresh(invoice, ["items"])

        subtotal = Decimal("0.00")
        total_discount = Decimal("0.00")
        total_tax = Decimal("0.00")
        total = Decimal("0.00")

        for item in invoice.items:
            subtotal += item.line_subtotal
            total_discount += item.line_discount
            total_tax += item.line_tax
            total += item.line_total

        invoice.subtotal = subtotal
        invoice.total_discount = total_discount
        invoice.total_tax = total_tax
        invoice.total = total

        await db.flush()

    @staticmethod
    async def list_invoices(
        db: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        patient_id: UUID | None = None,
        status: list[str] | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        due_from: date | None = None,
        due_to: date | None = None,
        overdue: bool | None = None,
        search: str | None = None,
        budget_id: UUID | None = None,
        is_credit_note: bool | None = None,
        compliance_severity: list[str] | None = None,
        *,
        sort: str | None = None,
    ) -> tuple[list[Invoice], int]:
        """List invoices with filtering and pagination."""
        conditions = [
            Invoice.clinic_id == clinic_id,
            Invoice.deleted_at.is_(None),
        ]

        if patient_id:
            conditions.append(Invoice.patient_id == patient_id)

        if status:
            conditions.append(Invoice.status.in_(status))

        if date_from:
            conditions.append(Invoice.issue_date >= date_from)

        if date_to:
            conditions.append(Invoice.issue_date <= date_to)

        if due_from:
            conditions.append(Invoice.due_date >= due_from)

        if due_to:
            conditions.append(Invoice.due_date <= due_to)

        if overdue:
            today = await clinic_today_for(db, clinic_id)
            conditions.extend(overdue_invoice_conditions(today))

        if budget_id:
            conditions.append(Invoice.budget_id == budget_id)

        if is_credit_note is not None:
            if is_credit_note:
                conditions.append(Invoice.credit_note_for_id.isnot(None))
            else:
                conditions.append(Invoice.credit_note_for_id.is_(None))

        if compliance_severity:
            # Country-agnostic: matches any country key in the JSONB
            # whose ``severity`` is in the requested list. Compliance
            # modules (verifactu et al.) write ``severity`` themselves
            # — billing knows nothing about the vocabulary beyond the
            # whitelist enforced at the router boundary.
            from sqlalchemy import bindparam, text

            jsonpath = (
                "$.* ? (" + " || ".join([f'@.severity == "{s}"' for s in compliance_severity]) + ")"
            )
            # Whitelist guarantees only [a-z] values, so the inline
            # interpolation above is safe — but assert defensively.
            assert all(s.isalpha() and s.islower() for s in compliance_severity)
            # CAST a jsonpath: asyncpg envía el bindparam como VARCHAR
            # y PostgreSQL no acepta VARCHAR para el segundo argumento.
            conditions.append(
                text(
                    "jsonb_path_exists(invoices.compliance_data, CAST(:jp AS jsonpath))"
                ).bindparams(bindparam("jp", value=jsonpath))
            )

        # The search filter joins ``patients`` to match by patient name —
        # so both the count and the data query share the same join when
        # active. Without search we count the indexed invoices table
        # directly, no join overhead.
        search_join_needed = False
        if search:
            from app.modules.patients.models import Patient

            # Every term must match one field, as in the patient search, so
            # "First Last" and "Last First" both find the patient (#1372).
            for term in search.split():
                conditions.append(
                    or_(
                        Invoice.invoice_number.icontains(term, autoescape=True),
                        fold_contains(Patient.first_name, term),
                        fold_contains(Patient.last_name, term),
                    )
                )
            search_join_needed = True

        count_stmt = select(func.count(Invoice.id))
        if search_join_needed:
            from app.modules.patients.models import Patient

            count_stmt = count_stmt.select_from(Invoice).outerjoin(Patient)
        total = (await db.execute(count_stmt.where(*conditions))).scalar() or 0

        load_options = (joinedload(Invoice.patient), joinedload(Invoice.creator))

        sort_field, _, sort_dir = (sort or "").partition(":")
        if sort_field.strip() == _BALANCE_SORT:
            # The balance is computed from payments and refunds, so it can't
            # be an ORDER BY. Sorting it in Python needs every match, hence
            # only for one patient's list (a handful of invoices).
            if patient_id is None:
                raise HTTPException(
                    422,
                    detail="Sorting by balance_due requires patient_id",
                )
            if sort_dir.strip().lower() not in ("", "asc", "desc"):
                raise HTTPException(
                    422,
                    detail=f"Invalid sort direction {sort_dir!r}. Use 'asc' or 'desc'.",
                )
            descending = sort_dir.strip().lower() == "desc"
            id_query = (
                select(Invoice.id)
                .where(*conditions)
                .order_by(_INVOICE_DISPLAY_DATE.desc(), Invoice.created_at.desc(), Invoice.id)
            )
            if search_join_needed:
                from app.modules.patients.models import Patient

                id_query = id_query.outerjoin(Patient)
            rows = (await db.execute(id_query)).all()
            summaries = await compute_paid_summaries_for_invoices(
                db, clinic_id, [r[0] for r in rows]
            )
            # Stable sort: ties keep the newest-first order set above.
            rows.sort(key=lambda r: summaries[r[0]][1], reverse=descending)
            page_ids = [r[0] for r in rows[(page - 1) * page_size : page * page_size]]
            fetched = await db.execute(
                select(Invoice).where(Invoice.id.in_(page_ids)).options(*load_options)
            )
            by_id = {inv.id: inv for inv in fetched.scalars().unique().all()}
            return [by_id[i] for i in page_ids], total

        query = (
            select(Invoice)
            .where(*conditions)
            .options(*load_options)
            .order_by(
                parse_sort(sort, _INVOICE_SORT_ALLOW, _INVOICE_SORT_DEFAULT),
                _INVOICE_DISPLAY_DATE.desc(),
                Invoice.created_at.desc(),
                Invoice.id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        if search_join_needed:
            from app.modules.patients.models import Patient

            query = query.outerjoin(Patient)

        result = await db.execute(query)
        invoices = list(result.scalars().unique().all())

        return invoices, total

    @staticmethod
    async def list_for_export(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date | None = None,
        date_to: date | None = None,
        statuses: list[str] | None = None,
    ) -> list[Invoice]:
        """Fetch issued invoices for accountant export, items + allocated
        payments (with their refunds) eager-loaded.

        Not paginated — an accounting period (month/quarter/year) is
        bounded and fits in memory. Draft and historical invoices are
        excluded. When ``statuses`` is given it further narrows the set.
        """
        conditions = [
            Invoice.clinic_id == clinic_id,
            Invoice.deleted_at.is_(None),
            Invoice.status != "draft",
            Invoice.is_historical.is_(False),
        ]
        if statuses:
            conditions.append(Invoice.status.in_(statuses))
        if date_from:
            conditions.append(Invoice.issue_date >= date_from)
        if date_to:
            conditions.append(Invoice.issue_date <= date_to)

        query = (
            select(Invoice)
            .where(*conditions)
            .options(
                joinedload(Invoice.patient),
                joinedload(Invoice.series),
                selectinload(Invoice.items),
                selectinload(Invoice.invoice_payments)
                .joinedload(InvoicePayment.payment)
                .selectinload(PaymentModel.refunds),
            )
            .order_by(Invoice.issue_date, Invoice.invoice_number)
        )
        result = await db.execute(query)
        return list(result.scalars().unique().all())

    @staticmethod
    async def get_invoice(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
        include_items: bool = True,
        include_payments: bool = True,
        for_update: bool = False,
    ) -> Invoice | None:
        """Get an invoice by ID with optional related data.

        ``for_update`` locks the row until the transaction ends. Everything
        that changes a draft or issues it needs that lock, otherwise an edit
        can land after the fiscal record was built (#1793).
        """
        query = select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.clinic_id == clinic_id,
            Invoice.deleted_at.is_(None),
        )

        options = [
            joinedload(Invoice.patient),
            joinedload(Invoice.creator),
            joinedload(Invoice.issuer),
            joinedload(Invoice.budget),
            joinedload(Invoice.credit_note_for),
            joinedload(Invoice.series),
        ]

        if include_items:
            options.append(selectinload(Invoice.items).joinedload(InvoiceItem.catalog_item))
            options.append(selectinload(Invoice.items).joinedload(InvoiceItem.vat_type))

        if include_payments:
            options.append(
                selectinload(Invoice.invoice_payments).joinedload(InvoicePayment.payment)
            )

        query = query.options(*options)

        if for_update:
            # Lock the bare id first: an outer join cannot be locked, and the
            # read below then sees what the previous holder committed.
            await db.execute(
                select(Invoice.id)
                .where(Invoice.id == invoice_id, Invoice.clinic_id == clinic_id)
                .with_for_update()
            )
            query = query.execution_options(populate_existing=True)

        result = await db.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def create_invoice(
        db: AsyncSession,
        clinic_id: UUID,
        created_by: UUID,
        patient_id: UUID,
        series_id: UUID | None = None,
        payment_term_days: int = 30,
        due_date: date | None = None,
        notes: dict | None = None,
        budget_id: UUID | None = None,
    ) -> Invoice:
        """Create a new invoice as a draft.

        Invoice number is NOT assigned here - it will be assigned when the
        invoice is issued via InvoiceWorkflowService.issue_invoice().
        This prevents gaps in numbering when drafts are cancelled.

        Billing data is NOT stored for drafts - it comes dynamically from the
        patient. When the invoice is issued, billing data is snapshotted.
        """
        # Verify patient exists
        from app.modules.patients.models import Patient

        result = await db.execute(
            select(Patient).where(
                Patient.id == patient_id,
                Patient.clinic_id == clinic_id,
            )
        )
        patient = result.scalar_one_or_none()
        if not patient:
            raise ValueError("Patient not found")
        if series_id is not None:
            # Another clinic's series was stored and only failed at issue
            # ("Series not found"); an unknown id was a 500 (FK).
            series = await db.scalar(
                select(InvoiceSeries.id).where(
                    InvoiceSeries.id == series_id, InvoiceSeries.clinic_id == clinic_id
                )
            )
            if series is None:
                raise ValueError("Invoice series not found")

        if budget_id is not None:
            from app.modules.budget.models import Budget

            budget = (
                await db.execute(
                    select(Budget).where(
                        Budget.id == budget_id,
                        Budget.clinic_id == clinic_id,
                        Budget.patient_id == patient_id,
                        Budget.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if budget is None:
                raise ValueError("Budget not found for this patient")
            if budget.status in _TERMINAL_BUDGET_STATUSES:
                raise ValueError(
                    f"Cannot link an invoice to a budget with status '{budget.status}'"
                )

        # Draft invoices don't store billing data - it comes from patient dynamically
        invoice = Invoice(
            clinic_id=clinic_id,
            patient_id=patient_id,
            budget_id=budget_id,
            invoice_number=None,  # Assigned when issued
            series_id=series_id,  # Can be pre-selected, but number generated on issue
            sequential_number=None,  # Assigned when issued
            status="draft",
            payment_term_days=payment_term_days,
            due_date=due_date,
            billing_name=None,  # Comes from patient for drafts
            billing_tax_id=None,
            billing_address=None,
            billing_email=None,
            internal_notes=notes.get("internal_notes") if notes else None,
            public_notes=notes.get("public_notes") if notes else None,
            created_by=created_by,
        )
        db.add(invoice)
        await db.flush()

        # Add history
        await InvoiceHistoryService.add_entry(
            db,
            clinic_id=clinic_id,
            invoice_id=invoice.id,
            action="created",
            changed_by=created_by,
            new_state={"status": "draft"},
        )

        return invoice

    @staticmethod
    async def update_invoice(
        db: AsyncSession,
        invoice: Invoice,
        updated_by: UUID,
        data: dict,
    ) -> Invoice:
        """Update an invoice (only drafts).

        For drafts, billing data is not stored - it comes from the patient.
        Patient can be changed for draft invoices.
        """
        from .workflow import InvoiceWorkflowService

        if not InvoiceWorkflowService.can_edit(invoice):
            raise ValueError("Can only edit draft invoices")

        previous_state = {}

        # Handle patient change (only for drafts without budget link)
        if "patient_id" in data and data["patient_id"]:
            new_patient_id = data["patient_id"]
            if new_patient_id != invoice.patient_id:
                # Can't change patient if linked to a budget
                if invoice.budget_id:
                    raise ValueError("Cannot change patient for invoice linked to a budget")

                # Verify new patient exists
                from app.modules.patients.models import Patient

                result = await db.execute(
                    select(Patient).where(
                        Patient.id == new_patient_id,
                        Patient.clinic_id == invoice.clinic_id,
                    )
                )
                new_patient = result.scalar_one_or_none()
                if not new_patient:
                    raise ValueError("Patient not found")

                previous_state["patient_id"] = str(invoice.patient_id)
                invoice.patient_id = new_patient_id

        if "payment_term_days" in data and data["payment_term_days"] is not None:
            previous_state["payment_term_days"] = invoice.payment_term_days
            invoice.payment_term_days = data["payment_term_days"]

        if "due_date" in data:
            previous_state["due_date"] = invoice.due_date.isoformat() if invoice.due_date else None
            invoice.due_date = data["due_date"]

        if "internal_notes" in data:
            previous_state["internal_notes"] = invoice.internal_notes
            invoice.internal_notes = data["internal_notes"]

        if "public_notes" in data:
            previous_state["public_notes"] = invoice.public_notes
            invoice.public_notes = data["public_notes"]

        await db.flush()

        # Add history
        if previous_state:
            await InvoiceHistoryService.add_entry(
                db,
                clinic_id=invoice.clinic_id,
                invoice_id=invoice.id,
                action="updated",
                changed_by=updated_by,
                previous_state=previous_state,
                new_state={k: str(getattr(invoice, k)) for k in previous_state.keys()},
            )

        return invoice

    @staticmethod
    async def delete_invoice(
        db: AsyncSession,
        invoice: Invoice,
        deleted_by: UUID,
    ) -> None:
        """Soft delete an invoice (only drafts)."""
        from .workflow import InvoiceWorkflowService

        if not InvoiceWorkflowService.can_edit(invoice):
            raise ValueError("Can only delete draft invoices")

        invoice.deleted_at = datetime.now(UTC)

        await InvoiceHistoryService.add_entry(
            db,
            clinic_id=invoice.clinic_id,
            invoice_id=invoice.id,
            action="deleted",
            changed_by=deleted_by,
        )

        await db.flush()
        await resync_invoiced_quantities_for_invoice(db, invoice)

    @staticmethod
    async def create_from_budget(
        db: AsyncSession,
        clinic_id: UUID,
        created_by: UUID,
        budget_id: UUID,
        items: list[dict],
        payment_term_days: int | None = None,
        due_date: date | None = None,
        notes: dict | None = None,
    ) -> Invoice:
        """Create an invoice from a budget with partial invoicing support.

        Args:
            db: Database session
            clinic_id: Clinic ID
            created_by: User creating the invoice
            budget_id: Budget to invoice from
            items: List of items to invoice:
                   [{"budget_item_id": UUID, "quantity": int | None}, ...]
            payment_term_days: Optional payment term override
            due_date: Optional due date
            notes: Optional notes

        Returns:
            Created invoice (draft, billing data from patient)
        """
        from app.modules.budget.models import Budget, BudgetItem
        from app.modules.budget.pricing import allocate_global_discount

        from .payment_bridge import lock_budget

        # Serialize concurrent wizards on the same quote (available-qty check below).
        await lock_budget(db, clinic_id, budget_id)

        # Get budget
        result = await db.execute(
            select(Budget)
            .where(
                Budget.id == budget_id,
                Budget.clinic_id == clinic_id,
                Budget.deleted_at.is_(None),
            )
            .options(selectinload(Budget.items).joinedload(BudgetItem.catalog_item))
        )
        budget = result.scalar_one_or_none()

        if not budget:
            raise ValueError("Budget not found")

        # Validate budget status (must be accepted or completed)
        if budget.status not in ["accepted", "completed"]:
            raise ValueError(f"Cannot invoice budget with status '{budget.status}'")

        # Create invoice (billing data comes from patient dynamically for drafts)
        invoice = await InvoiceService.create_invoice(
            db,
            clinic_id=clinic_id,
            created_by=created_by,
            patient_id=budget.patient_id,
            payment_term_days=30 if payment_term_days is None else payment_term_days,
            due_date=due_date,
            notes=notes,
        )

        # Link to budget
        invoice.budget_id = budget_id

        # Create invoice items from budget items. The quote's global
        # discount is prorated into each line (ex-tax) — Verifactu derives
        # BaseImponible per line, so an invoice-level discount is not an
        # option. Result: absolute when any global share or absolute line
        # discount is involved (prorated by invoiced quantity), percentage
        # kept only when it is the sole, quantity-independent discount.
        budget_items_map = {str(bi.id): bi for bi in budget.items}
        global_shares = dict(
            zip(
                (str(bi.id) for bi in budget.items),
                allocate_global_discount(
                    budget.global_discount_type, budget.global_discount_value, budget.items
                ),
                strict=True,
            )
        )

        already_discounted = await _invoiced_discounts(db, clinic_id, budget.items)

        for item_spec in items:
            budget_item_id = str(item_spec["budget_item_id"])
            budget_item = budget_items_map.get(budget_item_id)

            if not budget_item:
                raise ValueError(f"Budget item {budget_item_id} not found")

            # Calculate available quantity
            available_qty = budget_item.quantity - budget_item.invoiced_quantity

            if available_qty <= 0:
                raise ValueError(f"Budget item {budget_item_id} is fully invoiced")

            # Determine quantity to invoice
            requested_qty = item_spec.get("quantity")
            if requested_qty is None:
                quantity = available_qty
            else:
                if requested_qty > available_qty:
                    raise ValueError(
                        f"Requested quantity ({requested_qty}) exceeds available ({available_qty})"
                    )
                quantity = requested_qty

            # Get description from catalog item
            description = "Unknown treatment"
            internal_code = None
            if budget_item.catalog_item:
                names = budget_item.catalog_item.names or {}
                description = catalog_name(names) or description
                internal_code = budget_item.catalog_item.internal_code

            global_share = global_shares[budget_item_id]
            line_discount = Decimal(str(budget_item.line_discount or 0)) + global_share
            # The part that completes a line already invoiced in part takes
            # what is left of its discount, so the parts add up to the quote.
            remainder = None
            if quantity == available_qty and budget_item.invoiced_quantity > 0:
                already = already_discounted.get(budget_item.id, Decimal("0"))
                remainder = max(line_discount - already, Decimal("0"))
            if global_share == 0 and budget_item.discount_type == "percentage":
                discount_type, discount_value = "percentage", budget_item.discount_value
                if remainder is not None and remainder != (
                    budget_item.unit_price * quantity * budget_item.discount_value / 100
                ):
                    discount_type, discount_value = "absolute", remainder
            elif line_discount > 0:
                ratio = Decimal(quantity) / Decimal(budget_item.quantity)
                discount_type = "absolute"
                discount_value = (
                    remainder
                    if remainder is not None
                    else (line_discount * ratio).quantize(Decimal("0.01"))
                )
            else:
                discount_type, discount_value = None, None

            # Create invoice item
            invoice_item = InvoiceItem(
                clinic_id=clinic_id,
                invoice_id=invoice.id,
                budget_item_id=budget_item.id,
                catalog_item_id=budget_item.catalog_item_id,
                description=description,
                internal_code=internal_code,
                unit_price=budget_item.unit_price,
                quantity=quantity,
                discount_type=discount_type,
                discount_value=discount_value,
                vat_type_id=budget_item.vat_type_id,
                vat_rate=budget_item.vat_rate,
                tooth_number=budget_item.tooth_number,
                surfaces=budget_item.surfaces,
                display_order=budget_item.display_order,
            )
            db.add(invoice_item)

            # Calculate line totals
            await InvoiceService.calculate_item_totals(invoice_item)

        await db.flush()

        # Recalculate invoice totals
        await InvoiceService.recalculate_totals(db, invoice)

        await db.flush()
        await resync_invoiced_quantities_for_invoice(db, invoice)

        return invoice


async def _invoiced_discounts(
    db: AsyncSession, clinic_id: UUID, budget_items: Iterable
) -> dict[UUID, Decimal]:
    """Discount already billed per quote line, net of credit notes.

    Same live set as ``resync_invoiced_quantities``: deleted and voided
    documents don't count; a credit note's ``line_discount`` is negative,
    so a plain sum nets it.
    """
    ids = [bi.id for bi in budget_items if bi.invoiced_quantity > 0]
    if not ids:
        return {}
    rows = await db.execute(
        select(InvoiceItem.budget_item_id, func.sum(InvoiceItem.line_discount))
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            Invoice.clinic_id == clinic_id,
            Invoice.deleted_at.is_(None),
            InvoiceItem.budget_item_id.in_(ids),
        )
        .group_by(InvoiceItem.budget_item_id)
    )
    return dict(rows.all())


async def resync_invoiced_quantities(
    db: AsyncSession, clinic_id: UUID, budget_item_ids: Iterable[UUID | None]
) -> None:
    """Recompute ``BudgetItem.invoiced_quantity`` from the live invoice lines.

    The column is a derived cache, never incremented by hand (issue #175):
    a line counts while its document is not deleted/voided, and credit-note
    lines subtract. Idempotent — call after any mutation of an ``InvoiceItem``
    that carries a ``budget_item_id``.
    """
    from app.modules.budget.models import BudgetItem

    ids = {i for i in budget_item_ids if i is not None}
    if not ids:
        return

    signed_qty = case(
        (Invoice.credit_note_for_id.is_not(None), -InvoiceItem.quantity),
        else_=InvoiceItem.quantity,
    )
    rows = await db.execute(
        select(InvoiceItem.budget_item_id, func.sum(signed_qty))
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            Invoice.clinic_id == clinic_id,
            Invoice.deleted_at.is_(None),
            InvoiceItem.budget_item_id.in_(ids),
        )
        .group_by(InvoiceItem.budget_item_id)
    )
    totals = dict(rows.all())

    items = await db.execute(
        select(BudgetItem).where(BudgetItem.id.in_(ids), BudgetItem.clinic_id == clinic_id)
    )
    for item in items.scalars():
        item.invoiced_quantity = max(0, totals.get(item.id, 0))
    await db.flush()


async def resync_invoiced_quantities_for_invoice(db: AsyncSession, invoice: Invoice) -> None:
    """``resync_invoiced_quantities`` for every budget line the invoice touches."""
    rows = await db.execute(
        select(InvoiceItem.budget_item_id).where(
            InvoiceItem.invoice_id == invoice.id, InvoiceItem.budget_item_id.is_not(None)
        )
    )
    await resync_invoiced_quantities(db, invoice.clinic_id, rows.scalars().all())


async def compute_paid_summaries_for_invoices(
    db: AsyncSession, clinic_id: UUID, invoice_ids: list[UUID]
) -> dict[UUID, tuple[Decimal, Decimal]]:
    """Batch version of ``compute_paid_summary`` for list views.

    Returns ``{invoice_id: (total_paid, balance_due)}``. Operational invoices
    without payments have the full balance due less live credit notes
    (``max(total - credited_total - net_paid, 0)``); credit notes keep their
    negative balance unchanged (#1841, #1844). Historical invoices have zero
    paid and zero due. Refunds reduce paid amounts in proportion to each link's
    share of the original payment, split in cents by ``split_refund`` so the
    shares of one refund add up to it.
    """
    if not invoice_ids:
        return {}

    zero = Decimal("0.00")
    summaries = dict.fromkeys(invoice_ids, (zero, zero))
    invoice_rows = await db.execute(
        select(Invoice.id, Invoice.total, Invoice.credit_note_for_id).where(
            Invoice.id.in_(invoice_ids),
            Invoice.clinic_id == clinic_id,
            Invoice.is_historical.is_(False),
        )
    )
    rows = invoice_rows.all()
    if not rows:
        return summaries

    totals = {invoice_id: total for invoice_id, total, _ in rows}
    regular_ids = [invoice_id for invoice_id, _, cn_for_id in rows if cn_for_id is None]
    credited_by_invoice = await compute_credited_totals(db, clinic_id, regular_ids)

    # Imputed amounts per link, netted by each link's share of the
    # payment's refunds (#1315: one split, shared with the export).
    link_rows = await db.execute(
        select(
            InvoicePayment.id,
            InvoicePayment.invoice_id,
            InvoicePayment.payment_id,
            InvoicePayment.amount,
        ).where(
            InvoicePayment.clinic_id == clinic_id,
            InvoicePayment.invoice_id.in_(totals),
        )
    )
    links = link_rows.all()
    shares = await refund_shares_for_payments(db, clinic_id, {row[2] for row in links})

    net_by_invoice: dict[UUID, Decimal] = {}
    for link_id, invoice_id, _payment_id, amount in links:
        refunded = sum(shares.get(link_id, {}).values(), Decimal("0"))
        net_by_invoice[invoice_id] = net_by_invoice.get(invoice_id, zero) + amount - refunded

    for invoice_id, total, credit_note_for_id in rows:
        # Already in cents (link amounts and refund shares are); the balance
        # is what the collect endpoint (cents only, #989) is offered.
        net_paid = net_by_invoice.get(invoice_id, zero).quantize(_CENT, rounding=ROUND_HALF_UP)
        if credit_note_for_id is None:
            credited = credited_by_invoice.get(invoice_id, zero)
            balance_due = max(
                zero, (total - credited - net_paid).quantize(_CENT, rounding=ROUND_HALF_UP)
            )
        else:
            balance_due = (total - net_paid).quantize(_CENT, rounding=ROUND_HALF_UP)
        summaries[invoice_id] = (net_paid, balance_due)
    return summaries


class OnAccountApplyConflictError(ValueError):
    """Raised when an invoice is not eligible to receive on-account payments (HTTP 409)."""


@dataclass(frozen=True)
class _OnAccountCandidateState:
    payment: PaymentModel
    gross_cap: Decimal
    available: Decimal
    existing_link_pairs: list[tuple[UUID, Decimal]]
    refunds: list[tuple[UUID, Decimal]]


@dataclass(frozen=True)
class _BudgetHeldCandidateState:
    payment: PaymentModel
    budget_id: UUID
    budget_number: str
    budget_status: str
    budget_total: Decimal
    available: Decimal
    can_link_invoice: bool


def _match_lines_to_budget_items(
    probe_items: Sequence[tuple[UUID | None, int, Decimal]],
    budget_items: Sequence[object],
) -> tuple[dict[int, UUID], set[int], int]:
    """Match invoice line probes ``(catalog_item_id, quantity, unit_price)`` to budget lines.

    Mirrors ``unir_factura_a_presupuesto.py`` v4: a line links unambiguously only when
    exactly ONE budget item has the same ``catalog_item_id``, enough remaining
    ``quantity - invoiced_quantity``, and the same ``unit_price`` (within 0.005).
    When ``catalog_item_id`` and remaining quantity match a line whose ``unit_price``
    differs (e.g. a 120 EUR installment against a 1 x 2160 EUR quote line), the line
    is flagged in ``installment_indices`` and NOT linked, so ``invoiced_quantity`` is
    not prematurely exhausted.

    Returns ``(matched_map, installment_indices, unmatched_count)``.
    """
    remaining_qty: dict[UUID, int] = {
        bi.id: max(0, int(bi.quantity) - int(bi.invoiced_quantity or 0)) for bi in budget_items
    }
    matched: dict[int, UUID] = {}
    installment_indices: set[int] = set()
    unmatched_count = 0

    for idx, (cat_id, qty, unit_price) in enumerate(probe_items):
        if cat_id is None:
            unmatched_count += 1
            continue
        catalog_matches = [
            bi
            for bi in budget_items
            if bi.catalog_item_id == cat_id and remaining_qty.get(bi.id, 0) >= qty
        ]
        exact = [
            bi
            for bi in catalog_matches
            if abs(Decimal(str(bi.unit_price)) - Decimal(str(unit_price))) < _PRICE_TOLERANCE
        ]
        if len(exact) == 1:
            chosen = exact[0]
            matched[idx] = chosen.id
            remaining_qty[chosen.id] -= qty
        else:
            unmatched_count += 1
            if not exact and catalog_matches:
                installment_indices.add(idx)

    return matched, installment_indices, unmatched_count


def _validate_manual_invoice_for_on_account(invoice: Invoice) -> None:
    """Enforce that ``invoice`` can receive existing on-account payments."""
    if invoice.is_historical:
        raise OnAccountApplyConflictError("Historical invoices cannot receive on-account payments")
    if invoice.credit_note_for_id is not None:
        raise OnAccountApplyConflictError("Credit notes cannot receive on-account payments")
    if invoice.budget_id is not None:
        raise OnAccountApplyConflictError(
            "This invoice is linked to a budget; reassign the payment to that budget instead"
        )
    if invoice.status not in ("issued", "partial"):
        raise OnAccountApplyConflictError(
            f"Cannot apply on-account payments to an invoice with status '{invoice.status}'"
        )


async def _assert_not_fully_credited_for_on_account(
    db: AsyncSession, clinic_id: UUID, invoice: Invoice
) -> None:
    """Reject applying on-account payments to an invoice fully covered by credit notes."""
    credited_total = (await compute_credited_totals(db, clinic_id, [invoice.id])).get(
        invoice.id, _ZERO
    )
    if is_invoice_fully_credited(
        total=invoice.total,
        credited_total=credited_total,
        is_historical=invoice.is_historical,
        credit_note_for_id=invoice.credit_note_for_id,
    ):
        raise OnAccountApplyConflictError(
            "Esta factura está rectificada en su totalidad y no admite cobros a cuenta."
        )


def _gross_for_net_with_links(
    *,
    payment_amount: Decimal,
    refunds: Sequence[tuple[UUID, Decimal]],
    existing_links: Sequence[tuple[UUID, Decimal]],
    wanted: Decimal,
    cap: Decimal,
) -> Decimal:
    """Smallest gross link (cents, ≤ ``cap``) whose net after refunds reaches ``wanted``.

    Mirrors ``payment_bridge._gross_for_net`` (#1030) using pre-loaded links
    and refunds so refunded on-account payments impute net of prior refunds.
    """
    if not refunds:
        return min(wanted, cap)
    new_id = uuid4()

    def net(gross: Decimal) -> Decimal:
        shares = allocate_refunds(refunds, payment_amount, [*existing_links, (new_id, gross)])
        return gross - sum(shares[new_id].values(), _ZERO)

    if net(cap) < wanted:
        return cap if net(cap) > _ZERO else _ZERO
    lo, hi = 0, int(cap / _CENT)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if net(mid * _CENT) >= wanted:
            hi = mid
        else:
            lo = mid
    return hi * _CENT


async def _load_on_account_candidates(
    db: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
    *,
    payment_ids: set[UUID] | None = None,
) -> list[_OnAccountCandidateState]:
    """Load patient payments with unlinked on-account money, FIFO by date then created_at.

    Available money per payment is the net value (after proportional refund
    shares via ``allocate_refunds``) of the unlinked ``on_account`` portion
    (capped by ``payment.amount - Σ all_links`` so a reallocated payment can
    never be over-linked).
    """
    if payment_ids is not None and not payment_ids:
        return []

    on_account_subq = (
        select(
            PaymentAllocationModel.payment_id.label("payment_id"),
            func.sum(PaymentAllocationModel.amount).label("on_account_amount"),
        )
        .where(
            PaymentAllocationModel.clinic_id == clinic_id,
            PaymentAllocationModel.target_type == "on_account",
        )
        .group_by(PaymentAllocationModel.payment_id)
        .subquery()
    )

    stmt = (
        select(PaymentModel, on_account_subq.c.on_account_amount)
        .join(on_account_subq, on_account_subq.c.payment_id == PaymentModel.id)
        .where(
            PaymentModel.clinic_id == clinic_id,
            PaymentModel.patient_id == patient_id,
        )
        .order_by(PaymentModel.payment_date.asc(), PaymentModel.created_at.asc(), PaymentModel.id)
        .execution_options(populate_existing=True)
    )
    if payment_ids is not None:
        stmt = stmt.where(PaymentModel.id.in_(payment_ids))

    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    found_ids = [payment.id for payment, _ in rows]

    link_rows = (
        await db.execute(
            select(
                InvoicePayment.id,
                InvoicePayment.payment_id,
                InvoicePayment.amount,
                Invoice.budget_id,
            )
            .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
            .where(
                InvoicePayment.clinic_id == clinic_id,
                Invoice.clinic_id == clinic_id,
                InvoicePayment.payment_id.in_(found_ids),
            )
            .order_by(InvoicePayment.created_at, InvoicePayment.id)
        )
    ).all()
    links_by_payment: dict[UUID, list[tuple[UUID, Decimal, UUID | None]]] = {}
    for link_id, pid, amt, budget_id in link_rows:
        links_by_payment.setdefault(pid, []).append((link_id, amt, budget_id))

    refund_rows = (
        await db.execute(
            select(RefundModel.id, RefundModel.payment_id, RefundModel.amount)
            .where(
                RefundModel.clinic_id == clinic_id,
                RefundModel.payment_id.in_(found_ids),
            )
            .order_by(RefundModel.refunded_at, RefundModel.id)
        )
    ).all()
    refunds_by_payment: dict[UUID, list[tuple[UUID, Decimal]]] = {}
    for refund_id, pid, amt in refund_rows:
        refunds_by_payment.setdefault(pid, []).append((refund_id, amt))

    candidates: list[_OnAccountCandidateState] = []
    for payment, on_account_gross in rows:
        all_links = links_by_payment.get(payment.id, [])
        all_links_gross = sum((amt for _, amt, _ in all_links), _ZERO)
        manual_links_gross = sum((amt for _, amt, b_id in all_links if b_id is None), _ZERO)
        gross_cap = max(
            _ZERO,
            min(on_account_gross - manual_links_gross, payment.amount - all_links_gross),
        )
        if gross_cap <= _ZERO:
            continue

        existing_pairs = [(lid, amt) for lid, amt, _ in all_links]
        refunds = refunds_by_payment.get(payment.id, [])
        if not refunds:
            available = gross_cap.quantize(_CENT, rounding=ROUND_HALF_UP)
        else:
            sentinel = uuid4()
            shares = allocate_refunds(
                refunds, payment.amount, [*existing_pairs, (sentinel, gross_cap)]
            )
            available = max(
                _ZERO,
                (gross_cap - sum(shares[sentinel].values(), _ZERO)).quantize(
                    _CENT, rounding=ROUND_HALF_UP
                ),
            )
        if available <= _ZERO:
            continue

        candidates.append(
            _OnAccountCandidateState(
                payment=payment,
                gross_cap=gross_cap,
                available=available,
                existing_link_pairs=existing_pairs,
                refunds=refunds,
            )
        )
    return candidates


async def _load_budget_held_candidates(
    db: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
    *,
    payment_ids: set[UUID] | None = None,
    live_only: bool = False,
) -> list[_BudgetHeldCandidateState]:
    """Load patient payments held on a single quote, with no invoice links and no refunds.

    FIFO order by ``payment_date``, ``created_at``, ``id``.
    Never includes payments already linked to any invoice or with any refund.
    """
    from app.modules.budget.models import Budget

    if payment_ids is not None and not payment_ids:
        return []

    budget_alloc_subq = (
        select(
            PaymentAllocationModel.payment_id.label("payment_id"),
            func.sum(
                case(
                    (PaymentAllocationModel.target_type == "budget", PaymentAllocationModel.amount),
                    else_=_ZERO,
                )
            ).label("budget_amount"),
            func.sum(PaymentAllocationModel.amount).label("total_allocated"),
            func.count(
                func.distinct(
                    case(
                        (
                            PaymentAllocationModel.target_type == "budget",
                            PaymentAllocationModel.budget_id,
                        ),
                        else_=None,
                    )
                )
            ).label("n_budgets"),
            func.min(
                case(
                    (
                        PaymentAllocationModel.target_type == "budget",
                        cast(PaymentAllocationModel.budget_id, String),
                    ),
                    else_=None,
                )
            ).label("budget_id_str"),
        )
        .where(PaymentAllocationModel.clinic_id == clinic_id)
        .group_by(PaymentAllocationModel.payment_id)
        .subquery()
    )

    has_links = exists(
        select(InvoicePayment.id).where(
            InvoicePayment.clinic_id == clinic_id,
            InvoicePayment.payment_id == PaymentModel.id,
        )
    )
    has_refunds = exists(
        select(RefundModel.id).where(
            RefundModel.clinic_id == clinic_id,
            RefundModel.payment_id == PaymentModel.id,
        )
    )

    stmt = (
        select(PaymentModel, budget_alloc_subq.c.budget_id_str)
        .join(budget_alloc_subq, budget_alloc_subq.c.payment_id == PaymentModel.id)
        .options(selectinload(PaymentModel.allocations))
        .where(
            PaymentModel.clinic_id == clinic_id,
            PaymentModel.patient_id == patient_id,
            budget_alloc_subq.c.n_budgets == 1,
            budget_alloc_subq.c.budget_amount == PaymentModel.amount,
            budget_alloc_subq.c.total_allocated == PaymentModel.amount,
            ~has_links,
            ~has_refunds,
        )
        .order_by(PaymentModel.payment_date.asc(), PaymentModel.created_at.asc(), PaymentModel.id)
        .execution_options(populate_existing=True)
    )
    if payment_ids is not None:
        stmt = stmt.where(PaymentModel.id.in_(payment_ids))

    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    budget_ids = {UUID(bid_str) for _, bid_str in rows if bid_str}
    budget_stmt = select(Budget).where(
        Budget.clinic_id == clinic_id,
        Budget.patient_id == patient_id,
        Budget.deleted_at.is_(None),
        Budget.id.in_(budget_ids),
    )
    if live_only:
        budget_stmt = budget_stmt.where(Budget.status.notin_(_TERMINAL_BUDGET_STATUSES))
    budgets = {b.id: b for b in (await db.execute(budget_stmt)).scalars().all()}
    if not budgets:
        return []

    # Total collected per budget (for overpayment surplus check: when other payments
    # already cover the full budget total, this payment is pure surplus → Option B only).
    collected_rows = (
        await db.execute(
            select(
                PaymentAllocationModel.budget_id,
                func.coalesce(func.sum(PaymentAllocationModel.amount), _ZERO),
            )
            .where(
                PaymentAllocationModel.clinic_id == clinic_id,
                PaymentAllocationModel.target_type == "budget",
                PaymentAllocationModel.budget_id.in_(list(budgets.keys())),
            )
            .group_by(PaymentAllocationModel.budget_id)
        )
    ).all()
    total_collected_by_budget = {bid: Decimal(str(tot)) for bid, tot in collected_rows}

    candidates: list[_BudgetHeldCandidateState] = []
    for payment, bid_str in rows:
        if not bid_str:
            continue
        bid = UUID(bid_str)
        budget = budgets.get(bid)
        if budget is None:
            continue
        is_live = budget.status not in _TERMINAL_BUDGET_STATUSES
        other_collected = total_collected_by_budget.get(bid, _ZERO) - payment.amount
        is_pure_surplus = other_collected >= budget.total and budget.total > _ZERO
        can_link = is_live and not is_pure_surplus
        candidates.append(
            _BudgetHeldCandidateState(
                payment=payment,
                budget_id=budget.id,
                budget_number=budget.budget_number,
                budget_status=budget.status,
                budget_total=budget.total,
                available=payment.amount.quantize(_CENT, rounding=ROUND_HALF_UP),
                can_link_invoice=can_link,
            )
        )
    return candidates


class InvoicePaymentService:
    """Operations on the ``invoice_payments`` link table."""

    @staticmethod
    async def list_for_invoice(
        db: AsyncSession, clinic_id: UUID, invoice_id: UUID
    ) -> list[InvoicePayment]:
        result = await db.execute(
            select(InvoicePayment)
            .where(
                InvoicePayment.clinic_id == clinic_id,
                InvoicePayment.invoice_id == invoice_id,
            )
            .options(
                joinedload(InvoicePayment.payment).options(
                    selectinload(PaymentModel.allocations),
                    selectinload(PaymentModel.refunds),
                    joinedload(PaymentModel.recorder),
                    joinedload(PaymentModel.patient),
                )
            )
            .order_by(desc(InvoicePayment.created_at))
        )
        return list(result.scalars().unique().all())

    @staticmethod
    async def list_on_account_candidates(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
        *,
        include_budget_held: bool = False,
    ) -> list[dict]:
        """List available on-account (and optionally budget-held) payments of the invoice's patient.

        Returns an empty list for invoices that cannot receive on-account
        payments (historical, credit note, budget-linked, or not draft/issued/partial).
        Budget-held candidates are only included when ``include_budget_held=True`` and
        the invoice is already ``issued`` or ``partial``.
        """
        invoice = (
            await db.execute(
                select(Invoice).where(
                    Invoice.id == invoice_id,
                    Invoice.clinic_id == clinic_id,
                    Invoice.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if invoice is None:
            raise LookupError("Invoice not found")

        if (
            invoice.is_historical
            or invoice.credit_note_for_id is not None
            or invoice.budget_id is not None
            or invoice.status not in ("draft", "issued", "partial")
        ):
            return []

        credited_total = (await compute_credited_totals(db, clinic_id, [invoice.id])).get(
            invoice.id, _ZERO
        )
        if is_invoice_fully_credited(
            total=invoice.total,
            credited_total=credited_total,
            is_historical=invoice.is_historical,
            credit_note_for_id=invoice.credit_note_for_id,
        ):
            return []

        _, balance_due = await compute_paid_summary(db, clinic_id, invoice.id)
        if balance_due <= _ZERO:
            return []

        candidates = await _load_on_account_candidates(db, clinic_id, invoice.patient_id)
        result: list[dict] = [
            {
                "id": c.payment.id,
                "payment_date": c.payment.payment_date,
                "method": c.payment.method,
                "amount": c.payment.amount,
                "available": c.available,
                "reference": c.payment.reference,
                "notes": c.payment.notes,
                "source_type": "on_account",
                "budget_id": None,
                "budget_number": None,
                "budget_status": None,
                "can_link_invoice": False,
                "line_match_warning": False,
                "unmatched_line_count": 0,
            }
            for c in candidates
        ]

        if include_budget_held and invoice.status in ("issued", "partial"):
            budget_cands = await _load_budget_held_candidates(db, clinic_id, invoice.patient_id)
            if budget_cands:
                from app.modules.budget.models import BudgetItem

                inv_items = list(
                    (
                        await db.execute(
                            select(InvoiceItem)
                            .where(
                                InvoiceItem.clinic_id == clinic_id,
                                InvoiceItem.invoice_id == invoice.id,
                            )
                            .order_by(InvoiceItem.display_order, InvoiceItem.id)
                        )
                    )
                    .scalars()
                    .all()
                )
                probes = [(it.catalog_item_id, it.quantity, it.unit_price) for it in inv_items]
                linkable_budget_ids = {c.budget_id for c in budget_cands if c.can_link_invoice}
                bitems_by_budget: dict[UUID, list[BudgetItem]] = {}
                if linkable_budget_ids:
                    all_bitems = (
                        (
                            await db.execute(
                                select(BudgetItem)
                                .where(
                                    BudgetItem.clinic_id == clinic_id,
                                    BudgetItem.budget_id.in_(list(linkable_budget_ids)),
                                )
                                .order_by(BudgetItem.display_order, BudgetItem.id)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for bi in all_bitems:
                        bitems_by_budget.setdefault(bi.budget_id, []).append(bi)

                for bc in budget_cands:
                    unmatched = 0
                    if bc.can_link_invoice and probes:
                        _, _, unmatched = _match_lines_to_budget_items(
                            probes, bitems_by_budget.get(bc.budget_id, [])
                        )
                    result.append(
                        {
                            "id": bc.payment.id,
                            "payment_date": bc.payment.payment_date,
                            "method": bc.payment.method,
                            "amount": bc.payment.amount,
                            "available": bc.available,
                            "reference": bc.payment.reference,
                            "notes": bc.payment.notes,
                            "source_type": "budget",
                            "budget_id": bc.budget_id,
                            "budget_number": bc.budget_number,
                            "budget_status": bc.budget_status,
                            "can_link_invoice": bc.can_link_invoice,
                            "line_match_warning": bc.can_link_invoice and unmatched > 0,
                            "unmatched_line_count": unmatched,
                        }
                    )

        return result

    @staticmethod
    async def apply_on_account(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
        actor_id: UUID,
        *,
        payment_id: UUID | None = None,
        payment_ids: list[UUID] | None = None,
        amount: Decimal | None = None,
    ) -> tuple[list[InvoicePayment], str, Decimal, Decimal, Decimal]:
        """Link existing on-account payments of the patient to a manual invoice.

        Lock order is ``Payment`` (ordered by id) → ``Invoice`` to match
        ``payments.workflow.refund_payment`` and serialize concurrent applies
        both on the same invoice and across two invoices sharing a payment.
        Idempotent-safe: when nothing is available or nothing is due on an
        eligible invoice, returns empty links without modifying state.
        """
        from .workflow import InvoiceWorkflowService

        invoice = (
            await db.execute(
                select(Invoice).where(
                    Invoice.id == invoice_id,
                    Invoice.clinic_id == clinic_id,
                    Invoice.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if invoice is None:
            raise LookupError("Invoice not found")

        _validate_manual_invoice_for_on_account(invoice)
        await _assert_not_fully_credited_for_on_account(db, clinic_id, invoice)

        selected_ids: set[UUID] | None
        if payment_id is not None:
            selected_ids = {payment_id}
        elif payment_ids is not None:
            selected_ids = set(payment_ids)
        else:
            selected_ids = None

        # Read candidates only from the rows we lock. A payment committed
        # between the lock and the candidate read belongs to a later apply.
        payment_ids_to_lock = selected_ids
        if payment_ids_to_lock is None:
            payment_ids_to_lock = select(PaymentAllocationModel.payment_id).where(
                PaymentAllocationModel.clinic_id == clinic_id,
                PaymentAllocationModel.target_type == "on_account",
            )
        locked_ids = set(
            await db.scalars(
                select(PaymentModel.id)
                .where(
                    PaymentModel.clinic_id == clinic_id,
                    PaymentModel.patient_id == invoice.patient_id,
                    PaymentModel.id.in_(payment_ids_to_lock),
                )
                .order_by(PaymentModel.id)
                .with_for_update()
            )
        )
        if selected_ids is not None and locked_ids != selected_ids:
            raise LookupError("Payment not found")

        # Lock the invoice row and refresh its columns to see post-lock status.
        await db.execute(
            select(Invoice.id)
            .where(Invoice.id == invoice_id, Invoice.clinic_id == clinic_id)
            .with_for_update()
        )
        columns = [attr.key for attr in inspect(Invoice).column_attrs]
        await db.refresh(invoice, attribute_names=columns)
        _validate_manual_invoice_for_on_account(invoice)
        await _assert_not_fully_credited_for_on_account(db, clinic_id, invoice)

        total_paid_before, balance_due = await compute_paid_summary(db, clinic_id, invoice_id)
        if balance_due <= _ZERO or not locked_ids:
            return [], invoice.status, total_paid_before, balance_due, _ZERO

        remaining = min(balance_due, amount) if amount is not None else balance_due
        candidates = await _load_on_account_candidates(
            db, clinic_id, invoice.patient_id, payment_ids=locked_ids
        )

        created_links: list[InvoicePayment] = []
        for cand in candidates:
            if remaining <= _ZERO:
                break
            wanted = min(cand.available, remaining)
            if wanted <= _ZERO:
                continue
            take = _gross_for_net_with_links(
                payment_amount=cand.payment.amount,
                refunds=cand.refunds,
                existing_links=cand.existing_link_pairs,
                wanted=wanted,
                cap=cand.gross_cap,
            )
            if take <= _ZERO:
                continue

            link = InvoicePayment(
                clinic_id=clinic_id,
                invoice_id=invoice_id,
                payment_id=cand.payment.id,
                amount=take,
                created_by=actor_id,
            )
            db.add(link)
            created_links.append(link)

            if not cand.refunds:
                applied_net = take
            else:
                sentinel = uuid4()
                shares = allocate_refunds(
                    cand.refunds,
                    cand.payment.amount,
                    [*cand.existing_link_pairs, (sentinel, take)],
                )
                applied_net = take - sum(shares[sentinel].values(), _ZERO)
            remaining -= applied_net

        if created_links:
            await db.flush()
            await InvoiceWorkflowService.recalc_invoice_status(db, invoice, actor_id=actor_id)

        total_paid_after, balance_due_after = await compute_paid_summary(db, clinic_id, invoice_id)
        applied_amount = max(_ZERO, total_paid_after - total_paid_before)
        return created_links, invoice.status, total_paid_after, balance_due_after, applied_amount

    @staticmethod
    async def apply_on_account_with_budget_actions(
        db: AsyncSession,
        clinic_id: UUID,
        invoice_id: UUID,
        actor_id: UUID,
        *,
        payment_id: UUID | None = None,
        payment_ids: list[UUID] | None = None,
        amount: Decimal | None = None,
        budget_actions: list[tuple[UUID, str]] | None = None,
    ) -> tuple[list[InvoicePayment], str, Decimal, Decimal, Decimal, UUID | None, int, list[str]]:
        """Apply on-account payments and/or explicit budget-held payment actions in one transaction.

        Lock order: ``Payment`` (ordered by id) → ``Budget`` (ordered by id) → ``Invoice``.
        """
        if not budget_actions:
            links, st, paid, due, applied = await InvoicePaymentService.apply_on_account(
                db,
                clinic_id,
                invoice_id,
                actor_id,
                payment_id=payment_id,
                payment_ids=payment_ids,
                amount=amount,
            )
            return links, st, paid, due, applied, None, 0, []

        from app.modules.budget.models import Budget, BudgetItem
        from app.modules.payments.workflow import PaymentWorkflowError, reallocate_payment

        from .payment_bridge import lock_budget, reconcile_payment
        from .workflow import InvoiceWorkflowService

        invoice = (
            await db.execute(
                select(Invoice).where(
                    Invoice.id == invoice_id,
                    Invoice.clinic_id == clinic_id,
                    Invoice.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if invoice is None:
            raise LookupError("Invoice not found")

        seen_action_pids: set[UUID] = set()
        for pid, mode in budget_actions:
            if pid in seen_action_pids:
                raise OnAccountApplyConflictError("Duplicate payment_id in budget_actions")
            if mode not in ("link_invoice", "reallocate"):
                raise OnAccountApplyConflictError(f"Unsupported budget action mode '{mode}'")
            seen_action_pids.add(pid)

        on_account_selected_ids: set[UUID] = set()
        if payment_id is not None:
            on_account_selected_ids = {payment_id}
        elif payment_ids is not None:
            on_account_selected_ids = set(payment_ids)
        on_account_selected_ids -= seen_action_pids

        all_target_pids = seen_action_pids | on_account_selected_ids

        # 1. Lock all involved Payments in stable id order.
        locked_pids = set(
            await db.scalars(
                select(PaymentModel.id)
                .where(
                    PaymentModel.clinic_id == clinic_id,
                    PaymentModel.patient_id == invoice.patient_id,
                    PaymentModel.id.in_(all_target_pids),
                )
                .order_by(PaymentModel.id)
                .with_for_update()
            )
        )
        if locked_pids != all_target_pids:
            raise LookupError("Payment not found")

        # Discover budgets referenced by budget_actions so we lock them BEFORE Invoice.
        alloc_budget_rows = (
            await db.execute(
                select(PaymentAllocationModel.payment_id, PaymentAllocationModel.budget_id).where(
                    PaymentAllocationModel.clinic_id == clinic_id,
                    PaymentAllocationModel.payment_id.in_(seen_action_pids),
                    PaymentAllocationModel.target_type == "budget",
                    PaymentAllocationModel.budget_id.is_not(None),
                )
            )
        ).all()
        budgets_by_payment: dict[UUID, set[UUID]] = {}
        for pid, bid in alloc_budget_rows:
            if bid is not None:
                budgets_by_payment.setdefault(pid, set()).add(bid)

        all_budget_ids = sorted({bid for bids in budgets_by_payment.values() for bid in bids})
        # 2. Lock Budgets in stable id order.
        for bid in all_budget_ids:
            await lock_budget(db, clinic_id, bid)

        # 3. Lock Invoice and refresh columns.
        await db.execute(
            select(Invoice.id)
            .where(Invoice.id == invoice_id, Invoice.clinic_id == clinic_id)
            .with_for_update()
        )
        columns = [attr.key for attr in inspect(Invoice).column_attrs]
        await db.refresh(invoice, attribute_names=columns)

        total_paid_before, balance_due = await compute_paid_summary(db, clinic_id, invoice_id)

        # Idempotent repeat check for Option A: if this invoice is already linked to the
        # target budget and already settled with the exact payment(s), return no-op.
        link_actions = [(pid, mode) for pid, mode in budget_actions if mode == "link_invoice"]
        reallocate_actions = [(pid, mode) for pid, mode in budget_actions if mode == "reallocate"]
        if (
            link_actions
            and not reallocate_actions
            and not on_account_selected_ids
            and invoice.budget_id is not None
            and balance_due <= _ZERO
        ):
            target_bids = {
                next(iter(budgets_by_payment.get(pid, set())), None) for pid, _ in link_actions
            }
            if target_bids == {invoice.budget_id}:
                existing_for_inv = set(
                    await db.scalars(
                        select(InvoicePayment.payment_id).where(
                            InvoicePayment.clinic_id == clinic_id,
                            InvoicePayment.invoice_id == invoice_id,
                            InvoicePayment.payment_id.in_([pid for pid, _ in link_actions]),
                        )
                    )
                )
                if existing_for_inv == {pid for pid, _ in link_actions}:
                    return (
                        [],
                        invoice.status,
                        total_paid_before,
                        balance_due,
                        _ZERO,
                        invoice.budget_id,
                        0,
                        [],
                    )

        _validate_manual_invoice_for_on_account(invoice)
        await _assert_not_fully_credited_for_on_account(db, clinic_id, invoice)

        if balance_due <= _ZERO:
            return [], invoice.status, total_paid_before, balance_due, _ZERO, None, 0, []

        # Validate budget-held candidates post-lock (guards against concurrent apply/refund).
        budget_cands_list = await _load_budget_held_candidates(
            db, clinic_id, invoice.patient_id, payment_ids=seen_action_pids
        )
        budget_cands = {c.payment.id: c for c in budget_cands_list}

        # Validate Option A consistency (at most one live linkable budget).
        link_budget_ids: set[UUID] = set()
        for pid, _ in link_actions:
            cand = budget_cands.get(pid)
            if cand is None:
                continue  # already used by a concurrent call; idempotent skip below
            if not cand.can_link_invoice:
                raise OnAccountApplyConflictError(
                    f"Quote {cand.budget_number} ({cand.budget_status}) cannot be linked to this invoice; move the payment instead"
                )
            link_budget_ids.add(cand.budget_id)
        if len(link_budget_ids) > 1:
            raise OnAccountApplyConflictError(
                "Cannot link an invoice to more than one quote at the same time"
            )

        remaining = min(balance_due, amount) if amount is not None else balance_due
        created_links: list[InvoicePayment] = []
        warnings: list[str] = []
        linked_budget_id: UUID | None = None
        unmatched_line_count = 0

        # Step A: Apply any explicitly selected on_account payments first.
        if on_account_selected_ids and remaining > _ZERO:
            oa_cands = await _load_on_account_candidates(
                db, clinic_id, invoice.patient_id, payment_ids=on_account_selected_ids
            )
            for cand in oa_cands:
                if remaining <= _ZERO:
                    break
                wanted = min(cand.available, remaining)
                if wanted <= _ZERO:
                    continue
                take = _gross_for_net_with_links(
                    payment_amount=cand.payment.amount,
                    refunds=cand.refunds,
                    existing_links=cand.existing_link_pairs,
                    wanted=wanted,
                    cap=cand.gross_cap,
                )
                if take <= _ZERO:
                    continue
                link = InvoicePayment(
                    clinic_id=clinic_id,
                    invoice_id=invoice_id,
                    payment_id=cand.payment.id,
                    amount=take,
                    created_by=actor_id,
                )
                db.add(link)
                created_links.append(link)
                if not cand.refunds:
                    applied_net = take
                else:
                    sentinel = uuid4()
                    shares = allocate_refunds(
                        cand.refunds,
                        cand.payment.amount,
                        [*cand.existing_link_pairs, (sentinel, take)],
                    )
                    applied_net = take - sum(shares[sentinel].values(), _ZERO)
                remaining -= applied_net

        # Step B: Option B (reallocate needed amount from budget -> on_account, then link).
        for pid, _ in reallocate_actions:
            if remaining <= _ZERO:
                break
            cand = budget_cands.get(pid)
            if cand is None:
                continue
            needed = min(cand.available, remaining).quantize(_CENT, rounding=ROUND_HALF_UP)
            if needed <= _ZERO:
                continue
            leftover_on_budget = (cand.payment.amount - needed).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
            new_allocs: list[dict] = []
            if leftover_on_budget > _ZERO:
                new_allocs.append(
                    {
                        "target_type": "budget",
                        "target_id": cand.budget_id,
                        "amount": leftover_on_budget,
                    }
                )
            new_allocs.append({"target_type": "on_account", "target_id": None, "amount": needed})
            try:
                await reallocate_payment(
                    db,
                    clinic_id=clinic_id,
                    payment=cand.payment,
                    new_allocations=new_allocs,
                    changed_by=actor_id,
                )
            except PaymentWorkflowError as exc:
                raise OnAccountApplyConflictError(str(exc)) from exc

            link = InvoicePayment(
                clinic_id=clinic_id,
                invoice_id=invoice_id,
                payment_id=cand.payment.id,
                amount=needed,
                created_by=actor_id,
            )
            db.add(link)
            created_links.append(link)
            remaining -= needed

        if created_links:
            await db.flush()
            await InvoiceWorkflowService.recalc_invoice_status(db, invoice, actor_id=actor_id)

        # Step C: Option A (link invoice + matching lines to live quote, then reconcile_payment).
        active_link_cands = [budget_cands[pid] for pid, _ in link_actions if pid in budget_cands]
        if active_link_cands and remaining > _ZERO:
            target_budget_id = active_link_cands[0].budget_id
            budget = (
                await db.execute(
                    select(Budget).where(
                        Budget.id == target_budget_id,
                        Budget.clinic_id == clinic_id,
                        Budget.patient_id == invoice.patient_id,
                        Budget.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if budget is None or budget.status in _TERMINAL_BUDGET_STATUSES:
                raise OnAccountApplyConflictError("Target quote is not available to link")

            existing_link_ids_before = set(
                await db.scalars(
                    select(InvoicePayment.id).where(
                        InvoicePayment.clinic_id == clinic_id,
                        InvoicePayment.invoice_id == invoice_id,
                    )
                )
            )

            invoice.budget_id = budget.id
            linked_budget_id = budget.id

            inv_items = list(
                (
                    await db.execute(
                        select(InvoiceItem)
                        .where(
                            InvoiceItem.clinic_id == clinic_id,
                            InvoiceItem.invoice_id == invoice.id,
                        )
                        .order_by(InvoiceItem.display_order, InvoiceItem.id)
                    )
                )
                .scalars()
                .all()
            )
            bitems = list(
                (
                    await db.execute(
                        select(BudgetItem)
                        .where(
                            BudgetItem.clinic_id == clinic_id,
                            BudgetItem.budget_id == budget.id,
                        )
                        .order_by(BudgetItem.display_order, BudgetItem.id)
                    )
                )
                .scalars()
                .all()
            )
            probes = [(it.catalog_item_id, it.quantity, it.unit_price) for it in inv_items]
            matched_map, _, unmatched_line_count = _match_lines_to_budget_items(probes, bitems)
            matched_bitem_ids: list[UUID] = []
            for idx, bitem_id in matched_map.items():
                if inv_items[idx].budget_item_id is None:
                    inv_items[idx].budget_item_id = bitem_id
                    matched_bitem_ids.append(bitem_id)

            await db.flush()
            if matched_bitem_ids:
                await resync_invoiced_quantities(db, clinic_id, matched_bitem_ids)
            if unmatched_line_count > 0:
                warnings.append(
                    f"{unmatched_line_count} invoice line(s) did not match a quote line; "
                    f"quote {budget.budget_number} may still offer to invoice them."
                )

            for cand in active_link_cands:
                await reconcile_payment(
                    db,
                    clinic_id=clinic_id,
                    payment_id=cand.payment.id,
                    actor_id=actor_id,
                    prefer_invoice_id=invoice.id,
                )

            new_reconcile_links = list(
                (
                    await db.execute(
                        select(InvoicePayment).where(
                            InvoicePayment.clinic_id == clinic_id,
                            InvoicePayment.invoice_id == invoice_id,
                            InvoicePayment.id.notin_(existing_link_ids_before)
                            if existing_link_ids_before
                            else True,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for lnk in new_reconcile_links:
                if lnk not in created_links:
                    created_links.append(lnk)

        await db.refresh(invoice, attribute_names=["status", "budget_id"])
        total_paid_after, balance_due_after = await compute_paid_summary(db, clinic_id, invoice_id)
        applied_amount = max(_ZERO, total_paid_after - total_paid_before)
        return (
            created_links,
            invoice.status,
            total_paid_after,
            balance_due_after,
            applied_amount,
            linked_budget_id,
            unmatched_line_count,
            warnings,
        )


async def find_matching_budgets_for_items(
    db: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
    items: Sequence[tuple[UUID | None, int, Decimal]],
) -> list[dict]:
    """Find live quotes of ``patient_id`` with uninvoiced lines matching ``items`` (D2/D4).

    A quote qualifies when at least one probe item matches a quote line on
    ``catalog_item_id`` with sufficient remaining ``quantity - invoiced_quantity``.
    Exact unit-price matches propose linking ``budget_item_id``; installment matches
    (same catalog item + available quantity, different unit price) propose linking only
    ``budget_id`` so ``invoiced_quantity`` is not prematurely exhausted.
    """
    from app.modules.budget.models import Budget, BudgetItem

    if not items or all(cat_id is None for cat_id, _, _ in items):
        return []

    budgets = list(
        (
            await db.execute(
                select(Budget)
                .where(
                    Budget.clinic_id == clinic_id,
                    Budget.patient_id == patient_id,
                    Budget.deleted_at.is_(None),
                    Budget.status.notin_(_TERMINAL_BUDGET_STATUSES),
                )
                .order_by(desc(Budget.created_at), Budget.id)
            )
        )
        .scalars()
        .all()
    )
    if not budgets:
        return []

    budget_ids = [b.id for b in budgets]
    all_bitems = (
        (
            await db.execute(
                select(BudgetItem)
                .where(
                    BudgetItem.clinic_id == clinic_id,
                    BudgetItem.budget_id.in_(budget_ids),
                )
                .order_by(BudgetItem.display_order, BudgetItem.id)
            )
        )
        .scalars()
        .all()
    )
    bitems_by_budget: dict[UUID, list[BudgetItem]] = {}
    for bi in all_bitems:
        bitems_by_budget.setdefault(bi.budget_id, []).append(bi)

    results: list[dict] = []
    for budget in budgets:
        bitems = bitems_by_budget.get(budget.id, [])
        if not bitems:
            continue
        matched_map, installment_indices, unmatched_count = _match_lines_to_budget_items(
            items, bitems
        )
        if not matched_map and not installment_indices:
            continue
        matches = [
            {
                "item_index": idx,
                "budget_item_id": matched_map.get(idx),
                "exact_price_match": idx in matched_map,
                "is_installment_match": idx in installment_indices,
            }
            for idx in range(len(items))
            if idx in matched_map or idx in installment_indices
        ]
        results.append(
            {
                "budget_id": budget.id,
                "budget_number": budget.budget_number,
                "status": budget.status,
                "total": budget.total,
                "matches": matches,
                "has_installment_match": bool(installment_indices),
                "unmatched_count": unmatched_count,
            }
        )
    return results


async def link_draft_invoice_to_budget(
    db: AsyncSession,
    clinic_id: UUID,
    invoice_id: UUID,
    budget_id: UUID,
    *,
    link_items: bool = True,
) -> tuple[Invoice, int]:
    """Attach a manual draft invoice to a live quote of the same patient (D2/D4)."""
    from app.modules.budget.models import Budget, BudgetItem

    from .payment_bridge import lock_budget

    invoice = (
        await db.execute(
            select(Invoice).where(
                Invoice.id == invoice_id,
                Invoice.clinic_id == clinic_id,
                Invoice.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise LookupError("Invoice not found")
    if invoice.status != "draft":
        raise OnAccountApplyConflictError("Only draft invoices can be linked to a quote here")
    if invoice.budget_id is not None:
        raise OnAccountApplyConflictError("Invoice is already linked to a quote")
    if invoice.credit_note_for_id is not None or invoice.is_historical:
        raise OnAccountApplyConflictError("Credit notes and historical invoices cannot be linked")

    await lock_budget(db, clinic_id, budget_id)
    await db.execute(
        select(Invoice.id)
        .where(Invoice.id == invoice_id, Invoice.clinic_id == clinic_id)
        .with_for_update()
    )

    budget = (
        await db.execute(
            select(Budget).where(
                Budget.id == budget_id,
                Budget.clinic_id == clinic_id,
                Budget.patient_id == invoice.patient_id,
                Budget.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if budget is None:
        raise LookupError("Budget not found for this patient")
    if budget.status in _TERMINAL_BUDGET_STATUSES:
        raise OnAccountApplyConflictError(
            f"Cannot link an invoice to a budget with status '{budget.status}'"
        )

    invoice.budget_id = budget.id
    unmatched = 0
    if link_items:
        inv_items = list(
            (
                await db.execute(
                    select(InvoiceItem)
                    .where(
                        InvoiceItem.clinic_id == clinic_id,
                        InvoiceItem.invoice_id == invoice.id,
                    )
                    .order_by(InvoiceItem.display_order, InvoiceItem.id)
                )
            )
            .scalars()
            .all()
        )
        bitems = list(
            (
                await db.execute(
                    select(BudgetItem)
                    .where(
                        BudgetItem.clinic_id == clinic_id,
                        BudgetItem.budget_id == budget.id,
                    )
                    .order_by(BudgetItem.display_order, BudgetItem.id)
                )
            )
            .scalars()
            .all()
        )
        probes = [(it.catalog_item_id, it.quantity, it.unit_price) for it in inv_items]
        matched_map, _, unmatched = _match_lines_to_budget_items(probes, bitems)
        matched_bitem_ids: list[UUID] = []
        for idx, bitem_id in matched_map.items():
            if inv_items[idx].budget_item_id is None:
                inv_items[idx].budget_item_id = bitem_id
                matched_bitem_ids.append(bitem_id)
        await db.flush()
        if matched_bitem_ids:
            await resync_invoiced_quantities(db, clinic_id, matched_bitem_ids)
    else:
        await db.flush()

    return invoice, unmatched
