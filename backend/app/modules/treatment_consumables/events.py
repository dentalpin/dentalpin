"""treatment_consumables event handlers — subscription inversion (#226).

``odontogram.treatment.performed`` → read the treatment_consumables links
for the performed catalog item via ORM and call
``InventoryService.apply_consumption`` (a clean public primitive on
inventory).  No raw SQL, no inspector guard, no fail-soft branch.

``odontogram.treatment.deleted`` and ``odontogram.treatment.status_changed``
(leaving ``performed``) → ``InventoryService.reverse_consumption`` puts
back what that treatment's performance deducted (#1359), the way payments
un-books its revenue (#896).

This module already depends on inventory (declared in manifest), so
the subscription direction is legal and creates no cycle.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

logger = logging.getLogger(__name__)

# Payload keys checked for actor attribution on the deduction ledger
# rows (same approach as activity_journal's _ACTOR_KEYS).
_ACTOR_KEYS = ("recorded_by", "performed_by", "changed_by", "deleted_by", "user_id")


def _actor(data: dict) -> UUID | None:
    for key in _ACTOR_KEYS:
        raw = data.get(key)
        if raw:
            try:
                return UUID(str(raw))
            except (ValueError, TypeError):
                continue
    return None


async def on_treatment_performed(data: dict, db) -> None:
    from app.modules.inventory.models import InventoryItem
    from app.modules.inventory.service import InventoryService
    from app.modules.treatment_consumables.models import TreatmentConsumable

    clinic_raw = data.get("clinic_id")
    catalog_raw = data.get("catalog_item_id")
    if not clinic_raw or not catalog_raw:
        return  # treatment without a catalog link — nothing to deduct

    try:
        clinic_id = UUID(str(clinic_raw))
        catalog_item_id = UUID(str(catalog_raw))
    except (ValueError, TypeError):
        logger.warning("treatment_consumables: malformed ids in treatment.performed — skipped")
        return

    actor_id = _actor(data)

    # Resolve links with our own ORM model — inventory never sees this table.
    # The item's active flag is an ADR 0002 read of inventory's own model.
    rows = (
        await db.execute(
            select(
                TreatmentConsumable.inventory_item_id,
                TreatmentConsumable.quantity,
                InventoryItem.is_active,
            )
            .join(InventoryItem, InventoryItem.id == TreatmentConsumable.inventory_item_id)
            .where(
                TreatmentConsumable.clinic_id == clinic_id,
                TreatmentConsumable.catalog_item_id == catalog_item_id,
                InventoryItem.clinic_id == clinic_id,
            )
        )
    ).all()
    if not rows:
        return  # no linked consumables for this catalog item

    # A deactivated item is no longer stocked: its links stay (the clinic
    # may reactivate it) but performing the treatment does not deduct it.
    skipped = [row.inventory_item_id for row in rows if not row.is_active]
    if skipped:
        logger.info(
            "treatment_consumables: skipped %d deactivated consumable(s) for treatment %s",
            len(skipped),
            data.get("treatment_id"),
        )
    # A per-tooth link describes one tooth. Global treatments and older
    # events without a strategy or tooth list still consume one link quantity.
    teeth = data.get("tooth_numbers")
    units = len(teeth) if data.get("pricing_strategy") == "per_tooth" and teeth else 1
    links: list[tuple[UUID, Decimal]] = [
        (row.inventory_item_id, Decimal(str(row.quantity)) * units) for row in rows if row.is_active
    ]
    if not links:
        return

    # Malformed treatment_id degrades to a deduction without a business
    # reference (and thus without idempotency) instead of raising inside
    # the publisher's transaction (ADR 0019).
    treatment_reference_id = None
    raw_treatment = data.get("treatment_id")
    if raw_treatment:
        try:
            treatment_reference_id = UUID(str(raw_treatment))
        except (ValueError, TypeError):
            logger.warning("treatment_consumables: malformed treatment_id in treatment.performed")

    applied = await InventoryService.apply_consumption(
        db,
        clinic_id=clinic_id,
        links=links,
        treatment_reference_id=treatment_reference_id,
        actor_id=actor_id,
    )
    if applied:
        logger.info(
            "treatment_consumables: auto-deducted %d consumable(s) for treatment %s",
            len(applied),
            data.get("treatment_id"),
        )


async def _reverse_consumption(data: dict, db) -> None:
    """Put back the stock the treatment's performance deducted (#1359).

    Inventory reads the deduction from its own ledger rows by reference,
    not from this module's current links: a link changed or removed since
    the performance must not change what comes back.
    """
    from app.modules.inventory.service import InventoryService

    try:
        clinic_id = UUID(str(data.get("clinic_id")))
        treatment_id = UUID(str(data.get("treatment_id")))
    except (ValueError, TypeError):
        logger.warning("treatment_consumables: malformed ids in treatment undo — skipped")
        return

    reversed_rows = await InventoryService.reverse_consumption(
        db,
        clinic_id=clinic_id,
        treatment_reference_id=treatment_id,
        actor_id=_actor(data),
    )
    if reversed_rows:
        logger.info(
            "treatment_consumables: returned %d consumable(s) to stock for treatment %s",
            len(reversed_rows),
            treatment_id,
        )


async def on_treatment_deleted(data: dict, db) -> None:
    """``odontogram.treatment.deleted``: a deleted treatment consumed nothing."""
    await _reverse_consumption(data, db)


async def on_treatment_status_changed(data: dict, db) -> None:
    """``odontogram.treatment.status_changed``: reverse on leaving ``performed``."""
    if data.get("old_status") == "performed" and data.get("new_status") != "performed":
        await _reverse_consumption(data, db)
