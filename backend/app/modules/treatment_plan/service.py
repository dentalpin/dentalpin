"""Treatment plan module service layer."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth.models import ClinicMembership
from app.core.events import event_bus
from app.core.events.types import EventType
from app.core.i18n_names import catalog_name
from app.core.text_search import fold_contains
from app.core.utils.dates import clinic_today_for
from app.modules.agenda.models import Appointment
from app.modules.billing.earned_entries import (
    invoice_treatment_links,
    session_entries_preview,
)
from app.modules.odontogram.models import Treatment
from app.modules.patients.models import Patient

from .models import (
    AppointmentTreatment,
    PlannedTreatmentItem,
    PlannedTreatmentItemSession,
    TreatmentPlan,
)
from .schemas import PlanDeletionPreview


async def _validate_professional_in_clinic(
    db: AsyncSession, clinic_id: UUID, user_id: UUID
) -> None:
    """Confirm ``user_id`` is a dentist/hygienist member of ``clinic_id``.

    Used when assigning a doctor to a plan item (or the plan itself) to
    avoid leaking users across tenants or assigning a non-clinical role.
    Raises ``ValueError`` so the router maps it to a 400 response, in
    line with the other validation errors in this module.
    """
    result = await db.execute(
        select(ClinicMembership.id)
        .where(
            ClinicMembership.clinic_id == clinic_id,
            ClinicMembership.user_id == user_id,
            ClinicMembership.is_professional.is_(True),
        )
        .limit(1)
    )
    if result.scalar_one_or_none() is None:
        raise ValueError("Invalid professional for this clinic")


logger = logging.getLogger(__name__)


def _treatment_loader() -> selectinload:
    """Eager-load the Treatment (with teeth + catalog_item + its category).

    The ``category`` chain is loaded so consumers of the
    ``treatment_plan.treatment_completed`` event get the
    ``treatment_category_key`` snapshot without a follow-up query
    (issue #62, recalls).
    """
    from app.modules.catalog.models import TreatmentCatalogItem

    return selectinload(PlannedTreatmentItem.treatment).options(
        selectinload(Treatment.teeth),
        selectinload(Treatment.catalog_item).options(
            selectinload(TreatmentCatalogItem.category),
            selectinload(TreatmentCatalogItem.sessions),
        ),
    )


def _item_with_sessions_loader() -> list:
    """Eager-load both treatment chain and sessions for a plan item."""
    return [
        _treatment_loader(),
        selectinload(PlannedTreatmentItem.sessions),
    ]


MIN_ADD_INSTALLMENTS = 2
MAX_INSTALLMENTS = 120


def build_installment_sessions(
    installments: int,
    unit_price: Decimal,
    installment_labels: list[str] | None = None,
) -> list[PlannedTreatmentItemSession]:
    """Build N equal pending instalment sessions for a recurring plan item."""
    if installments < MIN_ADD_INSTALLMENTS or installments > MAX_INSTALLMENTS:
        raise ValueError(
            f"installments must be between {MIN_ADD_INSTALLMENTS} and {MAX_INSTALLMENTS}"
        )
    if installment_labels is not None and len(installment_labels) != installments:
        raise ValueError("installment_labels must hold exactly one label per installment")
    rows: list[PlannedTreatmentItemSession] = []
    for k in range(1, installments + 1):
        label = installment_labels[k - 1] if installment_labels else f"{k}/{installments}"
        rows.append(
            PlannedTreatmentItemSession(
                sequence=k,
                label=label,
                amount=unit_price,
                status="pending",
            )
        )
    return rows


async def _ensure_recurring_catalog_item(db: AsyncSession, catalog_item_id: UUID | None) -> None:
    """Refuse instalments unless the catalog item is flagged ``is_recurring`` (#1698)."""
    from app.modules.catalog.models import TreatmentCatalogItem

    catalog_item = (
        await db.get(TreatmentCatalogItem, catalog_item_id) if catalog_item_id is not None else None
    )
    if catalog_item is None or not catalog_item.is_recurring:
        raise ValueError("installments are only allowed for catalog items that allow instalments")


def _budget_line_pricing(item: PlannedTreatmentItem) -> tuple[int, Decimal | None]:
    """Return ``(quantity, unit_price)`` for a plan item when quoting/syncing.

    Recurring instalment lines (N >= 2 live sessions of equal unit price P on a
    catalog item without a staged session template) emit ``(N, P)`` so quotes
    show ``N × P`` via ``BudgetItem.quantity``. Regular items and staged
    catalog-template items (e.g. a crown split into impressions + placement)
    stay ``(1, treatment.price_snapshot)``.
    """
    treatment = item.treatment
    fallback_price = treatment.price_snapshot if treatment is not None else None
    live_sessions = [s for s in (item.sessions or []) if s.status != "cancelled"]
    if len(live_sessions) < 2 or treatment is None:
        return 1, fallback_price

    amounts = {Decimal(str(s.amount)) for s in live_sessions}
    if len(amounts) != 1:
        return 1, fallback_price

    catalog_item = treatment.catalog_item
    if catalog_item is not None and "sessions" not in sa_inspect(catalog_item).unloaded:
        if catalog_item.sessions:
            return 1, fallback_price

    unit = next(iter(amounts))
    total_count = len(live_sessions)
    pending = [s for s in live_sessions if s.status == "pending"]
    has_installment_labels = bool(pending) and all(
        bool(s.label) and s.label.endswith(f"/{total_count}") for s in pending
    )
    matches_catalog_unit = (
        catalog_item is not None
        and catalog_item.default_price is not None
        and Decimal(str(catalog_item.default_price)) == unit
    )
    is_recurring = bool(getattr(catalog_item, "is_recurring", False))

    if is_recurring or matches_catalog_unit or has_installment_labels:
        return total_count, unit
    return 1, fallback_price


def snapshot_sessions_from_catalog(
    item: PlannedTreatmentItem,
    treatment: Treatment,
) -> list[PlannedTreatmentItemSession]:
    """Build the session rows for a newly added plan item.

    Pulls the template from ``catalog_item.sessions`` when present;
    otherwise emits a single session worth ``treatment.price_snapshot``.
    When ``price_snapshot`` differs from the catalog's ``default_price``
    (e.g. per_tooth strategy multiplying the unit price), session amounts
    are scaled proportionally so the per-session weights survive.
    Returned rows are appended to ``item.sessions`` by the caller.
    """
    catalog_item = getattr(treatment, "catalog_item", None)
    catalog_sessions = getattr(catalog_item, "sessions", None) if catalog_item else None
    treatment_total = (
        Decimal(str(treatment.price_snapshot))
        if treatment.price_snapshot is not None
        else Decimal("0")
    )

    if not catalog_sessions:
        return [
            PlannedTreatmentItemSession(
                sequence=1,
                label=None,
                amount=treatment_total,
                status="pending",
            )
        ]

    catalog_total = sum(
        (Decimal(str(s.default_price)) for s in catalog_sessions),
        Decimal("0"),
    )
    rows: list[PlannedTreatmentItemSession] = []
    if catalog_total > 0 and treatment_total > 0 and catalog_total != treatment_total:
        # Scale per-session amounts to the actual treatment total.
        scale = treatment_total / catalog_total
        scaled = [
            (Decimal(str(s.default_price)) * scale).quantize(Decimal("0.01"))
            for s in catalog_sessions
        ]
        # Adjust last session to absorb rounding drift so Σ matches exactly.
        delta = treatment_total - sum(scaled, Decimal("0"))
        scaled[-1] = scaled[-1] + delta
        amounts = scaled
    else:
        amounts = [Decimal(str(s.default_price)) for s in catalog_sessions]

    for idx, (cs, amount) in enumerate(zip(catalog_sessions, amounts, strict=True), start=1):
        label = None
        if cs.labels:
            label = cs.labels.get("es") or cs.labels.get("en") or next(iter(cs.labels.values()))
        rows.append(
            PlannedTreatmentItemSession(
                sequence=idx,
                label=label,
                amount=amount,
                status="pending",
            )
        )
    return rows


# Allowed status transitions for ``TreatmentPlan``. See ADR 0006 and
# docs/workflows/plan-budget-flow-tech-plan.md §3.1 for the model.
#
#   draft     ──confirm──► pending ──accept──► active ──complete──► completed
#                            │                    │
#                            │ rejected/expired   │ cancelled by clinic
#                            ▼                    ▼
#                                       closed (closure_reason)
#                                          │
#                                          └── reactivate ──► draft
VALID_PLAN_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"pending", "closed"},
    "pending": {"active", "draft", "closed"},
    "active": {"completed", "closed"},
    "completed": {"archived"},
    "closed": {"draft"},
    "archived": set(),
}

# Transitions ``PATCH /status`` leaves to another endpoint or event, which
# also does the follow-up (quote, closure reason, repricing).
DEDICATED_PLAN_TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "pending"): "Use the confirm endpoint to confirm a plan",
    ("pending", "draft"): "Use the reopen endpoint to return a plan to draft",
    ("pending", "active"): "A plan becomes active when the patient accepts its quote",
    ("draft", "closed"): "Use the close endpoint to close a plan",
    ("pending", "closed"): "Use the close endpoint to close a plan",
    ("active", "closed"): "Use the close endpoint to close a plan",
    ("closed", "draft"): "Use the reactivate endpoint to reopen a closed plan",
}

VALID_CLOSURE_REASONS: set[str] = {
    "rejected_by_patient",
    "expired",
    "cancelled_by_clinic",
    "patient_abandoned",
    "other",
}


class PlanLockedError(ValueError):
    """Raised when a mutation is attempted on a plan locked by an active budget."""


class DraftPlanCancellationError(ValueError):
    """Raised when cancelling the last session of an item on a non-active plan."""


class PlanNotDeletableError(ValueError):
    """Raised when a plan cannot be deleted; ``blockers`` names why."""

    def __init__(self, message: str, blockers: list[str] | None = None) -> None:
        super().__init__(message)
        self.blockers = blockers or []


# Statuses a plan can be deleted from. ``completed`` and ``archived`` plans
# are finished clinical history.
DELETABLE_PLAN_STATUSES = frozenset({"draft", "pending", "active", "closed"})


class PlanItemBookedError(ValueError):
    """Raised when removing an item still booked into a non-cancelled appointment."""


class TreatmentAlreadyPlannedError(ValueError):
    """Raised when a Treatment already sits on a plan item (#1073).

    ``uq_planned_item_treatment`` allows one item per Treatment across
    every plan, closed or deleted ones included. ``plan_number`` names
    the plan that holds it so the client can say where it is.
    """

    code = "treatment_already_planned"

    def __init__(self, plan_number: str | None) -> None:
        self.plan_number = plan_number
        super().__init__(f"{self.code}:{plan_number or ''}")


async def _plan_number_holding(db: AsyncSession, clinic_id: UUID, treatment_id: UUID) -> str | None:
    """Plan number of the item already holding ``treatment_id``, if any.

    Ignores ``deleted_at`` on purpose: the unique constraint does too.
    Returns ``""`` when an item exists but its plan has no number.
    """
    result = await db.execute(
        select(TreatmentPlan.plan_number)
        .join(
            PlannedTreatmentItem,
            PlannedTreatmentItem.treatment_plan_id == TreatmentPlan.id,
        )
        .where(
            PlannedTreatmentItem.treatment_id == treatment_id,
            PlannedTreatmentItem.clinic_id == clinic_id,
        )
        .limit(1)
    )
    row = result.first()
    return None if row is None else (row[0] or "")


