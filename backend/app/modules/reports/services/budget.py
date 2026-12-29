"""Budget report service."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.models import User
from app.core.utils.dates import clinic_day_range, clinic_zone_for
from app.modules.budget.models import Budget, BudgetItem
from app.modules.budget.pricing import allocate_global_discount, net_line_total
from app.modules.catalog.models import TreatmentCatalogItem


async def _clinic_days(
    db: AsyncSession, clinic_id: UUID, date_from: date, date_to: date
) -> tuple[datetime, datetime]:
    """``[start, end)`` of the report period on the clinic's clock.

    ``created_at`` is an instant; a bare ``date`` compared with it is read as
    UTC midnight, so the period was cut on UTC days.
    """
    return clinic_day_range(await clinic_zone_for(db, clinic_id), date_from, date_to)


def _acceptance_rate(accepted: int, rejected: int) -> float:
    """Accepted / (accepted + rejected) as a 0-100 percentage, 0.0 if none decided.

    One formula for the clinic card and the per-professional rows (#1314):
    drafts, completed, expired and cancelled quotes are not counted.
    """
    decided = accepted + rejected
    return round(accepted / decided * 100, 1) if decided > 0 else 0.0


class BudgetReportService:
    """Service for budget reports."""

    @staticmethod
    async def get_summary(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> dict[str, Any]:
        """Get budget summary for a period.

        Returns:
            - total_created: Number of budgets created
            - total_amount: Sum of all budget totals
            - accepted_count: Number of accepted budgets
            - accepted_amount: Sum of accepted budget totals
            - rejected_count: Number of rejected budgets
            - pending_count: Number of pending budgets (draft)
            - acceptance_rate: Percentage of accepted vs (accepted + rejected)
            - average_value: Average budget total
        """
        day_start, day_end = await _clinic_days(db, clinic_id, date_from, date_to)
        # Get counts and totals by status
        result = await db.execute(
            select(
                func.count(Budget.id).label("total_created"),
                func.coalesce(func.sum(Budget.total), Decimal("0")).label("total_amount"),
                func.coalesce(func.sum(case((Budget.status == "accepted", 1), else_=0)), 0).label(
                    "accepted_count"
                ),
                func.coalesce(
                    func.sum(case((Budget.status == "accepted", Budget.total), else_=0)),
                    Decimal("0"),
                ).label("accepted_amount"),
                func.coalesce(func.sum(case((Budget.status == "rejected", 1), else_=0)), 0).label(
                    "rejected_count"
                ),
                func.coalesce(func.sum(case((Budget.status == "draft", 1), else_=0)), 0).label(
                    "pending_count"
                ),
                func.coalesce(func.sum(case((Budget.status == "completed", 1), else_=0)), 0).label(
                    "completed_count"
                ),
                func.coalesce(
                    func.sum(case((Budget.status == "completed", Budget.total), else_=0)),
                    Decimal("0"),
                ).label("completed_amount"),
            ).where(
                Budget.clinic_id == clinic_id,
                Budget.created_at >= day_start,
                Budget.created_at < day_end,
                Budget.deleted_at.is_(None),
            )
        )
        totals = result.one()

        # Calculate average value
        average_value = (
            totals.total_amount / totals.total_created if totals.total_created > 0 else Decimal("0")
        )

        return {
            "period_start": date_from,
            "period_end": date_to,
            "total_created": totals.total_created,
            "total_amount": totals.total_amount,
            "accepted_count": totals.accepted_count,
            "accepted_amount": totals.accepted_amount,
            "rejected_count": totals.rejected_count,
            "pending_count": totals.pending_count,
            "completed_count": totals.completed_count,
            "completed_amount": totals.completed_amount,
            "acceptance_rate": _acceptance_rate(totals.accepted_count, totals.rejected_count),
            "average_value": average_value,
        }

    @staticmethod
    async def get_by_professional(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get budget breakdown by the quote's assigned professional.

        Groups on ``Budget.assigned_professional_id``, the field the budget
        list's professional filter uses, not on who typed the quote up.
        Quotes with no assigned professional form one row with
        ``professional_id`` and ``professional_name`` set to ``None``
        (the page labels it "Unassigned").
        ``acceptance_rate`` uses the same formula as ``get_summary``.
        """
        day_start, day_end = await _clinic_days(db, clinic_id, date_from, date_to)
        result = await db.execute(
            select(
                Budget.assigned_professional_id,
                func.count(Budget.id).label("budget_count"),
                func.coalesce(func.sum(Budget.total), Decimal("0")).label("total_amount"),
                func.coalesce(func.sum(case((Budget.status == "accepted", 1), else_=0)), 0).label(
                    "accepted_count"
                ),
                func.coalesce(func.sum(case((Budget.status == "rejected", 1), else_=0)), 0).label(
                    "rejected_count"
                ),
            )
            .where(
                Budget.clinic_id == clinic_id,
                Budget.created_at >= day_start,
                Budget.created_at < day_end,
                Budget.deleted_at.is_(None),
            )
            .group_by(Budget.assigned_professional_id)
        )
        rows = result.all()

        user_ids = [r.assigned_professional_id for r in rows if r.assigned_professional_id]
        user_names: dict[UUID, str] = {}
        if user_ids:
            result = await db.execute(select(User).where(User.id.in_(user_ids)))
            for user in result.scalars():
                user_names[user.id] = f"{user.first_name} {user.last_name}"

        return [
            {
                "professional_id": row.assigned_professional_id,
                "professional_name": (
                    user_names.get(row.assigned_professional_id, "-")
                    if row.assigned_professional_id
                    else None
                ),
                "budget_count": row.budget_count,
                "total_amount": row.total_amount,
                "accepted_count": row.accepted_count,
                "acceptance_rate": _acceptance_rate(row.accepted_count, row.rejected_count),
            }
            for row in rows
        ]

    @staticmethod
    async def get_by_treatment(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Get most common treatments in budgets.

        ``total_amount`` sums each line after its own and its share of the
        quote's global discount (``budget.pricing.net_line_total``), the
        figure the quote charges, so it adds up to ``Budget.total`` (#1638).
        """
        day_start, day_end = await _clinic_days(db, clinic_id, date_from, date_to)
        result = await db.execute(
            select(
                BudgetItem.catalog_item_id,
                func.count(BudgetItem.id).label("occurrence_count"),
                func.coalesce(func.sum(BudgetItem.quantity), 0).label("total_quantity"),
            )
            .join(Budget, BudgetItem.budget_id == Budget.id)
            .where(
                Budget.clinic_id == clinic_id,
                Budget.created_at >= day_start,
                Budget.created_at < day_end,
                Budget.deleted_at.is_(None),
                BudgetItem.catalog_item_id.isnot(None),
            )
            .group_by(BudgetItem.catalog_item_id)
            .order_by(func.count(BudgetItem.id).desc())
            .limit(limit)
        )
        rows = result.all()

        # Get treatment names
        catalog_ids = [r.catalog_item_id for r in rows if r.catalog_item_id]
        treatment_names: dict[UUID, str] = {}
        amounts: dict[UUID, Decimal] = dict.fromkeys(catalog_ids, Decimal("0.00"))
        if catalog_ids:
            # The global share of a line depends on every line of its quote,
            # so load whole quotes and prorate with the budget helper.
            budgets = await db.execute(
                select(Budget)
                .where(
                    Budget.clinic_id == clinic_id,
                    Budget.created_at >= day_start,
                    Budget.created_at < day_end,
                    Budget.deleted_at.is_(None),
                    Budget.id.in_(
                        select(BudgetItem.budget_id).where(
                            BudgetItem.catalog_item_id.in_(catalog_ids)
                        )
                    ),
                )
                .options(selectinload(Budget.items))
            )
            for budget in budgets.scalars():
                shares = allocate_global_discount(
                    budget.global_discount_type, budget.global_discount_value, budget.items
                )
                for item, share in zip(budget.items, shares, strict=True):
                    if item.catalog_item_id in amounts:
                        amounts[item.catalog_item_id] += net_line_total(item, share)

            result = await db.execute(
                select(TreatmentCatalogItem).where(TreatmentCatalogItem.id.in_(catalog_ids))
            )
            for item in result.scalars():
                treatment_names[item.id] = item.names.get("es", item.internal_code)

        return [
            {
                "catalog_item_id": row.catalog_item_id,
                "treatment_name": treatment_names.get(row.catalog_item_id, "-"),
                "occurrence_count": row.occurrence_count,
                "total_quantity": row.total_quantity,
                "total_amount": amounts.get(row.catalog_item_id, Decimal("0.00")),
            }
            for row in rows
        ]

    @staticmethod
    async def get_by_status(
        db: AsyncSession,
        clinic_id: UUID,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        """Get budget breakdown by status."""
        day_start, day_end = await _clinic_days(db, clinic_id, date_from, date_to)
        result = await db.execute(
            select(
                Budget.status,
                func.count(Budget.id).label("count"),
                func.coalesce(func.sum(Budget.total), Decimal("0")).label("total_amount"),
            )
            .where(
                Budget.clinic_id == clinic_id,
                Budget.created_at >= day_start,
                Budget.created_at < day_end,
                Budget.deleted_at.is_(None),
            )
            .group_by(Budget.status)
        )

        return [
            {
                "status": row.status,
                "count": row.count,
                "total_amount": row.total_amount,
            }
            for row in result.all()
        ]
