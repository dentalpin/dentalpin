"""Budget module - dental treatment quotes management."""

import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.erasure.types import ErasureContributor
from app.core.events.types import EventType
from app.core.plugins import BaseModule
from app.core.scheduling import ScheduledJob

from .models import Budget, BudgetAccessLog, BudgetHistory, BudgetItem, BudgetSignature
from .public_router import public_router
from .router import router

logger = logging.getLogger(__name__)


class BudgetModule(BaseModule):
    """Budget module providing dental treatment quotes management.

    Features:
    - Budget creation with items from treatment catalog
    - Versioning and duplication
    - Partial acceptance with digital signatures
    - PDF generation
    - Integration with odontogram treatments
    - Synchronization with treatment plans
    """

    manifest = {
        "name": "budget",
        "version": "0.1.0",
        "summary": "Dental treatment quotes, versioning, signatures.",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "official",
        "depends": ["patients", "catalog", "odontogram"],
        "installable": True,
        "auto_install": True,
        "removable": False,
        "role_permissions": {
            "admin": ["*"],
            "dentist": ["*"],
            "hygienist": ["read"],
            "assistant": ["read", "write", "accept_in_clinic"],
            "receptionist": [
                "read",
                "write",
                "renegotiate",
                "accept_in_clinic",
            ],
        },
        "frontend": {
            "layer_path": "frontend",
            "navigation": [
                {
                    "label": "nav.budgets",
                    "section": "financials",
                    "icon": "i-lucide-file-text",
                    "to": "/budgets",
                    "permission": "budget.read",
                    "order": 40,
                },
            ],
        },
    }

    def get_models(self) -> list:
        return [Budget, BudgetItem, BudgetSignature, BudgetHistory, BudgetAccessLog]

    def get_tools(self) -> list:
        from . import tools

        return tools.get_tools()

    def get_search_providers(self) -> list:
        from . import search

        return search.get_search_providers()

    def get_router(self) -> APIRouter:
        # Compose authenticated + public sub-routers under one mount.
        # Public endpoints sit under ``/public/budgets/...`` and are
        # not gated by the clinic context dependency (see ADR 0006).
        combined = APIRouter()
        combined.include_router(router)
        combined.include_router(public_router)
        return combined

    def get_permissions(self) -> list[str]:
        return [
            "read",  # View budgets
            "write",  # Create/update budgets
            "admin",  # Delete budgets, manage settings
            # Workflow extensions split out for fine-grained RBAC.
            "renegotiate",  # Cancel a sent budget to renegotiate
            "accept_in_clinic",  # Capture in-clinic acceptance
        ]

    def get_scheduled_jobs(self) -> list[ScheduledJob]:
        # Plan/budget workflow cron jobs
        # (docs/workflows/plan-budget-flow-tech-plan.md §6).
        from .tasks import expire_budgets, purge_budget_access_logs, send_budget_reminders

        return [
            ScheduledJob(
                id="expire_budgets",
                func=expire_budgets,
                trigger="cron",
                trigger_args={"hour": 2, "minute": 0},
                name="Mark draft/sent budgets past valid_until as expired (daily 02:00)",
            ),
            ScheduledJob(
                id="send_budget_reminders",
                func=send_budget_reminders,
                trigger="cron",
                # Hourly gate: each clinic is processed at 09:00 its own time (#1279).
                trigger_args={"minute": 0},
                name="Email patients about pending budgets at 7d/14d milestones (09:00 clinic time)",
            ),
            ScheduledJob(
                id="purge_budget_access_logs",
                func=purge_budget_access_logs,
                trigger="cron",
                trigger_args={"hour": 4, "minute": 0},
                name="Drop budget_access_logs older than 90 days (daily 04:00)",
            ),
        ]

    def get_event_handlers(self) -> dict[str, Any]:
        return {
            EventType.ODONTOGRAM_TREATMENT_DELETED: self._on_treatment_deleted,
            EventType.TREATMENT_PLAN_TREATMENT_ADDED: self._on_treatment_added_to_plan,
            EventType.TREATMENT_PLAN_TREATMENT_REMOVED: self._on_treatment_removed_from_plan,
            EventType.TREATMENT_PLAN_BUDGET_SYNC_REQUESTED: self._on_sync_requested,
        }

    async def _on_treatment_deleted(self, data: dict[str, Any], *, db: AsyncSession) -> None:
        """Refuse direct deletion of a treatment referenced by a live quote line (#1840).

        Transactional: raising 409 rolls back the odontogram's soft delete.
        """
        if not data.get("check_links", True):
            return
        clinic_id_raw = data.get("clinic_id")
        treatment_id_raw = data.get("treatment_id")
        if not clinic_id_raw or not treatment_id_raw:
            return
        linked = await db.scalar(
            select(BudgetItem.id)
            .join(Budget, Budget.id == BudgetItem.budget_id)
            .where(
                BudgetItem.clinic_id == UUID(clinic_id_raw),
                BudgetItem.treatment_id == UUID(treatment_id_raw),
                Budget.deleted_at.is_(None),
                or_(
                    Budget.status.notin_(("cancelled", "rejected", "expired")),
                    BudgetItem.invoiced_quantity > 0,
                ),
            )
            .limit(1)
        )
        if linked is not None:
            raise HTTPException(status_code=409, detail="Treatment is linked to a budget item")

    async def _on_treatment_added_to_plan(self, data: dict[str, Any], *, db: AsyncSession) -> None:
        """Create BudgetItem when a treatment is added to a plan.

        Snapshot-only: the publisher (treatment_plan) sends a denormalized
        payload with ``budget_id``, ``catalog_item_id``, ``tooth_number``,
        ``surfaces`` and ``unit_price`` so this handler does not import
        models from modules outside ``budget``'s ``manifest.depends``.
        See ADR 0003.

        Transactional (ADR 0019): the quote mirrors the plan line for line.
        Committing separately let the mirror fail on its own and leave the
        budget short of an item nobody noticed (issue #183).
        """
        from .service import BudgetItemService, BudgetService

        plan_id = data.get("plan_id")
        treatment_id_raw = data.get("treatment_id")
        clinic_id = data.get("clinic_id")
        budget_id_raw = data.get("budget_id")
        catalog_item_id_raw = data.get("catalog_item_id")
        tooth_number = data.get("tooth_number")
        surfaces = data.get("surfaces")
        unit_price_raw = data.get("unit_price")

        if not plan_id or not clinic_id or not treatment_id_raw:
            return
        if not budget_id_raw or not catalog_item_id_raw:
            # Plan has no budget yet, or treatment without catalog ref —
            # nothing to mirror.
            return

        budget = await db.get(Budget, UUID(budget_id_raw))
        if not budget or budget.status != "draft":
            return

        await BudgetItemService.create_item(
            db,
            UUID(clinic_id),
            UUID(budget_id_raw),
            {
                "catalog_item_id": UUID(catalog_item_id_raw),
                "quantity": int(data.get("quantity") or 1),
                "treatment_id": UUID(treatment_id_raw),
                "tooth_number": tooth_number,
                "surfaces": surfaces,
                "unit_price": (Decimal(unit_price_raw) if unit_price_raw is not None else None),
            },
        )

        await BudgetService._recalculate_totals(db, budget)
        logger.info("Added budget item for plan %s", plan_id)

    async def _on_treatment_removed_from_plan(
        self, data: dict[str, Any], *, db: AsyncSession
    ) -> None:
        """Remove BudgetItem when a treatment is removed from a plan.

        Snapshot-only: the publisher includes ``budget_id`` so this
        handler does not need to read ``TreatmentPlan`` from another
        module (ADR 0003).

        Transactional (ADR 0019): same reason as the add — the quote and the
        plan move together.
        """
        from .service import BudgetService

        plan_id = data.get("plan_id")
        treatment_id_raw = data.get("treatment_id")
        clinic_id = data.get("clinic_id")
        budget_id_raw = data.get("budget_id")

        if not plan_id or not clinic_id or not treatment_id_raw or not budget_id_raw:
            return

        budget = await db.get(Budget, UUID(budget_id_raw))
        if not budget or budget.status != "draft":
            return

        item_result = await db.execute(
            select(BudgetItem).where(
                BudgetItem.budget_id == UUID(budget_id_raw),
                BudgetItem.treatment_id == UUID(treatment_id_raw),
            )
        )
        item = item_result.scalar_one_or_none()
        if item:
            await db.delete(item)
            await BudgetService._recalculate_totals(db, budget)
            logger.info("Removed budget item for plan %s", plan_id)

    async def _on_sync_requested(self, data: dict[str, Any], *, db: AsyncSession) -> None:
        """Synchronize all plan items with the budget.

        Snapshot-only: the publisher includes ``items`` (a list of
        denormalized item snapshots). This handler reconciles the
        budget without reading treatment_plan / odontogram models
        (ADR 0003).

        Transactional (ADR 0019): a half-applied sync is worse than none.
        """
        from .service import BudgetItemService, BudgetService

        plan_id = data.get("plan_id")
        budget_id_raw = data.get("budget_id")
        clinic_id = data.get("clinic_id")
        items_payload = data.get("items") or []

        if not plan_id or not budget_id_raw or not clinic_id:
            return

        budget = await db.get(Budget, UUID(budget_id_raw))
        if not budget or budget.status != "draft":
            logger.warning("Cannot sync non-draft budget %s", budget_id_raw)
            return

        existing_result = await db.execute(
            select(BudgetItem).where(
                BudgetItem.budget_id == UUID(budget_id_raw),
                BudgetItem.treatment_id.isnot(None),
            )
        )
        existing_by_treatment = {
            item.treatment_id: item for item in existing_result.scalars().all()
        }

        for snap in items_payload:
            treatment_id_raw = snap.get("treatment_id")
            catalog_item_id_raw = snap.get("catalog_item_id")
            if not treatment_id_raw or not catalog_item_id_raw:
                continue
            treatment_uuid = UUID(treatment_id_raw)
            unit_price_raw = snap.get("unit_price")
            quantity = int(snap.get("quantity") or 1)
            existing = existing_by_treatment.get(treatment_uuid)
            if existing is not None:
                if existing.quantity != quantity:
                    update_fields: dict[str, Any] = {"quantity": quantity}
                    if unit_price_raw is not None:
                        update_fields["unit_price"] = Decimal(unit_price_raw)
                    await BudgetItemService.update_item(db, existing, update_fields)
                continue
            await BudgetItemService.create_item(
                db,
                UUID(clinic_id),
                UUID(budget_id_raw),
                {
                    "catalog_item_id": UUID(catalog_item_id_raw),
                    "quantity": quantity,
                    "treatment_id": treatment_uuid,
                    "tooth_number": snap.get("tooth_number"),
                    "surfaces": snap.get("surfaces"),
                    "unit_price": (Decimal(unit_price_raw) if unit_price_raw is not None else None),
                },
            )

        await BudgetService._recalculate_totals(db, budget)
        logger.info("Synced plan %s with budget %s", plan_id, budget_id_raw)

    def get_erasure_contributors(self) -> list[ErasureContributor]:
        from .erasure import BudgetErasureContributor

        return [BudgetErasureContributor()]