def _treatment_added_payload(
    plan: TreatmentPlan, item: PlannedTreatmentItem, user_id: UUID | None
) -> dict:
    """Snapshot payload of ``treatment_plan.treatment_added`` — see ADR 0003.

    The budget module subscribes without importing treatment_plan/odontogram
    models. ``item.treatment`` (with teeth) and ``item.sessions`` must be loaded.
    """
    treatment = item.treatment
    primary_tooth = treatment.teeth[0].tooth_number if treatment and treatment.teeth else None
    primary_surfaces = treatment.teeth[0].surfaces if treatment and treatment.teeth else None
    budget_qty, budget_unit_price = _budget_line_pricing(item)
    return {
        "plan_id": str(plan.id),
        "item_id": str(item.id),
        "treatment_id": str(item.treatment_id),
        "clinic_id": str(plan.clinic_id),
        "patient_id": str(plan.patient_id),
        "budget_id": str(plan.budget_id) if plan.budget_id else None,
        "catalog_item_id": (
            str(treatment.catalog_item_id) if treatment and treatment.catalog_item_id else None
        ),
        "tooth_number": primary_tooth,
        "surfaces": primary_surfaces,
        "quantity": budget_qty,
        "unit_price": (str(budget_unit_price) if budget_unit_price is not None else None),
        "assigned_professional_id": (
            str(item.assigned_professional_id) if item.assigned_professional_id else None
        ),
        "user_id": str(user_id) if user_id else None,
    }


TERMINAL_BUDGET_STATUSES = frozenset({"cancelled", "rejected", "expired"})


def _is_plan_locked(plan: TreatmentPlan) -> bool:
    """A plan is locked once its budget has been sent to the patient.

    Rationale: a *sent* (or accepted/…) budget is a contract with the
    patient — any structural change would silently invalidate it, so
    mutations must go through the explicit unlock flow (which cancels
    the budget).

    A ``draft`` budget is NOT a contract: it never left the clinic, and
    the budget module already mirrors plan edits into draft budgets via
    the ``treatment_plan.treatment_added``/``treatment_removed`` events
    (its handlers no-op on any non-draft status). Locking on draft froze
    the plan before the patient had seen anything — users had to accept
    the quote just to keep choosing treatments.

    Terminal budgets (``cancelled``/``rejected``/``expired``) are dead
    paper, not contracts either — a reactivated plan keeps its link to
    the rejected quote for history, and must stay editable (issue #162).
    """
    if not plan.budget_id or plan.budget is None:
        return False
    return plan.budget.status in ("sent", "accepted")


def _completed_sessions(plan: TreatmentPlan) -> list[tuple[UUID, UUID]]:
    return [
        (session.id, item.treatment_id)
        for item in plan.items
        if item.clinic_id == plan.clinic_id
        for session in item.sessions
        if session.status == "completed"
    ]


async def _deletion_blockers(db: AsyncSession, clinic_id: UUID, plan: TreatmentPlan) -> list[str]:
    """Reasons the plan cannot be deleted (empty list: it can).

    ``status``: finished plan. ``budget_accepted``: a signed quote would be
    left for a plan nobody can open. ``booked``: a live appointment is linked
    to an item. Invoices never block: they keep their lines and the entries
    they bill stay protected (see ``session_entries_preview``).
    """
    blockers: list[str] = []
    if plan.status not in DELETABLE_PLAN_STATUSES:
        blockers.append("status")
    if (
        plan.budget_id
        and plan.budget is not None
        and plan.budget.status
        in {
            "accepted",
            "completed",
        }
    ):
        blockers.append("budget_accepted")
    item_ids = [i.id for i in plan.items]
    if item_ids:
        booked = await db.scalar(
            select(func.count(AppointmentTreatment.id))
            .join(Appointment, Appointment.id == AppointmentTreatment.appointment_id)
            .where(
                Appointment.clinic_id == clinic_id,
                Appointment.status != "cancelled",
                AppointmentTreatment.planned_treatment_item_id.in_(item_ids),
            )
        )
        if booked:
            blockers.append("booked")
    return blockers


