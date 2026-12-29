"""Billing report service."""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import and_, desc, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.auth.models import User
from app.core.utils.dates import clinic_today_for
from app.modules.billing.models import Invoice, InvoiceItem, InvoicePayment, InvoiceSeries
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import VatType
from app.modules.reports.services.financial import open_receivables


async def _imputed_links_in_period(
    db: AsyncSession, clinic_id: UUID, date_from: date, date_to: date
) -> list[tuple[str, Decimal]]:
    """``(method, amount)`` of every invoice link whose payment is dated in the period.

    Cut on ``Payment.payment_date`` (#1313). ``amount`` is what the link
    brought to its invoice (``billing.service.imputed_link_amounts``, #1030).
    """
    from app.modules.billing.service import imputed_link_amounts
    from app.modules.payments.models import Payment as PaymentModel

    rows = (
        await db.execute(
            select(
                InvoicePayment.id,
                InvoicePayment.payment_id,
                InvoicePayment.amount,
                InvoicePayment.created_at,
                PaymentModel.method,
            )
            .join(PaymentModel, PaymentModel.id == InvoicePayment.payment_id)
            .join(Invoice, Invoice.id == InvoicePayment.invoice_id)
            .where(
                InvoicePayment.clinic_id == clinic_id,
                Invoice.is_historical.is_(False),
                PaymentModel.payment_date >= date_from,
                PaymentModel.payment_date <= date_to,
            )
        )
    ).all()
    imputed = await imputed_link_amounts(db, clinic_id, [row[:4] for row in rows])
    return [(row[4], imputed[row[0]]) for row in rows]


