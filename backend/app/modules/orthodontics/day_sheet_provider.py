"""Instalments done / total for the agenda's daily sheet (agenda cannot import this module)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.agenda.day_sheet import DaySheetLine
from app.modules.treatment_plan.models import PlannedTreatmentItem

from .models import OrthoCase


def instalment_text(done: int, total: int, *, finished_visit: bool, lang: str) -> str:
    """``9 of 18 done (next: 10)``; no "next" once the visit itself is completed."""
    nxt = done + 1
    es = lang.split("-")[0] == "es"
    if es:
        text = f"cuota {done} de {total} hechas"
        if finished_visit or done >= total:
            return text
        return f"{text} (toca la {'última' if nxt == total else nxt})"
    text = f"instalment {done} of {total} done"
    if finished_visit or done >= total:
        return text
    return f"{text} (next: {'last' if nxt == total else nxt})"


class OrthoInstalmentsDaySheetProvider:
    """Only cases linked to a plan line (``plan_item_id``): without the link
    there is no reliable instalment count, so nothing is printed."""

    key = "ortho"
    permission = "orthodontics.cases.read"

    async def collect(
        self,
        db: AsyncSession,
        clinic_id: UUID,
        appointments: Sequence,
        *,
        lang: str,
        day_start: datetime,
    ) -> dict[UUID, list[DaySheetLine]]:
        patient_ids = {a.patient_id for a in appointments if a.patient_id}
        if not patient_ids:
            return {}
        cases = (
            (
                await db.execute(
                    select(OrthoCase)
                    .where(
                        OrthoCase.clinic_id == clinic_id,
                        OrthoCase.patient_id.in_(patient_ids),
                        OrthoCase.status == "active",
                        OrthoCase.plan_item_id.is_not(None),
                    )
                    .order_by(OrthoCase.start_date.desc())
                )
            )
            .scalars()
            .all()
        )
        newest: dict[UUID, OrthoCase] = {}
        for case in cases:
            newest.setdefault(case.patient_id, case)
        if not newest:
            return {}
        items = {
            item.id: item
            for item in (
                await db.execute(
                    select(PlannedTreatmentItem)
                    .options(selectinload(PlannedTreatmentItem.sessions))
                    .where(
                        PlannedTreatmentItem.clinic_id == clinic_id,
                        PlannedTreatmentItem.id.in_([c.plan_item_id for c in newest.values()]),
                    )
                )
            )
            .scalars()
            .all()
        }
        out: dict[UUID, list[DaySheetLine]] = {}
        for appointment in appointments:
            case = newest.get(appointment.patient_id or UUID(int=0))
            item = items.get(case.plan_item_id) if case else None
            if item is None:
                continue
            live = [s for s in item.sessions if s.status != "cancelled"]
            if not live:
                continue
            done = sum(1 for s in live if s.status == "completed")
            out[appointment.id] = [
                DaySheetLine(
                    text=instalment_text(
                        done, len(live), finished_visit=appointment.status == "completed", lang=lang
                    )
                )
            ]
        return out