class TreatmentPlanService:
    """Service for treatment plan operations."""

    # -------------------------------------------------------------------------
    # Plan Number Generation
    # -------------------------------------------------------------------------

    @staticmethod
    async def generate_plan_number(db: AsyncSession, clinic_id: UUID) -> str:
        """Generate a unique plan number for the clinic."""
        year = (await clinic_today_for(db, clinic_id)).year

        # Count existing plans for this year
        result = await db.execute(
            select(func.count(TreatmentPlan.id)).where(
                TreatmentPlan.clinic_id == clinic_id,
                TreatmentPlan.plan_number.like(f"PLAN-{year}-%"),
            )
        )
        count = result.scalar_one()

        return f"PLAN-{year}-{count + 1:04d}"

    # -------------------------------------------------------------------------
    # CRUD Operations
    # -------------------------------------------------------------------------

    @staticmethod
    async def list(
        db: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        patient_id: UUID | None = None,
        status: str | list[str] | None = None,
        search: str | None = None,
    ) -> tuple[list[TreatmentPlan], int]:
        """List treatment plans with pagination and filters."""
        page_size = min(max(page_size, 1), 100)
        page = max(page, 1)
        offset = (page - 1) * page_size

        # Base query - exclude deleted
        base_where = [
            TreatmentPlan.clinic_id == clinic_id,
            TreatmentPlan.deleted_at.is_(None),
        ]

        if patient_id:
            base_where.append(TreatmentPlan.patient_id == patient_id)

        if status:
            statuses = [status] if isinstance(status, str) else list(status)
            if len(statuses) == 1:
                base_where.append(TreatmentPlan.status == statuses[0])
            else:
                base_where.append(TreatmentPlan.status.in_(statuses))

        # Every term must match one field, as in the patient search (#1038).
        for term in (search or "").split():
            base_where.append(
                or_(
                    TreatmentPlan.plan_number.icontains(term, autoescape=True),
                    fold_contains(TreatmentPlan.title, term),
                    TreatmentPlan.patient_id.in_(
                        select(Patient.id).where(
                            Patient.clinic_id == clinic_id,
                            or_(
                                fold_contains(Patient.first_name, term),
                                fold_contains(Patient.last_name, term),
                            ),
                        )
                    ),
                )
            )

        # Count
        count_result = await db.execute(select(func.count(TreatmentPlan.id)).where(*base_where))
        total = count_result.scalar_one()

        # Query with relationships. The inner ``items → treatment``
        # chain was previously declared twice — once with
        # ``Treatment.teeth`` and once with ``Treatment.catalog_item``
        # — making SQLAlchemy issue two extra batch queries per page
        # instead of one. Collapsed into a single chain that loads
        # both grandchildren in the same step.
        query = (
            select(TreatmentPlan)
            .where(*base_where)
            .options(
                selectinload(TreatmentPlan.patient),
                selectinload(TreatmentPlan.budget),
                selectinload(TreatmentPlan.items)
                .selectinload(PlannedTreatmentItem.treatment)
                .options(
                    selectinload(Treatment.teeth),
                    selectinload(Treatment.catalog_item),
                ),
                selectinload(TreatmentPlan.items).selectinload(PlannedTreatmentItem.sessions),
            )
            # ``plan_number`` breaks ties: plans imported in one batch share
            # ``created_at``, and a bare id tiebreak shuffled them.
            .order_by(
                TreatmentPlan.created_at.desc(),
                TreatmentPlan.plan_number.desc(),
                TreatmentPlan.id,
            )
            .offset(offset)
            .limit(page_size)
        )
        result = await db.execute(query)
        items = list(result.scalars().all())

        return items, total

    @staticmethod
    async def get(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
    ) -> TreatmentPlan | None:
        """Get a single treatment plan with all relationships."""
        from app.modules.catalog.models import TreatmentCatalogItem

        result = await db.execute(
            select(TreatmentPlan)
            .where(
                TreatmentPlan.id == plan_id,
                TreatmentPlan.clinic_id == clinic_id,
                TreatmentPlan.deleted_at.is_(None),
            )
            .options(
                selectinload(TreatmentPlan.patient),
                selectinload(TreatmentPlan.budget),
                selectinload(TreatmentPlan.items)
                .selectinload(PlannedTreatmentItem.treatment)
                .options(
                    selectinload(Treatment.teeth),
                    selectinload(Treatment.catalog_item).selectinload(
                        TreatmentCatalogItem.sessions
                    ),
                ),
                selectinload(TreatmentPlan.items).selectinload(PlannedTreatmentItem.sessions),
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create(
        db: AsyncSession,
        clinic_id: UUID,
        user_id: UUID,
        data: dict,
    ) -> TreatmentPlan:
        """Create a new treatment plan."""
        # Validate patient exists in clinic
        patient_id = data.get("patient_id")
        patient = await db.get(Patient, patient_id)
        if not patient or patient.clinic_id != clinic_id:
            raise ValueError("Invalid patient")
        if data.get("assigned_professional_id") is not None:
            # Same rule as update and add_item; without it an unknown id was a
            # 500 and another clinic's user was stored on the plan.
            await _validate_professional_in_clinic(db, clinic_id, data["assigned_professional_id"])

        plan_number = await TreatmentPlanService.generate_plan_number(db, clinic_id)

        plan = TreatmentPlan(
            clinic_id=clinic_id,
            patient_id=patient_id,
            plan_number=plan_number,
            title=data.get("title"),
            assigned_professional_id=data.get("assigned_professional_id"),
            diagnosis_notes=data.get("diagnosis_notes"),
            internal_notes=data.get("internal_notes"),
            created_by=user_id,
        )
        db.add(plan)
        await db.flush()

        # Load patient relationship for response serialization
        await db.refresh(plan, ["patient"])

        # Publish event
        await event_bus.publish(
            EventType.TREATMENT_PLAN_CREATED,
            {
                "plan_id": str(plan.id),
                "patient_id": str(plan.patient_id),
                "clinic_id": str(clinic_id),
                "created_by": str(user_id),
                "plan_number": plan.plan_number,
                "plan_name": plan.title,
            },
        )

        return plan

    @staticmethod
    async def update(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        data: dict,
    ) -> TreatmentPlan | None:
        """Update a treatment plan."""
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None

        # Pull the cascade flag out before generic setattr — it is a
        # write-only directive, not a column on TreatmentPlan.
        reassign_pending = bool(data.pop("reassign_pending_items", False))
        old_professional_id = plan.assigned_professional_id
        new_professional_id = data.get("assigned_professional_id", old_professional_id)

        if new_professional_id is not None and new_professional_id != old_professional_id:
            await _validate_professional_in_clinic(db, clinic_id, new_professional_id)

        for key, value in data.items():
            if value is not None and hasattr(plan, key):
                setattr(plan, key, value)

        # Cascade is opt-in. Only pending items still pointing at the previous
        # plan-doctor are reassigned; explicit overrides (other doctor) and
        # completed items are intentionally left alone.
        if (
            reassign_pending
            and old_professional_id is not None
            and new_professional_id is not None
            and old_professional_id != new_professional_id
        ):
            await db.execute(
                update(PlannedTreatmentItem)
                .where(
                    PlannedTreatmentItem.treatment_plan_id == plan_id,
                    PlannedTreatmentItem.clinic_id == clinic_id,
                    PlannedTreatmentItem.status == "pending",
                    PlannedTreatmentItem.assigned_professional_id == old_professional_id,
                )
                .values(assigned_professional_id=new_professional_id)
            )

        return plan

    @staticmethod
    async def _get_locked(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
    ) -> TreatmentPlan | None:
        """Get a plan for a status transition, with its row locked and status re-read.

        ``get`` reads without a lock, so two transitions at once (a double
        click, two staff members) both passed the status check and both
        wrote (#774). The linked budget's row is locked first: a budget
        transition locks the budget and its handlers then write the plan,
        so taking budget → plan here too keeps the two paths from
        deadlocking.
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if plan is None:
            return None
        if plan.budget_id is not None:
            from app.modules.budget.models import Budget

            await db.execute(
                select(Budget.id)
                .where(Budget.id == plan.budget_id, Budget.clinic_id == clinic_id)
                .with_for_update()
            )
        await db.refresh(plan, attribute_names=["status", "deleted_at"], with_for_update=True)
        return plan

    @staticmethod
    async def update_status(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        new_status: str,
        user_id: UUID,
    ) -> TreatmentPlan | None:
        """Complete a plan with nothing left to do, or archive a completed one.

        Every other transition raises ``ValueError``: it belongs to the
        workflow endpoint (or the quote acceptance) that does its
        follow-up, see ``DEDICATED_PLAN_TRANSITIONS``.
        """
        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan:
            return None

        old_status = plan.status
        if old_status == new_status:
            return plan

        if new_status not in VALID_PLAN_TRANSITIONS.get(old_status, set()):
            raise ValueError(f"Invalid status transition from {old_status} to {new_status}")
        dedicated = DEDICATED_PLAN_TRANSITIONS.get((old_status, new_status))
        if dedicated:
            raise ValueError(dedicated)
        if new_status == "completed" and any(
            item.status not in ("completed", "cancelled") for item in plan.items
        ):
            raise ValueError("Cannot complete a plan with pending treatments")

        plan.status = new_status

        # Archiving drops the plan's hold on its planned Treatments — clean
        # up any that become orphaned so the odontogram reflects reality.
        if new_status == "archived":
            await TreatmentPlanService._cleanup_orphan_planned_treatments(
                db, clinic_id, plan, user_id
            )

        # Publish event
        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": old_status,
                "new_status": new_status,
                "clinic_id": str(clinic_id),
            },
        )

        return plan

    @staticmethod
    async def deletion_preview(
        db: AsyncSession, clinic_id: UUID, plan_id: UUID
    ) -> PlanDeletionPreview | None:
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if plan is None:
            return None
        entries = await session_entries_preview(
            db, clinic_id, plan.patient_id, _completed_sessions(plan)
        )
        return PlanDeletionPreview(
            **entries.model_dump(), blockers=await _deletion_blockers(db, clinic_id, plan)
        )

    @staticmethod
    async def delete(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID,
        *,
        remove_earned_entries: bool = False,
    ) -> bool:
        """Soft delete a draft, pending, active or closed treatment plan.

        ``_deletion_blockers`` refuses a finished plan, an accepted quote, a
        live invoice or a live booking (``PlanNotDeletableError``): those
        are closed, not deleted. A quote still open (draft/sent)
        is withdrawn first, as ``close()`` does (#1333), so the patient
        cannot sign it for a plan that is gone (#1565).

        Also runs orphan cleanup: planned Treatments that only lived inside this
        plan are soft-deleted so they disappear from the odontogram. `performed`
        Treatments are always preserved as clinical history.
        """
        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan or plan.deleted_at is not None:
            return False
        blockers = await _deletion_blockers(db, clinic_id, plan)
        if blockers:
            raise PlanNotDeletableError(
                f"Cannot delete this plan ({', '.join(blockers)}); close the plan instead",
                blockers,
            )

        if plan.budget_id and plan.budget is not None and plan.budget.status in {"draft", "sent"}:
            from app.modules.budget.workflow import BudgetWorkflowService

            await BudgetWorkflowService.cancel_budget(
                db,
                plan.budget,
                user_id,
                reason="Plan deleted",
                publish_event=False,
            )

        await TreatmentPlanService._cleanup_orphan_planned_treatments(db, clinic_id, plan, user_id)
        plan.deleted_at = datetime.now(UTC)
        sessions = _completed_sessions(plan)
        if remove_earned_entries and sessions:
            # Recheck in this transaction. The client never supplies the eligible IDs.
            links = await invoice_treatment_links(db, clinic_id, plan.patient_id)
            sessions = [(sid, tid) for sid, tid in sessions if tid not in links]
        await event_bus.publish(
            EventType.TREATMENT_PLAN_PLAN_DELETED,
            {
                "clinic_id": str(clinic_id),
                "patient_id": str(plan.patient_id),
                "plan_id": str(plan_id),
                "remove_earned_entries": remove_earned_entries,
                "sessions": [
                    {"session_id": str(sid), "treatment_id": str(tid)} for sid, tid in sessions
                ]
                if remove_earned_entries
                else [],
            },
            db=db,
        )
        return True

    @staticmethod
    async def _cleanup_orphan_planned_treatments(
        db: AsyncSession,
        clinic_id: UUID,
        plan: TreatmentPlan,
        user_id: UUID,
        item: PlannedTreatmentItem | None = None,
    ) -> None:
        """Soft-delete Treatments orphaned when `plan` goes terminal, or `item` is cancelled.

        For every Treatment referenced by this plan's items (or only by
        `item`), check whether any *other* non-terminal plan still references
        it. If not, and the Treatment is still `planned` (never performed),
        soft-delete it so the odontogram stops showing it. Performed
        Treatments are left alone (clinical history).
        """
        from app.modules.odontogram.service import TreatmentService

        items = [item] if item is not None else plan.items
        treatment_ids = {i.treatment_id for i in items if i.treatment_id}

        for treatment_id in treatment_ids:
            if item is not None:
                same_plan_result = await db.execute(
                    select(func.count(PlannedTreatmentItem.id)).where(
                        PlannedTreatmentItem.treatment_plan_id == plan.id,
                        PlannedTreatmentItem.clinic_id == clinic_id,
                        PlannedTreatmentItem.id != item.id,
                        PlannedTreatmentItem.treatment_id == treatment_id,
                        PlannedTreatmentItem.status != "cancelled",
                    )
                )
                if (same_plan_result.scalar_one() or 0) > 0:
                    continue

            # Count references from OTHER plans that are still "live" (non-terminal,
            # non-deleted). We exclude this plan explicitly — its items stay in DB
            # as history but no longer count as a live reference.
            result = await db.execute(
                select(func.count(PlannedTreatmentItem.id))
                .join(
                    TreatmentPlan,
                    TreatmentPlan.id == PlannedTreatmentItem.treatment_plan_id,
                )
                .where(
                    PlannedTreatmentItem.treatment_id == treatment_id,
                    PlannedTreatmentItem.clinic_id == clinic_id,
                    PlannedTreatmentItem.treatment_plan_id != plan.id,
                    TreatmentPlan.deleted_at.is_(None),
                    TreatmentPlan.status.notin_(("archived", "cancelled")),
                )
            )
            if (result.scalar_one() or 0) > 0:
                continue

            treatment = await db.get(Treatment, treatment_id)
            if treatment and treatment.deleted_at is None and treatment.status == "planned":
                await TreatmentService.delete(
                    db, clinic_id, treatment_id, user_id, check_links=False
                )
                if plan.status == "closed" and plan.closed_at:
                    treatment.deleted_at = plan.closed_at  # marks it as closing's (#1034)

    @staticmethod
    async def _restore_removed_by_closing(
        db: AsyncSession, clinic_id: UUID, plan: TreatmentPlan
    ) -> None:
        """Bring back the treatments closing took off the chart (#1034).

        Closing stamps them with the plan's ``closed_at``. Plans closed before
        that stamp existed had them deleted moments after it, in the same
        transaction, hence the minute. A rejected quote closes without
        removing anything, so for that reason only the exact stamp counts:
        anything else is a deletion by hand.
        """
        from app.modules.odontogram.service import TreatmentService

        treatment_ids = {item.treatment_id for item in plan.items if item.treatment_id}
        if plan.closed_at is None or not treatment_ids:
            return
        until = plan.closed_at
        if plan.closure_reason != "rejected_by_patient":
            until += timedelta(minutes=1)
        await TreatmentService.restore_planned(db, clinic_id, treatment_ids, plan.closed_at, until)

    # -------------------------------------------------------------------------
    # Item Operations
    # -------------------------------------------------------------------------

    @staticmethod
    async def list_unplanned_treatments(
        db: AsyncSession, clinic_id: UUID, patient_id: UUID
    ) -> list[Treatment]:
        # Match the unique constraint even for items on closed or deleted plans.
        linked = select(PlannedTreatmentItem.id).where(
            PlannedTreatmentItem.clinic_id == clinic_id,
            PlannedTreatmentItem.treatment_id == Treatment.id,
        )
        result = await db.scalars(
            select(Treatment)
            .where(
                Treatment.clinic_id == clinic_id,
                Treatment.patient_id == patient_id,
                Treatment.status == "planned",
                Treatment.deleted_at.is_(None),
                ~linked.exists(),
            )
            .options(selectinload(Treatment.teeth), selectinload(Treatment.catalog_item))
            .order_by(Treatment.recorded_at, Treatment.id)
        )
        return list(result)

    @staticmethod
    async def add_items(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        treatment_ids: list[UUID],
        user_id: UUID | None = None,
    ) -> list[PlannedTreatmentItem]:
        """Keep the whole selection, sessions and draft quote lines atomic."""
        async with db.begin_nested():
            # Lock in stable order so a concurrent perform cannot change status
            # between this check and linking. add_item owns all other checks.
            planned = await db.scalars(
                select(Treatment.id)
                .where(
                    Treatment.clinic_id == clinic_id,
                    Treatment.id.in_(treatment_ids),
                    Treatment.status == "planned",
                )
                .order_by(Treatment.id)
                .with_for_update()
            )
            if set(planned) != set(treatment_ids):
                raise ValueError("Invalid treatment for this plan")

            return [
                await TreatmentPlanService.add_item(
                    db, clinic_id, plan_id, {"treatment_id": treatment_id}, user_id=user_id
                )
                for treatment_id in treatment_ids
            ]

    @staticmethod
    async def add_item(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        data: dict,
        user_id: UUID | None = None,
    ) -> PlannedTreatmentItem:
        """Add a Treatment to the plan as a new item."""
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            raise ValueError("Treatment plan not found")

        # Terminal states only — whether the plan is contractually frozen
        # is the lock's job below, not the status's. `pending` with a
        # draft budget stays editable and syncs into that budget.
        if plan.status not in ("draft", "pending", "active"):
            raise ValueError("Cannot add items to a completed/closed plan")

        if _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")

        treatment_id = data.get("treatment_id")
        if treatment_id is None:
            raise ValueError("treatment_id is required")

        # Validate the Treatment exists for this clinic/patient.
        treatment = await db.get(Treatment, treatment_id)
        if (
            not treatment
            or treatment.clinic_id != clinic_id
            or treatment.patient_id != plan.patient_id
            or treatment.deleted_at is not None
        ):
            raise ValueError("Invalid treatment for this plan")

        # One plan item per Treatment (``uq_planned_item_treatment``).
        # Answer the clash as a domain error instead of an IntegrityError
        # 500 (#1073); the savepoint below backstops the race.
        holder = await _plan_number_holding(db, clinic_id, treatment_id)
        if holder is not None:
            raise TreatmentAlreadyPlannedError(holder)

        sequence_order = data.get("sequence_order")
        if sequence_order is None:
            result = await db.execute(
                select(func.max(PlannedTreatmentItem.sequence_order)).where(
                    PlannedTreatmentItem.treatment_plan_id == plan_id
                )
            )
            max_order = result.scalar_one() or 0
            sequence_order = max_order + 1

        # Inherit the plan's doctor unless the caller passes an explicit value.
        # Snapshot semantics: once stored on the item it stays put even if the
        # plan's doctor changes later (cascade is opt-in on plan update).
        assigned_professional_id = data.get("assigned_professional_id")
        if assigned_professional_id is None:
            assigned_professional_id = plan.assigned_professional_id
        if assigned_professional_id is not None:
            await _validate_professional_in_clinic(db, clinic_id, assigned_professional_id)

        installments = data.get("installments")
        installment_labels = data.get("installment_labels")
        if installments is not None:
            if not isinstance(installments, int) or isinstance(installments, bool):
                raise ValueError("installments must be an integer")
            if installments < MIN_ADD_INSTALLMENTS or installments > MAX_INSTALLMENTS:
                raise ValueError(
                    f"installments must be between {MIN_ADD_INSTALLMENTS} and {MAX_INSTALLMENTS}"
                )
            if installment_labels is not None and len(installment_labels) != installments:
                raise ValueError("installment_labels must hold exactly one label per installment")
        elif installment_labels is not None:
            raise ValueError("installment_labels requires installments")
        unit_price_override = data.get("installment_unit_price")
        if unit_price_override is not None:
            if installments is None:
                raise ValueError("installment_unit_price requires installments")
            unit_price_override = Decimal(str(unit_price_override))
            if unit_price_override <= 0:
                raise ValueError("installment_unit_price must be greater than zero")
        if installments is not None:
            await _ensure_recurring_catalog_item(db, treatment.catalog_item_id)

        item = PlannedTreatmentItem(
            clinic_id=clinic_id,
            treatment_plan_id=plan_id,
            treatment_id=treatment_id,
            sequence_order=sequence_order,
            notes=data.get("notes"),
            assigned_professional_id=assigned_professional_id,
        )
        try:
            async with db.begin_nested():
                db.add(item)
                await db.flush()
        except IntegrityError as exc:
            # A concurrent add won between the check above and this flush.
            # The savepoint rollback keeps the session usable.
            holder = await _plan_number_holding(db, clinic_id, treatment_id)
            if holder is None:
                raise
            raise TreatmentAlreadyPlannedError(holder) from exc

        # Pre-load the catalog template before snapshotting sessions.
        from app.modules.catalog.models import TreatmentCatalogItem

        treatment_full = await db.execute(
            select(Treatment)
            .options(
                selectinload(Treatment.teeth),
                selectinload(Treatment.catalog_item).selectinload(TreatmentCatalogItem.sessions),
            )
            .where(Treatment.id == treatment_id)
        )
        treatment_loaded = treatment_full.scalar_one()
        if installments is not None:
            if unit_price_override is not None:
                unit_price = unit_price_override.quantize(Decimal("0.01"))
            elif treatment_loaded.price_snapshot is not None:
                unit_price = Decimal(str(treatment_loaded.price_snapshot))
            else:
                unit_price = Decimal("0.00")
            treatment_loaded.price_snapshot = (unit_price * installments).quantize(Decimal("0.01"))
            session_rows = build_installment_sessions(
                installments, unit_price, installment_labels=installment_labels
            )
        else:
            session_rows = snapshot_sessions_from_catalog(item, treatment_loaded)

        for session_row in session_rows:
            session_row.plan_item_id = item.id
            db.add(session_row)
        await db.flush()

        # Re-fetch with eager-loaded treatment.teeth / .catalog_item for the response.
        reloaded = await db.execute(
            select(PlannedTreatmentItem)
            .options(
                selectinload(PlannedTreatmentItem.treatment).options(
                    selectinload(Treatment.teeth),
                    selectinload(Treatment.catalog_item).selectinload(
                        TreatmentCatalogItem.sessions
                    ),
                ),
                selectinload(PlannedTreatmentItem.sessions),
            )
            .where(PlannedTreatmentItem.id == item.id)
        )
        item = reloaded.scalar_one()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_TREATMENT_ADDED,
            _treatment_added_payload(plan, item, user_id),
            db=db,
        )

        return item

    @staticmethod
    async def update_item(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        data: dict,
    ) -> PlannedTreatmentItem | None:
        """Update scheduling metadata on a planned treatment item."""
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None

        # The plan-lock guard protects the patient-facing contract: items,
        # prices, sequence. Reassigning who performs a treatment doesn't
        # change that contract, so doctor-only updates skip the guard —
        # clinicians need to swap responsibility even after the plan is
        # validated. Any other field still respects the lock.
        non_doctor_keys = {k for k in data if k != "assigned_professional_id"}
        if non_doctor_keys and _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")

        result = await db.execute(
            select(PlannedTreatmentItem)
            .where(
                PlannedTreatmentItem.id == item_id,
                PlannedTreatmentItem.treatment_plan_id == plan_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
            )
            .options(*_item_with_sessions_loader())
        )
        item = result.scalar_one_or_none()
        if not item:
            return None

        # Completed/cancelled items preserve the doctor that was responsible
        # at the time. ``completed_by`` is the source of truth for "who did
        # it" once an item is done — don't let later edits rewrite history.
        if "assigned_professional_id" in data and item.status != "pending":
            raise ValueError("Cannot change the assigned doctor on a non-pending item")

        # ``assigned_professional_id`` is nullable on purpose — the caller may
        # want to clear it. The router passes ``model_dump(exclude_unset=True)``
        # so a missing key means "do not touch", while ``None`` means "unset".
        if "assigned_professional_id" in data:
            new_professional_id = data.pop("assigned_professional_id")
            if new_professional_id is not None:
                await _validate_professional_in_clinic(db, clinic_id, new_professional_id)
            item.assigned_professional_id = new_professional_id

        for key, value in data.items():
            if value is not None and hasattr(item, key):
                setattr(item, key, value)

        return item

    @staticmethod
    async def reorder_items(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_ids: list[UUID],
    ) -> list[PlannedTreatmentItem] | None:
        """Set `sequence_order` of items to match the position in `item_ids`.

        Validates that `item_ids` covers exactly the plan's items (no missing, no
        extras). Returns the reordered items or None if the plan does not exist.
        Raises ValueError on validation failure.
        """
        # Load plan to confirm ownership (with budget for lock check).
        plan_q = await db.execute(
            select(TreatmentPlan)
            .where(
                TreatmentPlan.id == plan_id,
                TreatmentPlan.clinic_id == clinic_id,
                TreatmentPlan.deleted_at.is_(None),
            )
            .options(selectinload(TreatmentPlan.budget))
        )
        plan = plan_q.scalar_one_or_none()
        if not plan:
            return None
        if _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")

        # Load current items.
        items_q = await db.execute(
            select(PlannedTreatmentItem).where(
                PlannedTreatmentItem.treatment_plan_id == plan_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
            )
        )
        current = {i.id: i for i in items_q.scalars().all()}

        # Validate set equality — no missing or extra IDs.
        requested = list(item_ids)
        if len(requested) != len(set(requested)):
            raise ValueError("Duplicate item ids not allowed")
        if set(requested) != set(current.keys()):
            raise ValueError("item_ids must cover exactly the plan's current items")

        # Apply new order.
        for index, item_id in enumerate(requested):
            current[item_id].sequence_order = index

        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_ITEMS_REORDERED,
            {
                "clinic_id": str(clinic_id),
                "plan_id": str(plan_id),
                "item_ids": [str(i) for i in requested],
            },
        )

        return [current[i] for i in requested]

    @staticmethod
    async def remove_item(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        user_id: UUID,
    ) -> bool:
        """Remove an item from the plan.

        Orphan rule: if the removed item was the last active PlannedTreatmentItem
        referencing its Treatment and that Treatment is still `planned`, soft-delete
        the Treatment so the odontogram reflects the removal. `performed` Treatments
        are kept (clinical history).
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return False
        if _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")

        result = await db.execute(
            select(PlannedTreatmentItem).where(
                PlannedTreatmentItem.id == item_id,
                PlannedTreatmentItem.treatment_plan_id == plan_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
            )
        )
        item = result.scalar_one_or_none()
        if not item:
            return False

        # ``appointment_treatments`` references the item through a NOT NULL
        # FK without ondelete, so a booked item failed the DELETE with a 500
        # (#750). A live booking blocks the removal; links to cancelled
        # appointments are dead and go with the item.
        links = (
            await db.execute(
                select(AppointmentTreatment, Appointment.status)
                .join(Appointment, Appointment.id == AppointmentTreatment.appointment_id)
                .where(
                    Appointment.clinic_id == clinic_id,
                    AppointmentTreatment.planned_treatment_item_id == item.id,
                )
            )
        ).all()
        if any(status != "cancelled" for _, status in links):
            raise PlanItemBookedError(
                "Treatment is booked in an appointment; unlink it there first"
            )
        for link, _ in links:
            await db.delete(link)

        treatment_id = item.treatment_id
        await db.delete(item)
        await db.flush()

        # Orphan check — any other active item still referencing the Treatment?
        other_refs = await db.execute(
            select(func.count(PlannedTreatmentItem.id)).where(
                PlannedTreatmentItem.treatment_id == treatment_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
            )
        )
        remaining = other_refs.scalar_one() or 0
        if remaining == 0:
            treatment = await db.get(Treatment, treatment_id)
            if treatment and treatment.deleted_at is None and treatment.status == "planned":
                from app.modules.odontogram.service import TreatmentService

                await TreatmentService.delete(
                    db, clinic_id, treatment_id, user_id, check_links=False
                )

        # Snapshot payload — budget needs ``budget_id`` to find the
        # matching line without importing treatment_plan models.
        await event_bus.publish(
            EventType.TREATMENT_PLAN_TREATMENT_REMOVED,
            {
                "plan_id": str(plan_id),
                "item_id": str(item_id),
                "treatment_id": str(treatment_id),
                "clinic_id": str(clinic_id),
                "budget_id": str(plan.budget_id) if plan.budget_id else None,
                "user_id": str(user_id) if user_id else None,
            },
            db=db,
        )

        return True

    @staticmethod
    async def follow_treatment_surfaces(
        db: AsyncSession, clinic_id: UUID, treatment_id: UUID, user_id: UUID | None = None
    ) -> None:
        """Follow a surface edit made on the odontogram (classic chart).

        The new surfaces change ``treatment.price_snapshot``. Like the
        unified odontogram's replacement, the plan item takes the new price
        (pending sessions rescaled, completed ones kept, as in
        ``_reprice_sessions``) and the draft quote line is replaced through
        ``treatment_removed`` + ``treatment_added`` (the budget handlers
        no-op on a non-draft quote). A locked plan refuses the edit with
        ``PlanLockedError``. A treatment on no plan is left alone.
        """
        plan_id = (
            await db.execute(
                select(PlannedTreatmentItem.treatment_plan_id).where(
                    PlannedTreatmentItem.treatment_id == treatment_id,
                    PlannedTreatmentItem.clinic_id == clinic_id,
                )
            )
        ).scalar_one_or_none()
        if plan_id is None:
            return
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if plan is None:
            return
        if _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")
        item = next((i for i in plan.items if i.treatment_id == treatment_id), None)
        if item is None or item.treatment is None:
            return
        if _budget_line_pricing(item)[0] > 1:
            # Instalment line (N x P): its sessions were set from the
            # instalment price, not from the surfaces. Leave it as before.
            return

        # ``item.treatment`` is the publisher's identity-map instance: it
        # already holds the new surfaces and price.
        if item.treatment.price_snapshot is not None:
            TreatmentPlanService._reprice_sessions(
                plan, {treatment_id: Decimal(str(item.treatment.price_snapshot))}
            )
        await db.flush()

        if plan.budget_id is None:
            return
        await event_bus.publish(
            EventType.TREATMENT_PLAN_TREATMENT_REMOVED,
            {
                "plan_id": str(plan.id),
                "item_id": str(item.id),
                "treatment_id": str(treatment_id),
                "clinic_id": str(clinic_id),
                "budget_id": str(plan.budget_id),
                "user_id": str(user_id) if user_id else None,
            },
            db=db,
        )
        await event_bus.publish(
            EventType.TREATMENT_PLAN_TREATMENT_ADDED,
            _treatment_added_payload(plan, item, user_id),
            db=db,
        )

    @staticmethod
    async def _load_item_with_sessions(
        db: AsyncSession, clinic_id: UUID, plan_id: UUID, item_id: UUID
    ) -> PlannedTreatmentItem | None:
        result = await db.execute(
            select(PlannedTreatmentItem)
            .where(
                PlannedTreatmentItem.id == item_id,
                PlannedTreatmentItem.treatment_plan_id == plan_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
            )
            .options(*_item_with_sessions_loader())
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def _ensure_unlocked(db: AsyncSession, clinic_id: UUID, plan_id: UUID) -> None:
        """Session edits, adds and deletes change what the item books.

        At acceptance ``_reprice_sessions`` makes Σ(sessions) equal the accepted
        line, and payments books each session's amount on completion. So a
        locked plan refuses these the same way it refuses item edits.
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if plan is not None and _is_plan_locked(plan):
            raise PlanLockedError("Plan is locked by an active budget")

    @staticmethod
    async def complete_session(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        session_id: UUID,
        user_id: UUID,
        completed_without_appointment: bool = False,
        notes: str | None = None,
        performed_by: UUID | None = None,
        appointment_professional_id: UUID | None = None,
    ) -> PlannedTreatmentItem | None:
        """Mark one session of a plan item as completed.

        ``user_id`` is the recorder. The performer stamped on the Treatment is
        ``performed_by`` (validated, ``InvalidPerformerError`` otherwise), else
        the line's / plan's assigned professional, else
        ``appointment_professional_id``, else the user (see
        ``odontogram.service.resolve_performer``).

        Publishes ``treatment_plan.item_session_completed`` (consumed by
        payments → earned ledger). When this is the last non-pending
        session, the parent item is finalized: status flips to
        ``completed``, the Treatment is performed, and the existing
        ``treatment_plan.treatment_completed`` audit/recall path runs.
        """
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None

        # Money is booked on completion, so the plan must be past quote
        # acceptance: sessions are repriced to the accepted budget only
        # then. Odontogram-first / appointment paths are not gated here.
        plan = await db.get(TreatmentPlan, plan_id)
        if not plan or plan.status != "active":
            raise ValueError("Plan must be active to complete treatments")

        session = next((s for s in item.sessions if s.id == session_id), None)
        if not session:
            raise ValueError("Session not found")
        if session.status != "pending":
            raise ValueError("Session is not pending")

        from app.modules.odontogram.service import resolve_performer

        performer_id = await resolve_performer(
            db,
            clinic_id,
            user_id,
            performed_by,
            (
                item.assigned_professional_id or plan.assigned_professional_id,
                appointment_professional_id,
            ),
        )

        session.status = "completed"
        session.completed_at = datetime.now(UTC)
        session.completed_by = user_id
        if notes:
            session.notes = notes

        await db.flush()

        patient_id_str: str | None = None
        if item.treatment:
            patient_id_str = str(item.treatment.patient_id)

        await event_bus.publish(
            EventType.TREATMENT_PLAN_ITEM_SESSION_COMPLETED,
            {
                "clinic_id": str(clinic_id),
                "plan_id": str(plan_id),
                "item_id": str(item_id),
                "session_id": str(session.id),
                "sequence": session.sequence,
                "label": session.label,
                "amount": str(session.amount),
                "treatment_id": str(item.treatment_id),
                "patient_id": patient_id_str,
                "completed_by": str(user_id),
                "recorded_by": str(user_id),
                "performed_by": str(performer_id),
                "occurred_at": session.completed_at.isoformat(),
            },
            db=db,
        )

        # Item finalizes when every session is in a terminal state and at
        # least one was actually completed (otherwise an all-cancelled
        # set would silently mark the item done).
        terminal_states = {"completed", "cancelled"}
        all_terminal = all(s.status in terminal_states for s in item.sessions)
        any_completed = any(s.status == "completed" for s in item.sessions)
        if all_terminal and any_completed and item.status != "completed":
            await TreatmentPlanService._finalize_item(
                db,
                clinic_id=clinic_id,
                plan_id=plan_id,
                item=item,
                user_id=user_id,
                completed_without_appointment=completed_without_appointment,
                notes=notes,
                performer_id=performer_id,
            )

        return item

    @staticmethod
    async def _finalize_item(
        db: AsyncSession,
        *,
        clinic_id: UUID,
        plan_id: UUID,
        item: PlannedTreatmentItem,
        user_id: UUID,
        completed_without_appointment: bool,
        notes: str | None,
        performer_id: UUID | None = None,
    ) -> None:
        """Flip the item to completed and run the legacy completion path.

        Performs the Treatment, publishes ``treatment_completed`` (recalls /
        odontogram) and the audit hint. Does NOT publish earned events —
        those flow per-session via ``item_session_completed``.
        """
        item.status = "completed"
        item.completed_at = datetime.now(UTC)
        item.completed_by = user_id
        item.completed_without_appointment = completed_without_appointment
        if notes and not item.notes:
            item.notes = notes

        from app.modules.odontogram.service import TreatmentService

        await TreatmentService.perform(
            db=db,
            clinic_id=clinic_id,
            treatment_id=item.treatment_id,
            user_id=user_id,
            notes=notes,
            # The sessions already booked the money (item_session_completed
            # → payments earned rows); publishing the full price here would
            # double-charge the patient.
            publish_price=False,
            # The odontogram edit modal can mark the item's treatment
            # performed ("existing") before its last session; the item must
            # still finalize (#897). With no price, a repeat books nothing.
            refuse_if_performed=False,
            performer_fallbacks=(performer_id,),
        )

        item_name: str | None = None
        patient_id_str: str | None = None
        treatment_category_key: str | None = None
        if item.treatment:
            patient_id_str = str(item.treatment.patient_id)
            if item.treatment.catalog_item:
                item_name = catalog_name(item.treatment.catalog_item.names)
                if item.treatment.catalog_item.category:
                    treatment_category_key = item.treatment.catalog_item.category.key

        await event_bus.publish(
            EventType.TREATMENT_PLAN_TREATMENT_COMPLETED,
            {
                "plan_id": str(plan_id),
                "item_id": str(item.id),
                "treatment_id": str(item.treatment_id),
                "clinic_id": str(clinic_id),
                "patient_id": patient_id_str,
                "completed_by": str(user_id),
                "item_name": item_name,
                "occurred_at": item.completed_at.isoformat() if item.completed_at else None,
                "treatment_category_key": treatment_category_key,
            },
        )

        await event_bus.publish(
            EventType.TREATMENT_PLAN_ITEM_COMPLETED_WITHOUT_NOTE,
            {
                "clinic_id": str(clinic_id),
                "patient_id": patient_id_str,
                "plan_id": str(plan_id),
                "plan_item_id": str(item.id),
                "user_id": str(user_id),
                "item_name": item_name,
                "occurred_at": item.completed_at.isoformat() if item.completed_at else None,
            },
        )

        await TreatmentPlanService._check_and_complete_plan(db, clinic_id, plan_id)

    @staticmethod
    async def complete_item(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        user_id: UUID,
        completed_without_appointment: bool = True,
        notes: str | None = None,
        performed_by: UUID | None = None,
        appointment_professional_id: UUID | None = None,
    ) -> PlannedTreatmentItem | None:
        """Back-compat shim: complete the next pending session of an item.

        Items always have ≥1 session post-migration (tp_0006 backfill).
        For single-session items this behaves like the legacy flow. For
        multi-session items it advances one session per call — callers
        targeting a specific session should use ``complete_session``.
        """
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None
        if item.status == "completed":
            return item

        next_session = next(
            (s for s in sorted(item.sessions, key=lambda x: x.sequence) if s.status == "pending"),
            None,
        )
        if next_session is None:
            raise ValueError("No pending sessions to complete")

        return await TreatmentPlanService.complete_session(
            db,
            clinic_id=clinic_id,
            plan_id=plan_id,
            item_id=item_id,
            session_id=next_session.id,
            user_id=user_id,
            completed_without_appointment=completed_without_appointment,
            notes=notes,
            performed_by=performed_by,
            appointment_professional_id=appointment_professional_id,
        )

    @staticmethod
    async def cancel_session(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        session_id: UUID,
        user_id: UUID,
        notes: str | None = None,
    ) -> PlannedTreatmentItem | None:
        """Mark a pending session as cancelled (no earned entry generated)."""
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None
        session = next((s for s in item.sessions if s.id == session_id), None)
        if not session:
            raise ValueError("Session not found")
        if session.status != "pending":
            raise ValueError("Only pending sessions can be cancelled")

        terminal_states = {"completed", "cancelled"}
        other_sessions = [s for s in item.sessions if s.id != session_id]
        would_cancel_item = not any(s.status == "completed" for s in other_sessions) and all(
            s.status in terminal_states for s in other_sessions
        )

        if would_cancel_item:
            plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
            if plan and plan.status != "active":
                raise DraftPlanCancellationError(
                    "Cannot cancel the last pending session on a non-active plan; remove the item instead"
                )

        session.status = "cancelled"
        session.completed_at = datetime.now(UTC)
        session.completed_by = user_id
        if notes:
            session.notes = notes
        await db.flush()
        # Handle the item when all sessions reach a terminal state.
        terminal_states = {"completed", "cancelled"}
        all_terminal = bool(item.sessions) and all(
            s.status in terminal_states for s in item.sessions
        )
        any_completed = any(s.status == "completed" for s in item.sessions)

        if all_terminal and any_completed and item.status != "completed":
            await TreatmentPlanService._finalize_item(
                db,
                clinic_id=clinic_id,
                plan_id=plan_id,
                item=item,
                user_id=user_id,
                completed_without_appointment=False,
                notes=None,
            )
        elif all_terminal and not any_completed:
            # All sessions were cancelled; do not record treatment as performed.
            item.status = "cancelled"
            await db.flush()

            if plan and item.treatment_id:
                await TreatmentPlanService._cleanup_orphan_planned_treatments(
                    db, clinic_id, plan, user_id, item=item
                )
            await TreatmentPlanService._check_and_complete_plan(db, clinic_id, plan_id)
        return item

    @staticmethod
    async def update_session(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        session_id: UUID,
        data: dict,
    ) -> PlannedTreatmentItem | None:
        """Edit a pending session's label/amount/notes."""
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None
        session = next((s for s in item.sessions if s.id == session_id), None)
        if not session:
            raise ValueError("Session not found")
        if session.status != "pending":
            raise ValueError("Cannot edit a non-pending session")
        await TreatmentPlanService._ensure_unlocked(db, clinic_id, plan_id)

        if "label" in data:
            session.label = data["label"]
        if "amount" in data and data["amount"] is not None:
            session.amount = Decimal(str(data["amount"]))
        if "notes" in data:
            session.notes = data["notes"]
        return item

    @staticmethod
    async def add_session_manual(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        data: dict,
    ) -> PlannedTreatmentItem | None:
        """Append a new session row at the next sequence number."""
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None
        await TreatmentPlanService._ensure_unlocked(db, clinic_id, plan_id)
        next_seq = (max((s.sequence for s in item.sessions), default=0)) + 1
        amount = data.get("amount")
        if amount is None:
            raise ValueError("amount is required")
        item.sessions.append(
            PlannedTreatmentItemSession(
                sequence=next_seq,
                label=data.get("label"),
                amount=Decimal(str(amount)),
                status="pending",
            )
        )
        # The id is a Python-side default applied at flush; without it the
        # response serialized the new session with ``id: None`` (500).
        await db.flush()
        return item

    @staticmethod
    async def delete_session(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        session_id: UUID,
        *,
        allow_zero_pending: bool = False,
    ) -> PlannedTreatmentItem | None:
        """Remove a pending session without deleting the last pending one."""
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None

        session = next((s for s in item.sessions if s.id == session_id), None)
        if not session:
            raise ValueError("Session not found")
        if session.status != "pending":
            raise ValueError("Cannot delete a non-pending session")

        await TreatmentPlanService._ensure_unlocked(db, clinic_id, plan_id)

        pending_count = sum(1 for s in item.sessions if s.status == "pending")
        completed_count = sum(1 for s in item.sessions if s.status == "completed")
        if pending_count <= 1 and not (allow_zero_pending and completed_count > 0):
            raise ValueError("Cannot delete the only remaining pending session")

        item.sessions.remove(session)
        await db.flush()
        return item

    @staticmethod
    async def update_installments(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        item_id: UUID,
        installments: int,
        user_id: UUID,
        installment_labels: list[str] | None = None,
    ) -> PlannedTreatmentItem | None:
        """Change the number of instalments on a plan item.

        Reuses ``add_session_manual``, ``delete_session``, ``update_session``
        and ``_reprice_sessions``:
        - Completed sessions are never modified; refuses going below their count.
        - Increasing appends pending sessions at the item's unit price P.
        - Decreasing deletes only pending sessions from the end.
        - Pending sessions are relabelled ``k/N`` (or via caller-provided labels).
        - Reprices the line to ``N × P`` via ``_reprice_sessions`` and syncs any
          linked draft budget.
        """
        if not isinstance(installments, int) or isinstance(installments, bool):
            raise ValueError("installments must be an integer")
        if installments < 1 or installments > MAX_INSTALLMENTS:
            raise ValueError(f"installments must be between 1 and {MAX_INSTALLMENTS}")
        if installment_labels is not None and len(installment_labels) != installments:
            raise ValueError("installment_labels must hold exactly one label per installment")

        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None
        if plan.status not in ("draft", "pending", "active"):
            raise ValueError("Cannot modify instalments on a completed/closed plan")
        await TreatmentPlanService._ensure_unlocked(db, clinic_id, plan_id)

        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if not item:
            return None
        if item.status != "pending":
            raise ValueError("Cannot change instalments on a non-pending item")
        if installments > 1:
            await _ensure_recurring_catalog_item(
                db, item.treatment.catalog_item_id if item.treatment else None
            )

        sessions_sorted = sorted(item.sessions, key=lambda s: s.sequence)
        completed = [s for s in sessions_sorted if s.status == "completed"]
        pending = [s for s in sessions_sorted if s.status == "pending"]
        completed_count = len(completed)

        if installments < completed_count:
            raise ValueError(
                f"Cannot reduce instalments to {installments}: "
                f"{completed_count} session(s) already completed"
            )

        if pending:
            unit_price = Decimal(str(pending[-1].amount))
        elif completed:
            unit_price = Decimal(str(completed[-1].amount))
        elif (
            item.treatment
            and item.treatment.catalog_item
            and item.treatment.catalog_item.default_price is not None
        ):
            unit_price = Decimal(str(item.treatment.catalog_item.default_price))
        else:
            unit_price = Decimal("0.00")

        target_pending = installments - completed_count
        delta = target_pending - len(pending)

        if delta > 0:
            for _ in range(delta):
                await TreatmentPlanService.add_session_manual(
                    db,
                    clinic_id,
                    plan_id,
                    item_id,
                    {"amount": unit_price, "label": None},
                )
        elif delta < 0:
            to_remove = list(reversed(pending[target_pending:]))
            for session_row in to_remove:
                await TreatmentPlanService.delete_session(
                    db,
                    clinic_id,
                    plan_id,
                    item_id,
                    session_row.id,
                    allow_zero_pending=(completed_count > 0),
                )

        # Relabel remaining pending sessions k/N (never touch completed rows).
        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if item is None:
            return None
        updated_pending = [
            s for s in sorted(item.sessions, key=lambda x: x.sequence) if s.status == "pending"
        ]
        for offset, session_row in enumerate(updated_pending, start=1):
            ordinal = completed_count + offset
            new_label = (
                installment_labels[ordinal - 1]
                if installment_labels
                else f"{ordinal}/{installments}"
            )
            await TreatmentPlanService.update_session(
                db,
                clinic_id,
                plan_id,
                item_id,
                session_row.id,
                {"label": new_label},
            )

        # Reprice via the existing repricing rules so completed rows stay
        # immutable and the line total matches N × P.
        plan_reloaded = await TreatmentPlanService.get(db, clinic_id, plan_id)
        booked = sum((Decimal(str(s.amount)) for s in completed), Decimal("0.00"))
        target_total = (unit_price * installments).quantize(Decimal("0.01"))
        if booked > target_total:
            target_total = (booked + unit_price * target_pending).quantize(Decimal("0.01"))

        if plan_reloaded is not None:
            TreatmentPlanService._reprice_sessions(plan_reloaded, {item.treatment_id: target_total})

        item = await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)
        if item is None:
            return None
        if item.treatment is not None:
            item.treatment.price_snapshot = target_total
        await db.flush()

        # If every remaining pending session was removed down to completed_count,
        # finalize the item when the plan is active (mirrors cancel_session).
        terminal_states = {"completed", "cancelled"}
        all_terminal = bool(item.sessions) and all(
            s.status in terminal_states for s in item.sessions
        )
        if all_terminal and completed_count > 0 and item.status != "completed":
            if plan.status == "active":
                await TreatmentPlanService._finalize_item(
                    db,
                    clinic_id=clinic_id,
                    plan_id=plan_id,
                    item=item,
                    user_id=user_id,
                    completed_without_appointment=False,
                    notes=None,
                )

        if plan.budget_id is not None:
            await TreatmentPlanService.request_budget_sync(db, clinic_id, plan_id, user_id)

        return await TreatmentPlanService._load_item_with_sessions(db, clinic_id, plan_id, item_id)

    @staticmethod
    async def _check_and_complete_plan(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
    ) -> None:
        """Complete the plan when all items are completed or cancelled."""
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan or plan.status != "active":
            return

        terminal_states = {"completed", "cancelled"}
        has_pending = any(item.status not in terminal_states for item in plan.items)
        if has_pending:
            return

        old_status = plan.status
        plan.status = "completed"

        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": old_status,
                "new_status": "completed",
                "clinic_id": str(clinic_id),
            },
        )

        logger.info(
            "Auto-completed treatment plan %s (all items terminal)",
            plan.id,
        )

    # -------------------------------------------------------------------------
    # Budget Integration
    # -------------------------------------------------------------------------

    @staticmethod
    async def link_budget(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        budget_id: UUID,
    ) -> TreatmentPlan | None:
        """Link an existing budget to the plan."""
        from app.modules.budget.models import Budget

        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None

        # Verify budget exists and belongs to same clinic/patient
        budget = await db.get(Budget, budget_id)
        if not budget or budget.clinic_id != clinic_id:
            raise ValueError("Invalid budget")

        if budget.patient_id != plan.patient_id:
            raise ValueError("Budget belongs to different patient")

        if budget.status in TERMINAL_BUDGET_STATUSES:
            raise ValueError("Cannot link a cancelled, rejected or expired budget")

        if plan.budget_id and plan.budget_id != budget_id:
            current = await db.get(Budget, plan.budget_id)
            if current is not None and current.status not in TERMINAL_BUDGET_STATUSES:
                raise ValueError("Plan already has a live budget")

        # ``treatment_plans.budget_id`` is unique — fail clean instead of a 500.
        other = await db.scalar(
            select(TreatmentPlan.id).where(
                TreatmentPlan.budget_id == budget_id,
                TreatmentPlan.id != plan_id,
            )
        )
        if other is not None:
            raise ValueError("Budget is already linked to another plan")

        plan.budget_id = budget_id

        return plan

    @staticmethod
    async def request_budget_sync(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID | None = None,
    ) -> bool:
        """Request budget module to sync items.

        Builds a denormalized items snapshot so the budget handler can
        reconcile without importing treatment_plan / odontogram models
        (ADR 0003).
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan or not plan.budget_id:
            return False

        from app.modules.catalog.models import TreatmentCatalogItem

        plan_items = await db.execute(
            select(PlannedTreatmentItem)
            .options(
                selectinload(PlannedTreatmentItem.treatment).options(
                    selectinload(Treatment.teeth),
                    selectinload(Treatment.catalog_item).selectinload(
                        TreatmentCatalogItem.sessions
                    ),
                ),
                selectinload(PlannedTreatmentItem.sessions),
            )
            .where(
                PlannedTreatmentItem.treatment_plan_id == plan_id,
                PlannedTreatmentItem.clinic_id == clinic_id,
                # A cancelled item will not be done: never quote it (#1507).
                PlannedTreatmentItem.status != "cancelled",
            )
        )
        items_payload = []
        for plan_item in plan_items.scalars().all():
            treatment = plan_item.treatment
            if not treatment or not treatment.catalog_item_id:
                continue
            primary_tooth = treatment.teeth[0].tooth_number if treatment.teeth else None
            primary_surfaces = treatment.teeth[0].surfaces if treatment.teeth else None
            budget_qty, budget_unit_price = _budget_line_pricing(plan_item)
            items_payload.append(
                {
                    "item_id": str(plan_item.id),
                    "treatment_id": str(treatment.id),
                    "catalog_item_id": str(treatment.catalog_item_id),
                    "tooth_number": primary_tooth,
                    "surfaces": primary_surfaces,
                    "quantity": budget_qty,
                    "unit_price": (
                        str(budget_unit_price) if budget_unit_price is not None else None
                    ),
                }
            )

        await event_bus.publish(
            EventType.TREATMENT_PLAN_BUDGET_SYNC_REQUESTED,
            {
                "plan_id": str(plan_id),
                "budget_id": str(plan.budget_id),
                "clinic_id": str(clinic_id),
                "items": items_payload,
                "user_id": str(user_id) if user_id else None,
            },
            db=db,
        )

        return True

    # -------------------------------------------------------------------------
    # Bandeja de planes (cross-module pipeline view)
    # -------------------------------------------------------------------------

    @staticmethod
    async def list_pipeline(
        db: AsyncSession,
        clinic_id: UUID,
        tab: str,
        page: int = 1,
        page_size: int = 20,
        doctor_id: UUID | None = None,
        search: str | None = None,
    ) -> tuple[list[dict], int]:
        """Pipeline bandeja query — joins plans + budgets + appointments.

        Returns ``(rows, total)`` with rows shaped as ``PipelineRow``
        dicts ready to be returned by FastAPI. The query is implemented
        with raw SQL because the JOIN spans three modules
        (treatment_plan + budget + agenda) and `treatment_plan`'s
        manifest declares the dependency on both. Splitting into ORM
        round-trips would be N+1; doing it in one statement is fastest
        and pageable.
        """
        from sqlalchemy import text as sa_text

        # ----- per-tab WHERE clause ------------------------------------
        # Five tabs documented in docs/workflows/plan-budget-flow.md §5.
        if tab == "por_presupuestar":
            tab_where = "p.status = 'pending' AND b.status = 'draft'"
            order_by = "COALESCE(p.confirmed_at, p.created_at) DESC"
        elif tab == "esperando_paciente":
            tab_where = "p.status = 'pending' AND b.status IN ('sent', 'expired')"
            order_by = "COALESCE(p.confirmed_at, p.created_at) ASC"  # oldest first
        elif tab == "sin_cita":
            tab_where = (
                "p.status = 'active' "
                "AND COALESCE(appt.future_count, 0) = 0 "
                "AND COALESCE(appt.past_count, 0) = 0"
            )
            order_by = "p.updated_at DESC"
        elif tab == "sin_proxima_cita":
            tab_where = (
                "p.status = 'active' "
                "AND COALESCE(appt.future_count, 0) = 0 "
                "AND COALESCE(appt.past_count, 0) > 0 "
                "AND COALESCE(items.pending_count, 0) > 0"
            )
            order_by = "appt.last_past_at DESC NULLS LAST"
        elif tab == "cerrados":
            tab_where = "p.status = 'closed' AND p.closed_at >= (NOW() - INTERVAL '90 days')"
            order_by = "p.closed_at DESC"
        else:
            raise ValueError(f"Unknown pipeline tab '{tab}'")

        params: dict[str, object] = {"clinic_id": clinic_id}
        extra_where = ""
        if doctor_id is not None:
            extra_where += " AND p.assigned_professional_id = :doctor_id"
            params["doctor_id"] = doctor_id
        for i, term in enumerate((search or "").split()):
            # Only the index is interpolated; the term is a bound parameter.
            # ESCAPE keeps a typed ``%`` / ``_`` literal (#1245), the raw-SQL
            # form of ``autoescape=True``.
            extra_where += (
                f" AND (p.plan_number ILIKE :q{i} ESCAPE '/' OR p.title ILIKE :q{i} ESCAPE '/'"
                f" OR pat.first_name ILIKE :q{i} ESCAPE '/'"
                f" OR pat.last_name ILIKE :q{i} ESCAPE '/')"
            )
            escaped = term.replace("/", "//").replace("%", "/%").replace("_", "/_")
            params[f"q{i}"] = f"%{escaped}%"

        # ----- shared SELECT --------------------------------------------
        base_sql = f"""
            WITH item_counts AS (
                SELECT
                    treatment_plan_id AS plan_id,
                    COUNT(*) AS total_count,
                    COUNT(*) FILTER (WHERE status = 'completed') AS completed_count,
                    COUNT(*) FILTER (WHERE status = 'pending') AS pending_count
                FROM planned_treatment_items
                WHERE clinic_id = :clinic_id
                GROUP BY treatment_plan_id
            ),
            plan_appts AS (
                SELECT
                    pti.treatment_plan_id AS plan_id,
                    COUNT(*) FILTER (
                        WHERE a.start_time >= NOW()
                          AND a.status NOT IN ('cancelled', 'no_show')
                    ) AS future_count,
                    COUNT(*) FILTER (
                        WHERE a.start_time < NOW()
                          AND a.status NOT IN ('cancelled', 'no_show')
                    ) AS past_count,
                    MAX(a.start_time) FILTER (
                        WHERE a.start_time < NOW()
                          AND a.status NOT IN ('cancelled', 'no_show')
                    ) AS last_past_at,
                    MIN(a.start_time) FILTER (
                        WHERE a.start_time >= NOW()
                          AND a.status NOT IN ('cancelled', 'no_show')
                    ) AS next_future_at
                FROM planned_treatment_items pti
                JOIN appointment_treatments at ON at.planned_treatment_item_id = pti.id
                JOIN appointments a ON a.id = at.appointment_id
                WHERE pti.clinic_id = :clinic_id
                GROUP BY pti.treatment_plan_id
            ),
            next_appt AS (
                SELECT DISTINCT ON (pti.treatment_plan_id)
                    pti.treatment_plan_id AS plan_id,
                    a.id AS id,
                    a.start_time AS start_at,
                    a.cabinet_id AS cabinet_id,
                    a.professional_id AS professional_id
                FROM planned_treatment_items pti
                JOIN appointment_treatments at ON at.planned_treatment_item_id = pti.id
                JOIN appointments a ON a.id = at.appointment_id
                WHERE pti.clinic_id = :clinic_id
                  AND a.start_time >= NOW()
                  AND a.status NOT IN ('cancelled', 'no_show')
                ORDER BY pti.treatment_plan_id, a.start_time ASC
            )
            SELECT
                p.id AS plan_id,
                p.plan_number,
                p.title AS plan_title,
                p.status AS plan_status,
                p.closure_reason,
                p.confirmed_at,
                p.closed_at,
                p.updated_at,
                pat.id AS patient_id,
                pat.first_name,
                pat.last_name,
                pat.phone,
                pat.do_not_contact,
                COALESCE(items.total_count, 0) AS items_total,
                COALESCE(items.completed_count, 0) AS items_completed,
                b.id AS budget_id,
                b.status AS budget_status,
                b.total AS budget_total,
                b.valid_until,
                b.last_reminder_sent_at,
                b.viewed_at,
                na.id AS next_appt_id,
                na.start_at AS next_appt_start_at,
                na.cabinet_id AS next_appt_cabinet,
                na.professional_id AS next_appt_professional
            FROM treatment_plans p
            JOIN patients pat ON pat.id = p.patient_id
            LEFT JOIN budgets b ON b.id = p.budget_id
            LEFT JOIN item_counts items ON items.plan_id = p.id
            LEFT JOIN plan_appts appt ON appt.plan_id = p.id
            LEFT JOIN next_appt na ON na.plan_id = p.id
            WHERE p.clinic_id = :clinic_id
              AND p.deleted_at IS NULL
              -- Reception's call list: archived patients stay out (#1646),
              -- as patients/CLAUDE.md asks of every outreach list.
              AND pat.status <> 'archived'
              AND ({tab_where})
              {extra_where}
        """

        # ----- count + page ---------------------------------------------
        count_result = await db.execute(
            sa_text(f"SELECT COUNT(*) AS total FROM ({base_sql}) sub"),
            params,
        )
        total = count_result.scalar() or 0

        page_params = dict(params)
        page_params["limit"] = page_size
        page_params["offset"] = (page - 1) * page_size
        rows_result = await db.execute(
            sa_text(f"{base_sql} ORDER BY {order_by} LIMIT :limit OFFSET :offset"),
            page_params,
        )

        # ----- shape rows -----------------------------------------------
        now = datetime.now(UTC)
        out: list[dict] = []
        for r in rows_result.mappings().all():
            anchor = r["confirmed_at"] or r["closed_at"] or r["updated_at"]
            days_in_status = (now - anchor).days if anchor is not None else 0
            patient_brief = {
                "id": r["patient_id"],
                "first_name": r["first_name"],
                "last_name": r["last_name"],
                "phone": r["phone"],
                "do_not_contact": r["do_not_contact"],
            }
            budget_brief = None
            if r["budget_id"]:
                budget_brief = {
                    "id": r["budget_id"],
                    "status": r["budget_status"],
                    "total": float(r["budget_total"]) if r["budget_total"] is not None else None,
                    "valid_until": r["valid_until"],
                    "last_reminder_sent_at": r["last_reminder_sent_at"],
                    "viewed_at": r["viewed_at"],
                }
            next_appt = None
            if r["next_appt_id"]:
                next_appt = {
                    "id": r["next_appt_id"],
                    "start_at": r["next_appt_start_at"],
                    "cabinet_id": r["next_appt_cabinet"],
                    "professional_id": r["next_appt_professional"],
                }
            out.append(
                {
                    "plan_id": r["plan_id"],
                    "plan_number": r["plan_number"],
                    "plan_title": r["plan_title"],
                    "plan_status": r["plan_status"],
                    "days_in_status": max(days_in_status, 0),
                    "closure_reason": r["closure_reason"],
                    "items_total": r["items_total"],
                    "items_completed": r["items_completed"],
                    "patient": patient_brief,
                    "budget": budget_brief,
                    "next_appointment": next_appt,
                }
            )
        return out, total

    # -------------------------------------------------------------------------
    # Workflow Transitions (confirm / close / reactivate)
    # -------------------------------------------------------------------------

    @staticmethod
    def _build_plan_snapshot(plan: TreatmentPlan, patient: Patient | None) -> dict:
        """Build the snapshot payload used for cross-module events."""
        items_payload = []
        total_estimated = 0.0
        for item in plan.items:
            # A cancelled item will not be done: it stays off the quote that
            # confirm() builds from this snapshot, and off its total (#1507).
            if item.status == "cancelled":
                continue
            treatment = item.treatment
            if treatment is None:
                continue
            primary_tooth = treatment.teeth[0].tooth_number if treatment.teeth else None
            primary_surfaces = treatment.teeth[0].surfaces if treatment.teeth else None
            budget_qty, budget_unit_price = _budget_line_pricing(item)
            unit_price = str(budget_unit_price) if budget_unit_price is not None else None
            if budget_unit_price is not None:
                try:
                    total_estimated += float(budget_unit_price) * budget_qty
                except (TypeError, ValueError):
                    pass
            items_payload.append(
                {
                    "item_id": str(item.id),
                    "treatment_id": str(treatment.id),
                    "catalog_item_id": (
                        str(treatment.catalog_item_id) if treatment.catalog_item_id else None
                    ),
                    "tooth_number": primary_tooth,
                    "surfaces": primary_surfaces,
                    "quantity": budget_qty,
                    "unit_price": unit_price,
                }
            )
        patient_full_name = None
        if patient is not None:
            parts = [patient.first_name, patient.last_name]
            patient_full_name = " ".join(p for p in parts if p) or None
        return {
            "plan_id": str(plan.id),
            "plan_number": plan.plan_number,
            "clinic_id": str(plan.clinic_id),
            "patient_id": str(plan.patient_id),
            "patient_full_name": patient_full_name,
            "items": items_payload,
            "total_estimated": str(total_estimated),
        }

    @staticmethod
    async def confirm(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID,
    ) -> TreatmentPlan:
        """Doctor confirmation: ``draft`` → ``pending``.

        Side effects:

        - Sets ``confirmed_at`` and increments the workflow timestamp.
        - Calls ``BudgetService.create_from_plan`` to provision a draft
          budget reusing the plan items as a snapshot. Atomicity is
          guaranteed: if budget creation fails, the whole transaction
          rolls back. ``treatment_plan`` declares ``budget`` in its
          ``manifest.depends`` so the direct call respects the module
          contract.
        - Publishes ``treatment_plan.confirmed`` with a snapshot
          payload so subscribers (patient_timeline, future hooks) do
          not need to import treatment_plan models.
        """
        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan:
            raise ValueError("Plan not found")

        if plan.status != "draft":
            raise ValueError(f"Cannot confirm plan in status '{plan.status}'")
        if not plan.items:
            raise ValueError("Cannot confirm plan without treatments")

        # Atomic transition.
        plan.status = "pending"
        plan.confirmed_at = datetime.now(UTC)

        # Resolve patient for the snapshot. The relationship is OK to
        # use — patients is in our depends.
        patient = await db.get(Patient, plan.patient_id)
        snapshot = TreatmentPlanService._build_plan_snapshot(plan, patient)
        snapshot["confirmed_at"] = plan.confirmed_at.isoformat()
        snapshot["confirmed_by_user_id"] = str(user_id)

        # Create the draft budget alongside the transition. budget is in
        # treatment_plan.manifest.depends so the direct service call is
        # allowed (see treatment_plan/CLAUDE.md "Plan→budget direct
        # call carve-out"). Budget creation is idempotent: if a budget
        # already exists for the plan, BudgetService skips creation.
        from app.modules.budget.service import BudgetService

        budget = await BudgetService.create_from_plan_snapshot(
            db,
            clinic_id=clinic_id,
            user_id=user_id,
            snapshot=snapshot,
        )
        # Relink whenever the returned budget differs: a reactivated or
        # renegotiated plan still points at its terminal (rejected/
        # cancelled/expired) budget, and the fresh draft must take over
        # (issue #162). Single-row repoint — no unique-index conflict.
        if budget is not None and plan.budget_id != budget.id:
            plan.budget_id = budget.id

        await db.flush()

        await event_bus.publish(EventType.TREATMENT_PLAN_CONFIRMED, snapshot)
        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": "draft",
                "new_status": "pending",
                "clinic_id": str(clinic_id),
            },
        )
        return plan

    @staticmethod
    async def reopen(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID,
    ) -> TreatmentPlan:
        """Reopen a confirmed plan back to ``draft``.

        Cancels the linked budget if there is one (so reception can
        edit items again). The companion budget event is published by
        ``BudgetWorkflowService.cancel_budget``.
        """
        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan:
            raise ValueError("Plan not found")
        if plan.status != "pending":
            raise ValueError(f"Cannot reopen plan in status '{plan.status}'")

        # Cancel linked budget if one exists. The plan ↔ budget unlock
        # is the established carve-out (treatment_plan depends on
        # budget) — see ADR 0003. Guarded by can_transition so a
        # terminal budget (expired/rejected/cancelled) is left alone
        # instead of raising. publish_event=False: we own the plan
        # transition here — an echoed budget.cancelled would try to
        # write the plan row this transaction holds locked.
        if plan.budget_id and plan.budget is not None:
            from app.modules.budget.workflow import BudgetWorkflowService

            if BudgetWorkflowService.can_transition(plan.budget.status, "cancelled"):
                await BudgetWorkflowService.cancel_budget(
                    db,
                    plan.budget,
                    user_id,
                    reason="Plan reopened for editing",
                    publish_event=False,
                )

        plan.status = "draft"
        plan.confirmed_at = None
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": "pending",
                "new_status": "draft",
                "clinic_id": str(clinic_id),
            },
        )
        return plan

    @staticmethod
    async def reopen_from_budget(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
    ) -> TreatmentPlan | None:
        """``pending`` → ``draft`` triggered by a budget-side event
        (``budget.cancelled`` / ``budget.renegotiated``).

        Unlike ``reopen()``, this never touches the budget — the
        publisher already terminalized it, and writing the budget row
        here would block on the publisher's open transaction (the bus
        awaits handlers inline, pre-commit). Idempotent: any status
        other than ``pending`` is a warn + no-op.
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None
        if plan.status != "pending":
            logger.warning(
                "Ignoring budget-side reopen for plan %s in status '%s'",
                plan_id,
                plan.status,
            )
            return plan

        plan.status = "draft"
        plan.confirmed_at = None
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": "pending",
                "new_status": "draft",
                "clinic_id": str(clinic_id),
            },
        )
        return plan

    @staticmethod
    async def close(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID,
        closure_reason: str,
        closure_note: str | None = None,
    ) -> TreatmentPlan:
        """Move the plan to terminal ``closed`` state.

        Allowed from ``draft``, ``pending`` or ``active``. The reason
        must be one of the catalogue keys in ``VALID_CLOSURE_REASONS``
        — free-text detail belongs in ``closure_note``.
        """
        if closure_reason not in VALID_CLOSURE_REASONS:
            raise ValueError(f"Unknown closure_reason '{closure_reason}'")

        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan:
            raise ValueError("Plan not found")
        if "closed" not in VALID_PLAN_TRANSITIONS.get(plan.status, set()):
            raise ValueError(f"Cannot close plan in status '{plan.status}'")

        # Withdraw a quote that is still open (draft/sent) so the patient
        # can no longer sign it for a plan the clinic closed (#1333). Same
        # carve-out and publish_event=False as reopen(). Accepted quotes
        # are left alone.
        if plan.budget_id and plan.budget is not None and plan.budget.status in {"draft", "sent"}:
            from app.modules.budget.workflow import BudgetWorkflowService

            await BudgetWorkflowService.cancel_budget(
                db,
                plan.budget,
                user_id,
                reason="Plan closed",
                publish_event=False,
            )

        previous_status = plan.status
        plan.status = "closed"
        plan.closure_reason = closure_reason
        plan.closure_note = closure_note
        plan.closed_at = datetime.now(UTC)

        # Drop the plan's hold on its planned Treatments.
        await TreatmentPlanService._cleanup_orphan_planned_treatments(db, clinic_id, plan, user_id)
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_CLOSED,
            {
                "plan_id": str(plan.id),
                "clinic_id": str(clinic_id),
                "patient_id": str(plan.patient_id),
                "closure_reason": closure_reason,
                "closure_note": closure_note,
                "closed_at": plan.closed_at.isoformat(),
                "closed_by_user_id": str(user_id),
                "previous_status": previous_status,
            },
        )
        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": previous_status,
                "new_status": "closed",
                "clinic_id": str(clinic_id),
            },
        )
        return plan

    @staticmethod
    async def reactivate(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        user_id: UUID,
    ) -> TreatmentPlan:
        """Revive a closed plan back to ``draft`` for a new cycle."""
        plan = await TreatmentPlanService._get_locked(db, clinic_id, plan_id)
        if not plan:
            raise ValueError("Plan not found")
        if plan.status != "closed":
            raise ValueError(f"Cannot reactivate plan in status '{plan.status}'")

        await TreatmentPlanService._restore_removed_by_closing(db, clinic_id, plan)
        previous_reason = plan.closure_reason
        plan.status = "draft"
        plan.closure_reason = None
        plan.closure_note = None
        plan.closed_at = None
        plan.confirmed_at = None
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_REACTIVATED,
            {
                "plan_id": str(plan.id),
                "clinic_id": str(clinic_id),
                "patient_id": str(plan.patient_id),
                "previous_closure_reason": previous_reason,
                "reactivated_at": datetime.now(UTC).isoformat(),
                "reactivated_by_user_id": str(user_id),
            },
        )
        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": "closed",
                "new_status": "draft",
                "clinic_id": str(clinic_id),
            },
        )
        return plan

    @staticmethod
    def _reprice_sessions(plan: TreatmentPlan, line_amounts: dict[UUID, Decimal]) -> None:
        """Rescale pending session amounts to what the accepted budget says.

        ``line_amounts`` maps ``treatment_id`` → ex-tax net line amount
        (after line + prorated global discount, from the ``budget.accepted``
        payload). Completed sessions keep their amount (payments already
        booked it) and cancelled ones are inert; the pending remainder is
        distributed proportionally, last pending session absorbing cent
        drift — same pattern as ``snapshot_sessions_from_catalog``.
        """
        for item in plan.items:
            target = line_amounts.get(item.treatment_id)
            if target is None:
                continue
            pending = [s for s in item.sessions if s.status == "pending"]
            if not pending:
                continue
            booked = sum(
                (Decimal(str(s.amount)) for s in item.sessions if s.status == "completed"),
                Decimal("0"),
            )
            remaining = max(target - booked, Decimal("0"))
            current = [Decimal(str(s.amount)) for s in pending]
            current_total = sum(current, Decimal("0"))
            if current_total > 0:
                scaled = [
                    (a * remaining / current_total).quantize(Decimal("0.01")) for a in current
                ]
            else:
                even = (remaining / len(pending)).quantize(Decimal("0.01"))
                scaled = [even] * len(pending)
            scaled[-1] = scaled[-1] + (remaining - sum(scaled, Decimal("0")))
            for session, amount in zip(pending, scaled, strict=True):
                session.amount = amount

    @staticmethod
    async def accept_from_budget(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        line_amounts: dict[UUID, Decimal] | None = None,
    ) -> TreatmentPlan | None:
        """``pending`` → ``active`` triggered by ``budget.accepted``.

        Also revives a plan closed as ``rejected_by_patient`` — the
        renegotiation flow: the patient rejected V1 (closing the plan),
        reception resent a new version, and the patient accepted it
        (issue #162). Plans closed for any other reason stay closed —
        the clinic ended those on purpose.

        On either transition the pending sessions are repriced from
        ``line_amounts`` (see ``_reprice_sessions``) so the earned ledger
        books the discounted price the patient signed, not the catalog one.
        After that the plan goes through ``_check_and_complete_plan``: items
        performed before the acceptance leave nothing to do, so the plan
        completes right away (#1335).

        An already active plan stays active, but its pending sessions are
        still repriced: the plan's accepted quote was cancelled and a
        regenerated one accepted (#1337). Idempotent: repricing the same
        quote again yields the same amounts.
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None
        if plan.status == "active":
            TreatmentPlanService._reprice_sessions(plan, line_amounts or {})
            await db.flush()
            return plan

        if plan.status == "closed" and plan.closure_reason == "rejected_by_patient":
            await TreatmentPlanService._restore_removed_by_closing(db, clinic_id, plan)
            previous_reason = plan.closure_reason
            plan.status = "active"
            plan.closure_reason = None
            plan.closure_note = None
            plan.closed_at = None
            # confirmed_at is intentionally KEPT: the doctor's original
            # confirmation still stands — the plan skips draft/pending.
            # reactivate() clears it only because that path returns to
            # draft and demands a re-confirmation.
            TreatmentPlanService._reprice_sessions(plan, line_amounts or {})
            await db.flush()

            await event_bus.publish(
                EventType.TREATMENT_PLAN_REACTIVATED,
                {
                    "plan_id": str(plan.id),
                    "clinic_id": str(clinic_id),
                    "patient_id": str(plan.patient_id),
                    "previous_closure_reason": previous_reason,
                    "reactivated_at": datetime.now(UTC).isoformat(),
                    "reactivated_by_user_id": None,  # patient acceptance, not staff
                },
            )
            await event_bus.publish(
                EventType.TREATMENT_PLAN_STATUS_CHANGED,
                {
                    "plan_id": str(plan.id),
                    "old_status": "closed",
                    "new_status": "active",
                    "clinic_id": str(clinic_id),
                },
            )
            # Items performed before the acceptance (#1335).
            await TreatmentPlanService._check_and_complete_plan(db, clinic_id, plan.id)
            return plan

        if plan.status != "pending":
            logger.warning(
                "Ignoring budget.accepted for plan %s in status '%s'",
                plan_id,
                plan.status,
            )
            return plan

        plan.status = "active"
        TreatmentPlanService._reprice_sessions(plan, line_amounts or {})
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": "pending",
                "new_status": "active",
                "clinic_id": str(clinic_id),
            },
        )
        # Items may have been performed while the quote was pending (the
        # odontogram/appointment paths are ungated); with nothing left the
        # plan completes now, as no later item completion will check (#1335).
        await TreatmentPlanService._check_and_complete_plan(db, clinic_id, plan.id)
        return plan

    @staticmethod
    async def reject_from_budget(
        db: AsyncSession,
        clinic_id: UUID,
        plan_id: UUID,
        rejection_note: str | None = None,
    ) -> TreatmentPlan | None:
        """Close the plan in response to ``budget.rejected``.

        Sets ``closure_reason='rejected_by_patient'``. Idempotent: if
        the plan is already closed or beyond pending, no-op.
        """
        plan = await TreatmentPlanService.get(db, clinic_id, plan_id)
        if not plan:
            return None
        if plan.status == "closed":
            return plan
        if plan.status != "pending":
            logger.warning(
                "Ignoring budget.rejected for plan %s in status '%s'",
                plan_id,
                plan.status,
            )
            return plan

        previous_status = plan.status
        plan.status = "closed"
        plan.closure_reason = "rejected_by_patient"
        plan.closure_note = rejection_note
        plan.closed_at = datetime.now(UTC)
        await db.flush()

        await event_bus.publish(
            EventType.TREATMENT_PLAN_CLOSED,
            {
                "plan_id": str(plan.id),
                "clinic_id": str(clinic_id),
                "patient_id": str(plan.patient_id),
                "closure_reason": "rejected_by_patient",
                "closure_note": rejection_note,
                "closed_at": plan.closed_at.isoformat(),
                "closed_by_user_id": None,
                "previous_status": previous_status,
            },
        )
        await event_bus.publish(
            EventType.TREATMENT_PLAN_STATUS_CHANGED,
            {
                "plan_id": str(plan.id),
                "old_status": previous_status,
                "new_status": "closed",
                "clinic_id": str(clinic_id),
            },
        )
        return plan
