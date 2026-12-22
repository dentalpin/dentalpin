"""whatsapp_evolution — WhatsApp for notifications through a self-hosted Evolution API server.

Community, removable. The clinic connects its own WhatsApp number by
scanning a QR code in Settings → Integrations; reminders, budgets,
invoices and free replies from the patient conversation then go out from
that number, and patient replies come back into the conversation thread.

The Evolution server (URL + global key) is chosen by the operator through
``EVOLUTION_API_URL`` / ``EVOLUTION_API_KEY``. Registers an
``EvolutionWhatsappAdapter`` into the notifications channel registry from
``on_activate`` (ADR 0020).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter

from app.core.plugins import BaseModule
from app.modules.notifications.channels import channel_registry

from .adapter import ADAPTER_NAME, EvolutionWhatsappAdapter
from .models import WhatsappEvolutionSettings
from .router import router

if TYPE_CHECKING:
    from app.core.plugins.base import ModuleContext

# Table names exercised by the round-trip uninstall test.
EVOLUTION_TABLES = {"whatsapp_evolution_settings"}


class WhatsappEvolutionModule(BaseModule):
    manifest = {
        "name": "whatsapp_evolution",
        "version": "0.1.0",
        "summary": "WhatsApp de la clínica vía Evolution API (código QR, envío y respuestas).",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "community",
        "depends": ["notifications"],
        "installable": True,
        "auto_install": False,
        "removable": True,
        "role_permissions": {"admin": ["*"]},
        "frontend": {"layer_path": "frontend", "navigation": []},
    }

    def get_models(self) -> list:
        return [WhatsappEvolutionSettings]

    def get_router(self) -> APIRouter:
        return router

    def get_permissions(self) -> list[str]:
        return ["settings.read", "settings.write"]

    def on_activate(self) -> None:
        channel_registry.register(EvolutionWhatsappAdapter())

    async def uninstall(self, ctx: ModuleContext) -> None:
        channel_registry.unregister(ADAPTER_NAME)
