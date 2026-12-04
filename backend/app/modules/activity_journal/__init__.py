"""activity_journal — append-only, event-driven staff activity log.

Pure listener on the event bus: subscribes to every EventType that is
published transactionally (all its publishers pass ``db=db``, audited
across app/) and writes one immutable row per occurrence inside the
publisher's transaction (ADR 0019). Writes only to its own table; the
schema is designed for the GDPR audit-trail work (#44) to build on.

Standalone module: depends on nothing. Staff-activity data is sensitive
(who did what), so ``role_permissions`` defaults to admin-only, like
expenses; clinics can widen it from the module admin UI.
"""

from fastapi import APIRouter

from app.core.plugins import BaseModule

from .events import SUBSCRIBED_EVENT_TYPES as _SUBSCRIBED
from .events import build_handlers
from .models import ActivityJournalEntry
from .router import router


class ActivityJournalModule(BaseModule):
    """Append-only staff activity log fed by the event bus."""

    manifest = {
        "name": "activity_journal",
        "version": "0.1.0",
        "summary": "Append-only staff activity log recorded from module events.",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "community",
        "depends": [],
        "installable": True,
        # Optional module: ships inactive, the admin activates it from the
        # module admin UI (repo policy for new non-core modules).
        "auto_install": False,
        "removable": True,
        # Staff-activity data is sensitive — default to admin-only and let
        # each clinic widen it deliberately (same call as expenses).
        "role_permissions": {
            "admin": ["*"],
        },
        "frontend": {
            "layer_path": "frontend",
            "navigation": [
                {
                    "label": "nav.journal",
                    "section": "practice",
                    "icon": "i-lucide-history",
                    "to": "/journal",
                    "permission": "activity_journal.read",
                    "order": 95,
                },
            ],
        },
    }

    def get_models(self) -> list:
        return [ActivityJournalEntry]

    def get_router(self) -> APIRouter:
        return router

    def get_permissions(self) -> list[str]:
        return ["read"]

    def get_tools(self) -> list:
        from . import tools

        return tools.get_tools()

    def get_event_handlers(self) -> dict:
        """Subscribe to every transactionally-published event type."""
        return build_handlers(_SUBSCRIBED)
