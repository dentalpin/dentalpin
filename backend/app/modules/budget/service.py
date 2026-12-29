"""Budget module service layer - business logic."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.auth.models import ClinicMembership
from app.core.list_query import parse_sort
from app.core.text_search import fold_contains
from app.core.utils.clinic_settings import read_budget_days_setting
from app.core.utils.dates import clinic_day_range, clinic_today_for, clinic_zone_for
from app.modules.catalog.models import TreatmentCatalogItem, VatType

from .models import Budget, BudgetHistory, BudgetItem
from .pricing import allocate_global_discount, check_percentage_cap, net_line_total
from .schemas import TreatmentPlanBrief


class PlanOwnsLinesError(ValueError):
    """The quote is linked to a treatment plan; its lines are managed there (issue #176)."""


class BudgetNotDeletableError(ValueError):
    """Only an unlinked draft can be deleted; anything else is cancelled instead."""


async def lookup_linked_plan(
    db: AsyncSession, clinic_id: UUID, budget_id: UUID
) -> TreatmentPlanBrief | None:
    """Reverse-lookup the treatment plan that references a budget.

    Raw SQL on purpose: ``treatment_plans`` belongs to the treatment_plan
    module, which is not in budget's ``depends`` (ADR 0003). Deliberately
    does NOT walk the ``parent_budget_id`` chain — a stale old version must
    resolve to no plan once the link moved on.
    """
    row = (
        await db.execute(
            text(
                "SELECT id, plan_number, title, status FROM treatment_plans "
                "WHERE budget_id = :bid AND clinic_id = :cid AND deleted_at IS NULL "
                "LIMIT 1"
            ),
            {"bid": budget_id, "cid": clinic_id},
        )
    ).first()
    return TreatmentPlanBrief.model_validate(row) if row else None


# Public sort field → SQL column. ``payment_status`` is intentionally
# absent — that sort would require joining payments which violates
# budget's depends list. The frontend handles it in two steps when
# active.
_SORT_ALLOW = {
    "created_at": Budget.created_at,
    "valid_until": Budget.valid_until,
    "total": Budget.total,
    "status": Budget.status,
    "budget_number": Budget.budget_number,
}
_SORT_DEFAULT = "created_at:desc"


def _serialize_for_json(data: dict | None) -> dict | None:
    """Serialize dict values for JSON storage (handle date, datetime, Decimal, UUID)."""
    if data is None:
        return None

    result = {}
    for key, value in data.items():
        if isinstance(value, (date, datetime)):
            result[key] = value.isoformat()
        elif isinstance(value, Decimal):
            result[key] = str(value)
        elif isinstance(value, UUID):
            result[key] = str(value)
        elif value is None:
            result[key] = None
        else:
            result[key] = value
    return result


class BudgetNumberService:
    """Service for generating budget numbers."""

    @staticmethod
    async def generate_number(
        db: AsyncSession,
        clinic_id: UUID,
        prefix: str = "PRES",
    ) -> str:
        """Generate the next budget number for a clinic.

        Format: {PREFIX}-{YEAR}-{SEQUENCE:04d}
        Example: PRES-2024-0001
        """
        current_year = (await clinic_today_for(db, clinic_id)).year
        year_prefix = f"{prefix}-{current_year}-"

        # Serialise allocation per clinic until this transaction ends, so the
        # next allocation reads the number this one commits (#770). Without
        # it two concurrent creates read the same max and the second insert
        # hits uq_budget_clinic_number_version.
        await db.execute(
            select(
                func.pg_advisory_xact_lock(func.hashtextextended(f"budget_number:{clinic_id}", 0))
            )
        )

        # Find the highest number for this year
        result = await db.execute(
            select(func.max(Budget.budget_number)).where(
                Budget.clinic_id == clinic_id,
                Budget.budget_number.like(f"{year_prefix}%"),
            )
        )
        max_number = result.scalar_one_or_none()

        if max_number:
            # Extract sequence and increment
            try:
                sequence = int(max_number.split("-")[-1]) + 1
            except ValueError:
                sequence = 1
        else:
            sequence = 1

        return f"{year_prefix}{sequence:04d}"


# BudgetItem columns that may be cleared with an explicit ``null`` on update.
_CLEARABLE_ITEM_FIELDS = frozenset(
    {"discount_type", "discount_value", "tooth_number", "surfaces", "notes"}
)


class BudgetItemService:
    """Service for budget item operations."""

    @staticmethod
    async def create_item(
        db: AsyncSession,
        clinic_id: UUID,
        budget_id: UUID,
        data: dict,
    ) -> BudgetItem:
        """Create a budget item with price snapshot."""
        # Get catalog item for price snapshot
        catalog_item = await db.get(TreatmentCatalogItem, data["catalog_item_id"])
        if not catalog_item or catalog_item.clinic_id != clinic_id:
            raise ValueError("Invalid catalog item")

        # Snapshot the unit price if not provided
        unit_price = data.get("unit_price")
        if unit_price is None:
            unit_price = catalog_item.default_price or Decimal("0.00")

        # Get VAT info from catalog item
        vat_type_id = None
        vat_rate = 0.0
        if catalog_item.vat_type_id:
            vat_type = await db.get(VatType, catalog_item.vat_type_id)
            if vat_type:
                vat_type_id = vat_type.id
                vat_rate = vat_type.rate

        # Create item
        item = BudgetItem(
            clinic_id=clinic_id,
            budget_id=budget_id,
            catalog_item_id=data["catalog_item_id"],
            unit_price=unit_price,
            quantity=data.get("quantity", 1),
            discount_type=data.get("discount_type"),
            discount_value=data.get("discount_value"),
            vat_type_id=vat_type_id,
            vat_rate=vat_rate,
            tooth_number=data.get("tooth_number"),
            surfaces=data.get("surfaces"),
            treatment_id=data.get("treatment_id"),
            display_order=data.get("display_order", 0),
            notes=data.get("notes"),
        )

        # Calculate line totals
        BudgetItemService._calculate_line_totals(item)

        db.add(item)
        await db.flush()

        # Refresh with relationships for response
        await db.refresh(item, ["catalog_item", "vat_type"])

        return item

    @staticmethod
    async def update_item(
        db: AsyncSession,
        item: BudgetItem,
        data: dict,
    ) -> BudgetItem:
        """Update a budget item.

        ``data`` comes from ``model_dump(exclude_unset=True)``: a key present
        with ``None`` is an explicit clear. Honoured only for nullable
        columns — ``None`` on a NOT NULL field (quantity, unit_price,
        display_order) is ignored rather than turned into a DB error.

        The schema caps a percentage sent together with its type; a partial
        update that sends only one of the two is checked here against the
        stored other half, before anything is written (#1241). An update
        that leaves the discount alone is not checked, so a row stored
        above 100 before the cap stays editable.
        """
        if "discount_type" in data or "discount_value" in data:
            check_percentage_cap(
                data.get("discount_type", item.discount_type),
                data.get("discount_value", item.discount_value),
            )
        for key, value in data.items():
            if not hasattr(item, key):
                continue
            if value is None and key not in _CLEARABLE_ITEM_FIELDS:
                continue
            setattr(item, key, value)

        # Recalculate line totals
        BudgetItemService._calculate_line_totals(item)

        await db.flush()

        # Refresh with relationships for response
        await db.refresh(item, ["catalog_item", "vat_type"])

        return item

    @staticmethod
    async def delete_item(
        db: AsyncSession,
        item: BudgetItem,
    ) -> None:
        """Delete a budget item."""
        await db.delete(item)
        await db.flush()

    @staticmethod
    def _calculate_line_totals(item: BudgetItem) -> None:
        """Calculate line totals for an item."""
        # Line subtotal = unit_price * quantity
        item.line_subtotal = item.unit_price * item.quantity

        # Apply line discount
        item.line_discount = Decimal("0.00")
        if item.discount_value and item.discount_type:
            if item.discount_type == "percentage":
                item.line_discount = item.line_subtotal * (item.discount_value / Decimal("100"))
            else:  # absolute
                item.line_discount = min(item.discount_value, item.line_subtotal)

        # Taxable amount after discount
        taxable = item.line_subtotal - item.line_discount

        # Calculate tax
        item.line_tax = taxable * Decimal(str(item.vat_rate / 100))

        # Line total
        item.line_total = taxable + item.line_tax


async def _validate_professional_in_clinic(
    db: AsyncSession, clinic_id: UUID, user_id: UUID
) -> None:
    """Confirm ``user_id`` is a professional member of ``clinic_id``.

    A budget's ``assigned_professional_id`` is a plain FK to ``users``,
    so without this check any user id the caller can name is accepted:
    an unknown one fails as an IntegrityError (a 500), and one belonging
    to **another clinic** is stored and then rendered back with that
    user's name.

    Deliberately the same shape as
    ``treatment_plan.service._validate_professional_in_clinic``, whose
    docstring already names the threat ("avoid leaking users across
    tenants"); ``agenda`` checks the same thing inline. Raises
    ``ValueError`` so the routers map it to 400, which is what they
    already do for the other validation errors here.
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


# Budget columns that may be cleared with an explicit ``null`` on update.
_CLEARABLE_BUDGET_FIELDS = frozenset(
    {
        "valid_until",
        "assigned_professional_id",
        "global_discount_type",
        "global_discount_value",
        "internal_notes",
        "patient_notes",
    }
)


class BudgetService:
    """Service for budget operations."""

    @staticmethod
    async def list_budgets(
        db: AsyncSession,
        clinic_id: UUID,
        page: int = 1,
        page_size: int = 20,
        patient_id: UUID | None = None,
        status: list[str] | None = None,
        created_by: UUID | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        expired: bool | None = None,
        search: str | None = None,
        *,
        budget_ids: list[UUID] | None = None,
        assigned_professional_id: UUID | None = None,
        valid_until_before: date | None = None,
        valid_until_after: date | None = None,
        sort: str | None = None,
    ) -> tuple[list[Budget], int]:
        """List budgets with filtering and pagination.

        ``budget_ids`` is the cross-module intersection vector (e.g. the
        payments module returns the budget ids matching a payment-status
        filter; we intersect here). Empty list short-circuits to zero.
        """
        page_size = min(max(page_size, 1), 100)
        offset = (page - 1) * page_size

        # Empty intersection set → no rows.
        if budget_ids is not None and not budget_ids:
            return [], 0

        conditions = await BudgetService.list_filter_conditions(
            db,
            clinic_id,
            patient_id=patient_id,
            status=status,
            created_by=created_by,
            assigned_professional_id=assigned_professional_id,
            date_from=date_from,
            date_to=date_to,
            expired=expired,
            search=search,
            valid_until_before=valid_until_before,
            valid_until_after=valid_until_after,
        )

        if budget_ids:
            conditions.append(Budget.id.in_(budget_ids))

        total = (await db.execute(select(func.count(Budget.id)).where(*conditions))).scalar() or 0

        query = (
            select(Budget)
            .where(*conditions)
            .options(
                joinedload(Budget.patient),
                joinedload(Budget.creator),
                joinedload(Budget.assigned_professional),
            )
            .order_by(parse_sort(sort, _SORT_ALLOW, _SORT_DEFAULT), Budget.id)
            .offset(offset)
            .limit(page_size)
        )

        result = await db.execute(query)
        budgets = result.unique().scalars().all()

        return list(budgets), total

    @staticmethod
    async def list_filter_conditions(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        patient_id: UUID | None = None,
        status: list[str] | None = None,
        created_by: UUID | None = None,
        assigned_professional_id: UUID | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        expired: bool | None = None,
        search: str | None = None,
        valid_until_before: date | None = None,
        valid_until_after: date | None = None,
    ) -> list[ColumnElement[bool]]:
        """WHERE conditions for the budget list's own filters.

        The one definition of those filters: ``list_budgets`` uses it, and
        so does payments' ``budget_ids_by_payment_status``, which must
        apply them before its id cap rather than leave them to the
        intersection afterwards (#1542).
        """
        conditions = [
            Budget.clinic_id == clinic_id,
            Budget.deleted_at.is_(None),
        ]

        if patient_id:
            conditions.append(Budget.patient_id == patient_id)

        if status:
            conditions.append(Budget.status.in_(status))

        if created_by:
            conditions.append(Budget.created_by == created_by)

        if assigned_professional_id:
            conditions.append(Budget.assigned_professional_id == assigned_professional_id)

        if date_from or date_to:
            # ``created_at`` is an instant: cut it on the clinic's days (#918).
            zone = await clinic_zone_for(db, clinic_id)
            if date_from:
                start, _ = clinic_day_range(zone, date_from, date_from)
                conditions.append(Budget.created_at >= start)
            if date_to:
                _, end = clinic_day_range(zone, date_to, date_to)
                conditions.append(Budget.created_at < end)

        if valid_until_before:
            conditions.append(Budget.valid_until <= valid_until_before)

        if valid_until_after:
            conditions.append(Budget.valid_until >= valid_until_after)

        if expired is not None:
            today = await clinic_today_for(db, clinic_id)
            if expired:
                conditions.append(Budget.valid_until.isnot(None))
                conditions.append(Budget.valid_until < today)
            else:
                conditions.append(
                    or_(
                        Budget.valid_until.is_(None),
                        Budget.valid_until >= today,
                    )
                )

        if search:
            from app.modules.patients.models import Patient

            # Every term must match one field, as in the patient search, so
            # "First Last" and "Last First" both find the patient (#1372).
            for term in search.split():
                conditions.append(
                    or_(
                        Budget.budget_number.icontains(term, autoescape=True),
                        Budget.patient_id.in_(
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

        return conditions

    @staticmethod
    async def get_budget(
        db: AsyncSession,
        clinic_id: UUID,
        budget_id: UUID,
        include_items: bool = True,
    ) -> Budget | None:
        """Get a budget by ID with related data."""
        query = (
            select(Budget)
            .where(
                Budget.id == budget_id,
                Budget.clinic_id == clinic_id,
                Budget.deleted_at.is_(None),
            )
            .options(
                joinedload(Budget.patient),
                joinedload(Budget.creator),
                joinedload(Budget.assigned_professional),
            )
        )

        if include_items:
            query = query.options(
                joinedload(Budget.items).joinedload(BudgetItem.catalog_item),
                joinedload(Budget.items).joinedload(BudgetItem.vat_type),
                joinedload(Budget.signatures),
            )

        result = await db.execute(query)
        return result.unique().scalar_one_or_none()

    @staticmethod
    async def create_budget(
        db: AsyncSession,
        clinic_id: UUID,
        created_by: UUID,
        data: dict,
    ) -> Budget:
        """Create a new budget.

        Callers may pre-set ``data['budget_number']`` to override the
        auto-generated sequence — used by the migration importer so
        historic Gesdén presupuestos keep their original year+number
        instead of getting renumbered into the current year.
        """
        # Allow caller to pre-set the budget_number (migration import).
        # When absent or None, fall through to the regular generator.
        override = data.pop("budget_number", None)
        budget_number = override or await BudgetNumberService.generate_number(db, clinic_id)

        # Extract items data
        items_data = data.pop("items", [])

        # An omitted start of validity is the clinic's today, not the server's.
        if data.get("valid_from") is None:
            data["valid_from"] = await clinic_today_for(db, clinic_id)

        # Reject a professional who is not a member of this clinic before
        # the FK gets a chance to decide (#tenancy).
        if data.get("assigned_professional_id"):
            await _validate_professional_in_clinic(db, clinic_id, data["assigned_professional_id"])

        # Create budget
        budget = Budget(
            clinic_id=clinic_id,
            budget_number=budget_number,
            created_by=created_by,
            **data,
        )
        db.add(budget)
        await db.flush()

        # Create items
        for item_data in items_data:
            await BudgetItemService.create_item(db, clinic_id, budget.id, item_data)

        # Calculate totals
        await BudgetService._recalculate_totals(db, budget)

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=clinic_id,
            budget_id=budget.id,
            action="created",
            changed_by=created_by,
            new_state={"status": "draft", "total": str(budget.total)},
        )

        return budget

    @staticmethod
    async def get_by_public_token(
        db: AsyncSession,
        token: UUID,
    ) -> Budget | None:
        """Fetch a budget by its ``public_token`` (no clinic scope, since
        the token itself is the access factor — see ADR 0006). Returns
        ``None`` if missing or soft-deleted."""
        result = await db.execute(
            select(Budget).where(
                Budget.public_token == token,
                Budget.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create_from_plan_snapshot(
        db: AsyncSession,
        clinic_id: UUID,
        user_id: UUID,
        snapshot: dict,
    ) -> Budget | None:
        """Create the draft budget that mirrors a confirmed treatment plan.

        Called synchronously from ``TreatmentPlanService.confirm`` to
        guarantee atomicity. Idempotent: if a non-terminal budget
        already exists for the plan (looked up by ``plan_id`` in the
        snapshot), returns it so the caller can keep/relink to it. A
        terminal budget (cancelled/rejected/expired) is dead paper —
        re-confirming the plan must produce a fresh quote (issue #162).

        Snapshot shape: see
        ``TreatmentPlanService._build_plan_snapshot``.
        """
        from sqlalchemy import text

        from .workflow import (
            DEFAULT_BUDGET_VALIDITY_DAYS,
            BudgetWorkflowService,
            _resolve_clinic_settings,
        )

        plan_id_raw = snapshot.get("plan_id")
        patient_id_raw = snapshot.get("patient_id")
        plan_number = snapshot.get("plan_number")
        if not plan_id_raw or not patient_id_raw:
            return None

        # Idempotency: check whether a non-terminal budget already
        # exists for this plan. We reverse-lookup via the
        # treatment_plans table to keep the dependency one-way.
        existing_row = (
            await db.execute(
                text(
                    "SELECT b.id FROM budgets b "
                    "JOIN treatment_plans tp ON tp.budget_id = b.id "
                    "WHERE tp.id = :plan_id "
                    "  AND tp.clinic_id = :clinic_id "
                    "  AND b.status NOT IN ('cancelled', 'rejected', 'expired') "
                    "  AND b.deleted_at IS NULL "
                    "LIMIT 1"
                ),
                {"plan_id": plan_id_raw, "clinic_id": clinic_id},
            )
        ).first()
        if existing_row is not None:
            existing = await db.get(Budget, existing_row.id)
            return existing

        clinic_settings = await _resolve_clinic_settings(db, clinic_id)
        validity_days = read_budget_days_setting(
            clinic_settings, "budget_expiry_days", DEFAULT_BUDGET_VALIDITY_DAYS
        )
        today = await clinic_today_for(db, clinic_id)

        budget_number = await BudgetNumberService.generate_number(db, clinic_id)
        public_auth_method = await BudgetWorkflowService.resolve_public_auth_method(
            db,
            clinic_id=clinic_id,
            patient_id=UUID(patient_id_raw),
            clinic_settings=clinic_settings,
        )

        budget = Budget(
            clinic_id=clinic_id,
            patient_id=UUID(patient_id_raw),
            budget_number=budget_number,
            version=1,
            status="draft",
            valid_from=today,
            valid_until=today + timedelta(days=validity_days),
            created_by=user_id,
            plan_number_snapshot=plan_number,
            plan_status_snapshot="pending",
            public_auth_method=public_auth_method,
        )
        db.add(budget)
        await db.flush()

        for item_snapshot in snapshot.get("items") or []:
            catalog_item_id_raw = item_snapshot.get("catalog_item_id")
            treatment_id_raw = item_snapshot.get("treatment_id")
            if not catalog_item_id_raw or not treatment_id_raw:
                continue
            unit_price_raw = item_snapshot.get("unit_price")
            quantity = int(item_snapshot.get("quantity") or 1)
            await BudgetItemService.create_item(
                db,
                clinic_id,
                budget.id,
                {
                    "catalog_item_id": UUID(catalog_item_id_raw),
                    "quantity": quantity,
                    "treatment_id": UUID(treatment_id_raw),
                    "tooth_number": item_snapshot.get("tooth_number"),
                    "surfaces": item_snapshot.get("surfaces"),
                    "unit_price": (Decimal(unit_price_raw) if unit_price_raw is not None else None),
                },
            )

        await BudgetService._recalculate_totals(db, budget)

        await BudgetHistoryService.add_entry(
            db,
            clinic_id=clinic_id,
            budget_id=budget.id,
            action="created",
            changed_by=user_id,
            new_state={
                "status": "draft",
                "from_plan_id": plan_id_raw,
                "from_plan_number": plan_number,
            },
            notes="Auto-created from confirmed treatment plan",
        )
        await db.flush()
        return budget

    @staticmethod
    async def update_budget(
        db: AsyncSession,
        budget: Budget,
        data: dict,
        updated_by: UUID,
    ) -> Budget:
        """Update a budget (only allowed in draft status)."""
        if budget.status != "draft":
            raise ValueError("Only draft budgets can be edited")

        # Same partial-update gap as ``BudgetItemService.update_item`` (#1241);
        # only when the request touches the global discount.
        if "global_discount_type" in data or "global_discount_value" in data:
            check_percentage_cap(
                data.get("global_discount_type", budget.global_discount_type),
                data.get("global_discount_value", budget.global_discount_value),
            )

        # Store previous state for history
        previous_state = {
            "valid_from": str(budget.valid_from) if budget.valid_from else None,
            "valid_until": str(budget.valid_until) if budget.valid_until else None,
            "global_discount_type": budget.global_discount_type,
            "global_discount_value": str(budget.global_discount_value)
            if budget.global_discount_value
            else None,
        }

        # Update fields
        new_professional = data.get("assigned_professional_id")
        if new_professional:
            await _validate_professional_in_clinic(db, budget.clinic_id, new_professional)

        for key, value in data.items():
            # None means "not sent" except on the nullable columns, where an
            # explicit null clears the value -- removing a discount, an
            # expiry date or a note must actually remove it (#743).
            if (value is not None or key in _CLEARABLE_BUDGET_FIELDS) and hasattr(budget, key):
                setattr(budget, key, value)

        # The caller reloads the budget to build the response, but this
        # instance is already in the identity map with
        # ``assigned_professional`` loaded from before the change, so the
        # reload returned the stale value (null, or the previous doctor)
        # while the id field showed the new one. Expire it so the reload
        # actually fetches the newly-assigned professional.
        if new_professional:
            db.expire(budget, ["assigned_professional"])

        # Recalculate totals (in case discount changed)
        await BudgetService._recalculate_totals(db, budget)

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="updated",
            changed_by=updated_by,
            previous_state=previous_state,
            new_state=data,
        )

        await db.flush()
        return budget

    @staticmethod
    async def delete_budget(
        db: AsyncSession,
        budget: Budget,
        deleted_by: UUID,
    ) -> None:
        """Soft delete a draft budget.

        A quote that left draft is paper the patient has seen or signed, and
        a plan-linked one is the plan's quote: deleting either hid it while
        the plan kept pointing at it — locked by an accepted quote nobody
        could open. Those are cancelled instead.
        """
        if budget.status != "draft":
            raise BudgetNotDeletableError(
                f"Only draft budgets can be deleted; this one is '{budget.status}'"
            )
        plan = await lookup_linked_plan(db, budget.clinic_id, budget.id)
        if plan is not None:
            raise BudgetNotDeletableError(
                f"This quote belongs to plan {plan.plan_number}; reopen the plan instead"
            )

        # Reject deleting a quote that already has payments or live invoices linked
        # (raw SQL keeps budget decoupled from payments/billing; same pattern as lookup_linked_plan).
        has_payment_alloc = (
            await db.execute(
                text(
                    "SELECT 1 FROM payment_allocations "
                    "WHERE clinic_id = :c AND target_type = 'budget' AND budget_id = :b LIMIT 1"
                ),
                {"c": budget.clinic_id, "b": budget.id},
            )
        ).first()
        if has_payment_alloc is not None:
            raise BudgetNotDeletableError(
                "This quote has recorded payments and cannot be deleted; cancel it instead"
            )

        has_invoice = (
            await db.execute(
                text(
                    "SELECT 1 FROM invoices "
                    "WHERE clinic_id = :c AND budget_id = :b AND deleted_at IS NULL LIMIT 1"
                ),
                {"c": budget.clinic_id, "b": budget.id},
            )
        ).first()
        if has_invoice is not None:
            raise BudgetNotDeletableError(
                "This quote has linked invoices and cannot be deleted; cancel it instead"
            )

        budget.deleted_at = datetime.now(UTC)

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="deleted",
            changed_by=deleted_by,
        )

        await db.flush()

    @staticmethod
    async def _ensure_lines_not_owned_by_plan(db: AsyncSession, budget: Budget) -> None:
        """Staff can't add/remove lines on a plan-linked quote — the plan is the
        source of truth and mirrors its items here (issue #176). The mirror
        itself goes through ``BudgetItemService`` directly, so it is unaffected.
        """
        plan = await lookup_linked_plan(db, budget.clinic_id, budget.id)
        if plan is not None:
            raise PlanOwnsLinesError(
                f"Lines of a quote linked to plan {plan.plan_number} are managed from the plan"
            )

    @staticmethod
    async def add_item(
        db: AsyncSession,
        budget: Budget,
        item_data: dict,
        added_by: UUID,
    ) -> BudgetItem:
        """Add an item to a budget."""
        if budget.status != "draft":
            raise ValueError("Items can only be added to draft budgets")
        await BudgetService._ensure_lines_not_owned_by_plan(db, budget)

        item = await BudgetItemService.create_item(db, budget.clinic_id, budget.id, item_data)

        # Recalculate totals
        await BudgetService._recalculate_totals(db, budget)

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="item_added",
            changed_by=added_by,
            new_state={
                "item_id": str(item.id),
                "catalog_item_id": str(item.catalog_item_id),
                "line_total": str(item.line_total),
            },
        )

        return item

    @staticmethod
    async def remove_item(
        db: AsyncSession,
        budget: Budget,
        item: BudgetItem,
        removed_by: UUID,
    ) -> None:
        """Remove an item from a budget."""
        if budget.status != "draft":
            raise ValueError("Items can only be removed from draft budgets")
        await BudgetService._ensure_lines_not_owned_by_plan(db, budget)

        item_id = item.id
        await BudgetItemService.delete_item(db, item)

        # Recalculate totals
        await BudgetService._recalculate_totals(db, budget)

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=budget.clinic_id,
            budget_id=budget.id,
            action="item_removed",
            changed_by=removed_by,
            previous_state={"item_id": str(item_id)},
        )

    @staticmethod
    async def next_version(db: AsyncSession, clinic_id: UUID, budget_number: str) -> int:
        """Next free version for a budget number inside a clinic.

        ``uq_budget_clinic_number_version`` covers
        ``(clinic_id, budget_number, version)``, so a new version has to
        come from the **highest existing** version, never from the version
        of the row being cloned: an older terminal version can be resent
        while a newer draft already exists, and `version + 1` then lands
        on a number that is taken. Both version-creating paths
        (:meth:`duplicate_budget` and
        ``BudgetWorkflowService.clone_to_new_draft``) go through here so
        they cannot drift apart again.
        """
        result = await db.execute(
            select(func.max(Budget.version)).where(
                Budget.clinic_id == clinic_id,
                Budget.budget_number == budget_number,
            )
        )
        return (result.scalar_one_or_none() or 0) + 1

    @staticmethod
    async def duplicate_budget(
        db: AsyncSession,
        source_budget: Budget,
        created_by: UUID,
    ) -> Budget:
        """Create a new version of a budget."""
        from .workflow import fresh_valid_until

        next_version = await BudgetService.next_version(
            db, source_budget.clinic_id, source_budget.budget_number
        )

        # Create new budget
        new_budget = Budget(
            clinic_id=source_budget.clinic_id,
            patient_id=source_budget.patient_id,
            budget_number=source_budget.budget_number,
            version=next_version,
            parent_budget_id=source_budget.id,
            status="draft",
            valid_from=await clinic_today_for(db, source_budget.clinic_id),
            valid_until=await fresh_valid_until(db, source_budget),
            created_by=created_by,
            assigned_professional_id=source_budget.assigned_professional_id,
            global_discount_type=source_budget.global_discount_type,
            global_discount_value=source_budget.global_discount_value,
            internal_notes=source_budget.internal_notes,
            patient_notes=source_budget.patient_notes,
        )
        db.add(new_budget)
        await db.flush()

        # Copy items
        for source_item in source_budget.items:
            new_item = BudgetItem(
                clinic_id=source_budget.clinic_id,
                budget_id=new_budget.id,
                catalog_item_id=source_item.catalog_item_id,
                unit_price=source_item.unit_price,
                quantity=source_item.quantity,
                discount_type=source_item.discount_type,
                discount_value=source_item.discount_value,
                vat_type_id=source_item.vat_type_id,
                vat_rate=source_item.vat_rate,
                line_subtotal=source_item.line_subtotal,
                line_discount=source_item.line_discount,
                line_tax=source_item.line_tax,
                line_total=source_item.line_total,
                tooth_number=source_item.tooth_number,
                surfaces=source_item.surfaces,
                display_order=source_item.display_order,
                notes=source_item.notes,
            )
            db.add(new_item)

        await db.flush()

        # Copy totals
        new_budget.subtotal = source_budget.subtotal
        new_budget.total_discount = source_budget.total_discount
        new_budget.total_tax = source_budget.total_tax
        new_budget.total = source_budget.total

        # Add history entry
        await BudgetHistoryService.add_entry(
            db,
            clinic_id=new_budget.clinic_id,
            budget_id=new_budget.id,
            action="duplicated",
            changed_by=created_by,
            previous_state={"source_budget_id": str(source_budget.id)},
            new_state={"version": new_budget.version},
        )

        return new_budget

    @staticmethod
    async def get_versions(
        db: AsyncSession,
        clinic_id: UUID,
        budget_number: str,
    ) -> list[Budget]:
        """Get all versions of a budget."""
        result = await db.execute(
            select(Budget)
            .where(
                Budget.clinic_id == clinic_id,
                Budget.budget_number == budget_number,
                Budget.deleted_at.is_(None),
            )
            .order_by(Budget.version.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    async def _recalculate_totals(
        db: AsyncSession,
        budget: Budget,
    ) -> None:
        """Recalculate budget totals from items."""
        # Reload items
        result = await db.execute(select(BudgetItem).where(BudgetItem.budget_id == budget.id))
        items = list(result.scalars().all())

        # The global discount is prorated per line (the single formula every
        # consumer uses) and VAT is charged on the discounted base, so the
        # quote's discount/VAT split matches the invoice built from it and
        # Σ net_line_total == total (issue #181).
        shares = allocate_global_discount(
            budget.global_discount_type, budget.global_discount_value, items
        )
        subtotal = sum((item.line_subtotal for item in items), Decimal("0.00"))
        total_discount = sum((item.line_discount for item in items), Decimal("0.00")) + sum(
            shares, Decimal("0.00")
        )
        total = sum(
            (net_line_total(item, share) for item, share in zip(items, shares, strict=True)),
            Decimal("0.00"),
        )

        budget.subtotal = subtotal
        budget.total_discount = total_discount
        budget.total_tax = total - (subtotal - total_discount)
        budget.total = total


class BudgetHistoryService:
    """Service for budget history/audit operations."""

    @staticmethod
    async def add_entry(
        db: AsyncSession,
        clinic_id: UUID,
        budget_id: UUID,
        action: str,
        changed_by: UUID,
        previous_state: dict | None = None,
        new_state: dict | None = None,
        notes: str | None = None,
    ) -> BudgetHistory:
        """Add a history entry for a budget."""
        entry = BudgetHistory(
            clinic_id=clinic_id,
            budget_id=budget_id,
            action=action,
            changed_by=changed_by,
            changed_at=datetime.now(UTC),
            previous_state=_serialize_for_json(previous_state),
            new_state=_serialize_for_json(new_state),
            notes=notes,
        )
        db.add(entry)
        await db.flush()
        return entry

    @staticmethod
    async def get_history(
        db: AsyncSession,
        clinic_id: UUID,
        budget_id: UUID,
    ) -> list[BudgetHistory]:
        """Get history for a budget."""
        result = await db.execute(
            select(BudgetHistory)
            .where(
                BudgetHistory.clinic_id == clinic_id,
                BudgetHistory.budget_id == budget_id,
            )
            .options(joinedload(BudgetHistory.user))
            .order_by(BudgetHistory.changed_at.desc())
        )
        return list(result.unique().scalars().all())
