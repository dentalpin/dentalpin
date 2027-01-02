"""Appointment notes for the agenda's daily sheet (agenda cannot import this module)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.agenda.day_sheet import DaySheetLine

from .models import NOTE_OWNER_APPOINTMENT, ClinicalNote

MAX_NOTES = 2
MAX_CHARS = 140


def _clip(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= MAX_CHARS else flat[: MAX_CHARS - 1].rstrip() + "…"


class AppointmentNotesDaySheetProvider:
    """Only notes owned by the appointment itself: treatment and patient notes
    (which may mention money or history) are never printed."""

    key = "notes"
    permission = "clinical_notes.notes.read"
    access_resource = "clinical_notes"

    async def collect(
        self,
        db: AsyncSession,
        clinic_id: UUID,
        appointments: Sequence,
        *,
        lang: str,
        day_start: datetime,
    ) -> dict[UUID, list[DaySheetLine]]:
        ids = [a.id for a in appointments]
        if not ids:
            return {}
        rows = (
            (
                await db.execute(
                    select(ClinicalNote)
                    .where(
                        ClinicalNote.clinic_id == clinic_id,
                        ClinicalNote.owner_type == NOTE_OWNER_APPOINTMENT,
                        ClinicalNote.owner_id.in_(ids),
                        ClinicalNote.deleted_at.is_(None),
                    )
                    .order_by(ClinicalNote.created_at)
                )
            )
            .scalars()
            .all()
        )
        out: dict[UUID, list[DaySheetLine]] = {}
        for note in rows:
            out.setdefault(note.owner_id, []).append(DaySheetLine(text=_clip(note.body)))
        for key, lines in out.items():
            if len(lines) > MAX_NOTES:
                extra = len(lines) - MAX_NOTES
                out[key] = [*lines[:MAX_NOTES], DaySheetLine(text=f"+{extra}")]
        return out
