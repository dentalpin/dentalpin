"""recall_reminders — connects the `recalls` module to the
`notifications` gateway.

`recalls` already publishes `EventType.RECALL_CREATED` but "never
sends" anything (by its own design — see its CLAUDE.md). `notifications`
already has a full delivery gateway but nothing calls it for recalls.
This module is pure glue: it has no models, no UI, no API surface of
its own. It queues reminders on creation or through a clinic-local job.

Depends on `recalls`, `notifications` and `patients` (the handler reads
Patient for the template context) — ADR 0002 / 0003: legal cross-module
reads/calls because all three are declared.

Ships its own system-level email template
(`backend/templates/email/{locale}/recall_reminder.html`) — no setup
step required. The `notification_templates` table is a per-clinic
override, not the source (see NotificationService.get_template's
clinic-specific-then-system fallback).
"""

from fastapi import APIRouter

from app.core.plugins import BaseModule
from app.core.scheduling import ScheduledJob


class RecallRemindersModule(BaseModule):
    manifest = {
        "name": "recall_reminders",
        "version": "0.1.0",
        "summary": "Queues recall reminders on creation or before the due date.",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "community",
        "depends": ["recalls", "notifications", "patients"],
        "installable": True,
        "auto_install": False,
        "removable": True,
        "role_permissions": {"admin": ["*"]},
        "frontend": {
            "layer_path": "frontend",
            "navigation": [],  # pure backend glue, nothing to show
        },
    }

    def get_models(self) -> list:
        return []

    def get_router(self) -> APIRouter:
        return APIRouter()

    def get_permissions(self) -> list[str]:
        return []

    def get_event_handlers(self) -> dict:
        # The official extension point — called exactly once per final
        # (deduplicated) module instance. A manual subscribe() in
        # __init__ double-fires under DENTALPIN_DEV_MODULE_SCAN's
        # filesystem-scan fallback, which briefly instantiates (and
        # discards) a second copy of this module — its __init__ still
        # runs before the duplicate is thrown away. Same fix as `tasks`.
        from app.core.events import EventType

        from .handlers import _on_recall_created

        return {EventType.RECALL_CREATED: _on_recall_created}

    def get_scheduled_jobs(self) -> list[ScheduledJob]:
        from .tasks import send_recall_reminders

        return [
            ScheduledJob(
                id="send_recall_reminders",
                func=send_recall_reminders,
                trigger="cron",
                trigger_args={"minute": 0},
                name="Queue upcoming recall reminders at 09:00 clinic time",
            )
        ]