class BillingReportService:
    """Service for billing reports."""

    @staticmethod
    async def top_clients_by_billing(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Top patients by gross invoiced amount in a period.

        **Invoice axis only.** Sums issued invoice totals; never references
        payments. Keep this single-axis so it cannot surface the
        invoiced-vs-collected difference (off-books rule).
        """
        from app.modules.patients.models import Patient

        result = await db.execute(
            select(
                Invoice.patient_id,
                func.concat(Patient.first_name, " ", Patient.last_name).label("patient_name"),
                func.coalesce(func.sum(Invoice.total), Decimal("0")).label("total_invoiced"),
                func.count(Invoice.id).label("invoice_count"),
            )
            .join(Patient, Patient.id == Invoice.patient_id)
            .where(
                Invoice.clinic_id == clinic_id,
                Invoice.status.notin_(["draft", "voided"]),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
            .group_by(Invoice.patient_id, Patient.first_name, Patient.last_name)
            .order_by(desc("total_invoiced"))
            .limit(limit)
        )
        return [
            {
                "patient_id": str(row.patient_id),
                "patient_name": row.patient_name,
                "total_invoiced": float(row.total_invoiced),
                "invoice_count": int(row.invoice_count),
            }
            for row in result.all()
        ]

    @staticmethod
    async def get_patient_summary(
        db: AsyncSession,
        clinic_id: UUID,
        patient_id: UUID,
    ) -> dict[str, Any]:
        """Get billing summary for a specific patient.

        Returns:
            - total_budgeted: Sum of all quotes, each quote number once
              (its latest live version)
            - total_discount: Sum of line + global discounts on those versions
            - work_in_progress: Sum of accepted budgets not yet fully invoiced
            - work_completed: Sum of accepted budgets fully invoiced
            - total_invoiced: Sum of issued invoices
            - total_paid: Sum of payments
            - balance_pending: Balance due on operational invoices
        """
        from sqlalchemy import case

        # Budget aggregation. The ``completed`` budget status was removed in
        # 2026-04 (budget/CLAUDE.md): financial closure on the budget axis is
        # "fully invoiced" — every line's derived ``invoiced_quantity`` cache
        # has reached its ``quantity``. ``work_in_progress`` is the
        # complement, so the two tiles partition the accepted total (#242).
        items_state = (
            select(
                BudgetItem.budget_id.label("budget_id"),
                func.bool_and(BudgetItem.invoiced_quantity >= BudgetItem.quantity).label(
                    "fully_invoiced"
                ),
            )
            .join(Budget, Budget.id == BudgetItem.budget_id)
            .where(
                BudgetItem.clinic_id == clinic_id,
                Budget.clinic_id == clinic_id,
                Budget.patient_id == patient_id,
            )
            .group_by(BudgetItem.budget_id)
            .subquery()
        )
        # Budgets with no items have no row in ``items_state`` → not completed.
        fully_invoiced = func.coalesce(items_state.c.fully_invoiced, False)

        # A quote number counts once in ``total_budgeted`` / ``total_discount``:
        # resend and duplicate create a new version with the same number
        # (``BudgetService.next_version``), and summing every row counted a
        # quote rejected as v1 and accepted as v2 twice (#1640). The latest
        # live (not deleted) version stands for the quote. The work KPIs
        # stay per accepted row: an accepted version keeps its contract
        # after a newer draft is duplicated from it.
        latest = (
            select(
                Budget.budget_number.label("budget_number"),
                func.max(Budget.version).label("version"),
            )
            .where(
                Budget.clinic_id == clinic_id,
                Budget.patient_id == patient_id,
                Budget.deleted_at.is_(None),
            )
            .group_by(Budget.budget_number)
            .subquery()
        )
        is_latest = latest.c.version.isnot(None)

        budget_result = await db.execute(
            select(
                func.coalesce(
                    func.sum(case((is_latest, Budget.total), else_=0)), Decimal("0")
                ).label("total_budgeted"),
                func.coalesce(
                    func.sum(case((is_latest, Budget.total_discount), else_=0)), Decimal("0")
                ).label("total_discount"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(Budget.status == "accepted", not_(fully_invoiced)),
                                Budget.total,
                            ),
                            else_=0,
                        )
                    ),
                    Decimal("0"),
                ).label("work_in_progress"),
                func.coalesce(
                    func.sum(
                        case(
                            (and_(Budget.status == "accepted", fully_invoiced), Budget.total),
                            else_=0,
                        )
                    ),
                    Decimal("0"),
                ).label("work_completed"),
            )
            .select_from(Budget)
            .outerjoin(items_state, items_state.c.budget_id == Budget.id)
            .outerjoin(
                latest,
                and_(
                    latest.c.budget_number == Budget.budget_number,
                    latest.c.version == Budget.version,
                ),
            )
            .where(
                Budget.clinic_id == clinic_id,
                Budget.patient_id == patient_id,
                Budget.deleted_at.is_(None),
            )
        )
        budget_totals = budget_result.one()

        # Invoice aggregation (only issued, partial, paid). ``total_paid``
        # comes from ``invoice_payments`` since the legacy cached column
        # was removed when payments became its own module.
        # Same refund-aware arithmetic as the invoice detail/list views
        # (``compute_paid_summaries_for_invoices``) so this tab never
        # disagrees with the invoice page (issue #178).
        from app.modules.billing.service import compute_paid_summaries_for_invoices

        invoice_rows = await db.execute(
            select(Invoice.id, Invoice.total, Invoice.is_historical).where(
                Invoice.clinic_id == clinic_id,
                Invoice.patient_id == patient_id,
                Invoice.status.in_(["issued", "partial", "paid"]),
                Invoice.deleted_at.is_(None),
            )
        )
        invoices = invoice_rows.all()
        total_invoiced = sum((row.total for row in invoices), Decimal("0"))
        operational_invoiced = sum(
            (row.total for row in invoices if not row.is_historical), Decimal("0")
        )
        paid_by_invoice = await compute_paid_summaries_for_invoices(
            db, clinic_id, [row.id for row in invoices]
        )
        total_paid = sum((paid for paid, _ in paid_by_invoice.values()), Decimal("0"))
        # Net across all operational documents (originals + negative credit notes)
        # minus net collections: avoids double-counting a credit note once on the
        # original's netted balance_due and again on the credit note's own row.
        balance_pending = operational_invoiced - total_paid

        return {
            "patient_id": patient_id,
            "total_budgeted": budget_totals.total_budgeted,
            "total_discount": budget_totals.total_discount,
            "work_in_progress": budget_totals.work_in_progress,
            "work_completed": budget_totals.work_completed,
            "total_invoiced": total_invoiced,
            "total_paid": total_paid,
            "balance_pending": balance_pending,
        }

    @staticmethod
    async def get_summary(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> dict[str, Any]:
        """Get billing summary for a period.

        Returns:
            - total_invoiced: Total amount invoiced (issued invoices in period)
            - total_paid: Total payments received in period
            - total_pending: Total balance due (all outstanding invoices)
            - invoice_count: Number of invoices issued in period
            - paid_count: Number of fully paid invoices in period
            - overdue_count: Number of overdue invoices (all time)
            - vat_breakdown: VAT breakdown by rate
        """
        # Get totals for issued invoices in the period. ``total_pending``
        # is the sum of invoice totals minus their imputed payments.
        result = await db.execute(
            select(
                func.count(Invoice.id).label("invoice_count"),
                func.coalesce(func.sum(Invoice.total), Decimal("0")).label("total_invoiced"),
            ).where(
                Invoice.clinic_id == clinic_id,
                Invoice.status.notin_(["draft", "voided"]),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
        )
        totals = result.one()

        from app.modules.billing.service import compute_paid_summaries_for_invoices

        # ``total_pending`` is what the clinic's open receivables still owe:
        # the aging buckets' rows (``open_receivables``: issued/partial, no
        # history, no credit notes, each invoice netted with its own live
        # credit notes, #1312) minus their imputed payments through the
        # refund-aware helper the invoice page and the patient tab use
        # (#690). An issued credit note is the patient's credit, not a
        # negative receivable: summing it here cancelled other patients'
        # unpaid invoices. An invoice paid past its net counts as 0, not as
        # a negative that hides someone else's debt.
        receivables = open_receivables(clinic_id)
        net_by_invoice: dict[UUID, Decimal] = {
            invoice_id: net
            for invoice_id, net in await db.execute(select(receivables.c.id, receivables.c.net))
        }
        paid_by_invoice = await compute_paid_summaries_for_invoices(
            db, clinic_id, list(net_by_invoice)
        )
        total_pending = sum(
            (
                max(Decimal("0"), net - paid_by_invoice[invoice_id][0])
                for invoice_id, net in net_by_invoice.items()
            ),
            Decimal("0"),
        )

        # Total paid in period for billed invoices. Computed from the
        # InvoicePayment link table — this represents the fiscal "cobrado
        # via factura" view (legitimate, fiscal-axis report). The
        # patient-centric "total collected" lives in the payments
        # module's own reports.
        #
        # Cut on ``Payment.payment_date``, the collection day the user
        # entered, like ``get_by_payment_method`` and the payments
        # reports (#1313). The link's ``created_at`` is when the payment
        # was imputed (an advance swept into an invoice on issue day),
        # not when the money came in, so it put backdated payments on
        # the wrong day and split the two billing cards (#919 cut the
        # link instant on the clinic's days; the axis itself was wrong).
        #
        # Each link counts what it brought to the invoice
        # (``imputed_link_amounts``): a link sized over a refund its payment
        # had already had (#1030) does not count that refund as collected.
        # A refund made after the link is not netted (gross on purpose, see
        # ``test_total_paid_stays_gross_on_purpose``).
        imputed = await _imputed_links_in_period(db, clinic_id, date_from, date_to)
        total_paid = sum((amount for _method, amount in imputed), Decimal("0"))

        # Count paid invoices
        result = await db.execute(
            select(func.count(Invoice.id)).where(
                Invoice.clinic_id == clinic_id,
                Invoice.status == "paid",
                Invoice.is_historical.is_(False),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
        )
        paid_count = result.scalar() or 0

        # Count overdue invoices — billing's shared predicate (credit notes
        # are never overdue, #1090).
        from app.modules.billing.service import overdue_invoice_conditions

        today = await clinic_today_for(db, clinic_id)
        result = await db.execute(
            select(func.count(Invoice.id)).where(
                Invoice.clinic_id == clinic_id,
                *overdue_invoice_conditions(today),
                Invoice.deleted_at.is_(None),
            )
        )
        overdue_count = result.scalar() or 0

        # Get VAT breakdown
        vat_breakdown = await BillingReportService._get_vat_breakdown(
            db, clinic_id, date_from, date_to
        )

        return {
            "period_start": date_from,
            "period_end": date_to,
            "total_invoiced": totals.total_invoiced,
            "total_paid": total_paid,
            "total_pending": total_pending,
            "invoice_count": totals.invoice_count,
            "paid_count": paid_count,
            "overdue_count": overdue_count,
            "vat_breakdown": vat_breakdown,
        }

    @staticmethod
    async def _get_vat_breakdown(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get VAT breakdown for a period (internal helper)."""
        result = await db.execute(
            select(
                InvoiceItem.vat_type_id,
                InvoiceItem.vat_rate,
                func.coalesce(
                    func.sum(InvoiceItem.line_subtotal - InvoiceItem.line_discount),
                    Decimal("0"),
                ).label("base_amount"),
                func.coalesce(func.sum(InvoiceItem.line_tax), Decimal("0")).label("tax_amount"),
            )
            .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
            .where(
                Invoice.clinic_id == clinic_id,
                Invoice.status.notin_(["draft", "voided"]),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
            .group_by(InvoiceItem.vat_type_id, InvoiceItem.vat_rate)
        )
        vat_rows = result.all()

        # Get VAT type names
        vat_type_ids = [r.vat_type_id for r in vat_rows if r.vat_type_id]
        vat_names: dict[UUID, str] = {}
        if vat_type_ids:
            result = await db.execute(select(VatType).where(VatType.id.in_(vat_type_ids)))
            for vt in result.scalars():
                vat_names[vt.id] = vt.names.get("es", f"IVA {vt.rate}%")

        return [
            {
                "vat_type_id": row.vat_type_id,
                "vat_rate": row.vat_rate,
                "vat_name": vat_names.get(row.vat_type_id, f"IVA {row.vat_rate}%"),
                "base_amount": row.base_amount,
                "tax_amount": row.tax_amount,
                "total_amount": row.base_amount + row.tax_amount,
            }
            for row in vat_rows
        ]

    @staticmethod
    async def get_overdue_invoices(
        db: AsyncSession,
        clinic_id: UUID,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Get list of overdue invoices, oldest due-date first.

        ``limit`` caps the result so a clinic with years of unpaid
        balances does not blow up the response. Default is enough to
        cover the action board; ``get_overdue_totals`` gives the uncapped
        count and balance.
        """
        from app.modules.billing.service import overdue_invoice_conditions

        today = await clinic_today_for(db, clinic_id)

        result = await db.execute(
            select(Invoice)
            .where(
                Invoice.clinic_id == clinic_id,
                *overdue_invoice_conditions(today),
                Invoice.deleted_at.is_(None),
            )
            .options(joinedload(Invoice.patient))
            .order_by(Invoice.due_date)
            .limit(limit)
        )

        invoices = result.scalars().all()

        # Refund-aware, like the invoice page: a raw Σ ``InvoicePayment.amount``
        # left a refunded invoice sitting in the overdue list with
        # ``balance_due`` 0, i.e. reading as nothing to chase (#690).
        from app.modules.billing.service import compute_paid_summaries_for_invoices

        paid_by_inv = await compute_paid_summaries_for_invoices(
            db, clinic_id, [i.id for i in invoices]
        )

        return [
            {
                "id": inv.id,
                "invoice_number": inv.invoice_number,
                "patient_name": (
                    f"{inv.patient.last_name}, {inv.patient.first_name}" if inv.patient else "-"
                ),
                "issue_date": inv.issue_date,
                "due_date": inv.due_date,
                "days_overdue": (today - inv.due_date).days,
                "balance_due": paid_by_inv.get(inv.id, (Decimal("0"), inv.total))[1],
            }
            for inv in invoices
        ]

    @staticmethod
    async def get_overdue_totals(db: AsyncSession, clinic_id: UUID) -> dict[str, Any]:
        """Count and balance due of every overdue invoice, uncapped (#1501).

        Same rows and refund-aware ``balance_due`` as
        ``get_overdue_invoices``, without its ``limit``: the home tile and
        the report badge showed the length and sum of the capped list.
        """
        from app.modules.billing.service import (
            compute_paid_summaries_for_invoices,
            overdue_invoice_conditions,
        )

        today = await clinic_today_for(db, clinic_id)
        result = await db.execute(
            select(Invoice.id, Invoice.total).where(
                Invoice.clinic_id == clinic_id,
                *overdue_invoice_conditions(today),
                Invoice.deleted_at.is_(None),
            )
        )
        totals = dict(result.all())
        paid_by_inv = await compute_paid_summaries_for_invoices(db, clinic_id, list(totals))
        balance_due = sum(
            (
                paid_by_inv.get(invoice_id, (Decimal("0"), total))[1]
                for invoice_id, total in totals.items()
            ),
            Decimal("0"),
        )
        return {"count": len(totals), "balance_due": balance_due}

    @staticmethod
    async def get_by_payment_method(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get payments breakdown by payment method (invoice-imputed only).

        Reads ``InvoicePayment`` joined with the payments module's
        ``Payment.method``. Patient-level "all collected" is in the
        payments module's own reports.
        """
        by_method: dict[str, tuple[Decimal, int]] = {}
        for method, amount in await _imputed_links_in_period(db, clinic_id, date_from, date_to):
            total, count = by_method.get(method, (Decimal("0"), 0))
            by_method[method] = (total + amount, count + 1)
        return [
            {"payment_method": method, "total_amount": total, "payment_count": count}
            for method, (total, count) in sorted(by_method.items(), key=lambda kv: -kv[1][0])
        ]

    @staticmethod
    async def get_by_professional(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get billing breakdown by professional (creator)."""
        result = await db.execute(
            select(
                Invoice.created_by,
                func.count(Invoice.id).label("invoice_count"),
                func.coalesce(func.sum(Invoice.total), Decimal("0")).label("total_invoiced"),
            )
            .where(
                Invoice.clinic_id == clinic_id,
                Invoice.status.notin_(["draft", "voided"]),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
            .group_by(Invoice.created_by)
        )
        rows = result.all()

        # Get user names
        user_ids = [r.created_by for r in rows]
        user_names: dict[UUID, str] = {}
        if user_ids:
            result = await db.execute(select(User).where(User.id.in_(user_ids)))
            for user in result.scalars():
                user_names[user.id] = f"{user.first_name} {user.last_name}"

        return [
            {
                "professional_id": row.created_by,
                "professional_name": user_names.get(row.created_by, "-"),
                "total_invoiced": row.total_invoiced,
                "invoice_count": row.invoice_count,
            }
            for row in rows
        ]

    @staticmethod
    async def get_vat_summary(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get VAT summary for accounting."""
        result = await db.execute(
            select(
                InvoiceItem.vat_type_id,
                InvoiceItem.vat_rate,
                func.coalesce(
                    func.sum(InvoiceItem.line_subtotal - InvoiceItem.line_discount),
                    Decimal("0"),
                ).label("base_amount"),
                func.coalesce(func.sum(InvoiceItem.line_tax), Decimal("0")).label("tax_amount"),
            )
            .join(Invoice, InvoiceItem.invoice_id == Invoice.id)
            .where(
                Invoice.clinic_id == clinic_id,
                Invoice.status.notin_(["draft", "voided"]),
                Invoice.issue_date >= date_from,
                Invoice.issue_date <= date_to,
                Invoice.deleted_at.is_(None),
            )
            .group_by(InvoiceItem.vat_type_id, InvoiceItem.vat_rate)
            .order_by(InvoiceItem.vat_rate)
        )
        rows = result.all()

        # Get VAT type names
        vat_type_ids = [r.vat_type_id for r in rows if r.vat_type_id]
        vat_names: dict[UUID, str] = {}
        if vat_type_ids:
            result = await db.execute(select(VatType).where(VatType.id.in_(vat_type_ids)))
            for vt in result.scalars():
                vat_names[vt.id] = vt.names.get("es", f"IVA {vt.rate}%")

        return [
            {
                "vat_type_id": row.vat_type_id,
                "vat_rate": row.vat_rate,
                "vat_name": vat_names.get(row.vat_type_id, f"IVA {row.vat_rate}%"),
                "base_amount": row.base_amount,
                "tax_amount": row.tax_amount,
                "total_amount": row.base_amount + row.tax_amount,
            }
            for row in rows
        ]

    @staticmethod
    async def get_numbering_gaps(
        db: AsyncSession,
        clinic_id: UUID,
    ) -> list[dict[str, Any]]:
        """Find gaps in invoice numbering.

        Returns list of gaps by series and year.
        """
        # Get all series for the clinic
        result = await db.execute(
            select(InvoiceSeries).where(
                InvoiceSeries.clinic_id == clinic_id,
                InvoiceSeries.is_active.is_(True),
            )
        )
        series_list = result.scalars().all()

        gaps = []

        for series in series_list:
            # Get all sequential numbers for this series, grouped by the
            # fiscal year they were drawn in (the counter restarts there on a
            # reset_yearly series), not the year the draft was created.
            # Only include issued invoices (those with sequential_number assigned)
            result = await db.execute(
                select(
                    func.coalesce(
                        Invoice.fiscal_year, func.extract("year", Invoice.issue_date)
                    ).label("year"),
                    Invoice.sequential_number,
                )
                .where(
                    Invoice.clinic_id == clinic_id,
                    Invoice.series_id == series.id,
                    Invoice.sequential_number.isnot(None),  # Only issued invoices
                    Invoice.deleted_at.is_(None),
                )
                .order_by("year", Invoice.sequential_number)
            )
            rows = result.all()

            # Group by year
            by_year: dict[int, list[int]] = {}
            for row in rows:
                year = int(row.year)
                if year not in by_year:
                    by_year[year] = []
                by_year[year].append(row.sequential_number)

            # Find gaps in each year
            for year, numbers in by_year.items():
                if not numbers:
                    continue

                numbers = sorted(set(numbers))
                expected = set(range(1, max(numbers) + 1))
                found = set(numbers)
                missing = sorted(expected - found)

                if missing:
                    gaps.append(
                        {
                            "series_prefix": series.prefix,
                            "year": year,
                            "missing_numbers": missing,
                        }
                    )

        return gaps
