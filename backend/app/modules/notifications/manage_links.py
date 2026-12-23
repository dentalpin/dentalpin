"""Signed cancel / change links for patient appointment emails (#1727).

Built at delivery, like the calendar data: a queued email or a retry from the
Messages page always gets a link that matches the appointment as it is now.
The optional ``online_booking`` module owns the token; this module only asks
for the URLs, so notifications keeps no dependency on it.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plugins import module_registry
from app.modules.agenda.models import Appointment

LINK_KEYS = ("appointment_cancel_url", "appointment_change_url")
_TYPES = {"appointment_confirmation", "appointment_reminder"}


async def prepare_manage_links(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID | None, key: str, context: dict
) -> None:
    """Fill the link variables of a *copy* of the context. Never trust a caller's value."""
    for name in LINK_KEYS:
        context.pop(name, None)
    if key not in _TYPES or patient_id is None or not module_registry.is_active("online_booking"):
        return
    provider = getattr(module_registry.get("online_booking"), "get_appointment_links", None)
    if provider is None:
        return
    try:
        appointment_id = UUID(str(context.get("appointment_id")))
    except ValueError:
        return
    appointment = await db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.clinic_id == clinic_id,
            Appointment.patient_id == patient_id,
        )
    )
    if appointment is not None:
        context.update(await provider(db, appointment))
