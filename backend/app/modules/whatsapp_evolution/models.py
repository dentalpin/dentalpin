"""whatsapp_evolution models — per-clinic Evolution API instance.

The Evolution server URL and its global API key live in the backend
environment (``EVOLUTION_API_URL`` / ``EVOLUTION_API_KEY``), never in the
database. Each clinic gets its own Evolution instance (one WhatsApp number),
created on demand from the settings page. ``webhook_token`` authenticates
the inbound webhook (it is part of the URL Evolution posts to).
"""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, TimestampMixin

if TYPE_CHECKING:
    from app.core.auth.models import Clinic


class WhatsappEvolutionSettings(Base, TimestampMixin):
    """Per-clinic Evolution instance used for the WhatsApp channel."""

    __tablename__ = "whatsapp_evolution_settings"

    id: Mapped[UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    clinic_id: Mapped[UUID] = mapped_column(ForeignKey("clinics.id"), unique=True, index=True)

    instance_name: Mapped[str] = mapped_column(String(100), unique=True)
    webhook_token: Mapped[str] = mapped_column(String(100), unique=True)

    # True once the clinic scanned the QR code and the instance is "open".
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    connected_number: Mapped[str | None] = mapped_column(String(40), default=None)
    profile_name: Mapped[str | None] = mapped_column(String(200), default=None)

    last_delivery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_error: Mapped[str | None] = mapped_column(Text, default=None)

    clinic: Mapped["Clinic"] = relationship(foreign_keys=[clinic_id])

    __table_args__ = (Index("idx_whatsapp_evolution_settings_clinic", "clinic_id"),)
