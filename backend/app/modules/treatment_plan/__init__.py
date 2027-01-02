"""Treatment plan module - orchestrates patient treatment workflows.

This module provides:
- Treatment plan creation and management
- Integration with odontogram treatments (ToothTreatment)
- Budget synchronization via event bus
- Appointment treatment tracking
- Media attachments for before/after documentation
"""

from typing import Any

from fastapi import APIRouter

from app.core.events.types import EventType
from app.core.plugins import BaseModule
from app.core.scheduling import ScheduledJob

from .models import (
    AppointmentTreatment,
    PlannedTreatmentItem,
    TreatmentPlan,
)
from .router import router


class TreatmentPlanModule(BaseModule):
    """Treatment plan module for orchestrating patient treatment workflows.

    Features:
    - Treatment plan CRUD with status workflow
    - Integration with ToothTreatment (odontogram)
    - Budget generation and synchronization
    - Event-driven communication with other modules
    - Media attachments for treatment documentation
    """

    manifest = {
        "name": "treatment_plan",
        "version": "0.1.0",
        "summary": "Patient treatment plans with budget + odontogram sync.",
        "author": "DentalPin Core Team",
        "license": "BSL-1.1",
        "category": "official",
        "depends": ["patients", "agenda", "odontogram", "catalog", "budget", "media", "billing"],
        "installable": True,
        "auto_install": True,
        "removable": False,
        "role_permissions": {
            "admin": ["*"],
            "dentist": ["*"],
            "hygienist": ["plans.read"],
            "assistant": [
                "plans.read",
                "plans.write",
            ],
            # Reception drives the bandeja de planes: read + write notes
            # + close (terminal transitions tied to patient outcomes) +
            # reactivate (welcoming a returning patient back to draft).
            # Confirm stays with the doctor.
            "receptionist": [
                "plans.read",
                "plans.write",
                "plans.close",
                "plans.reactivate",
            ],
        },
        "frontend": {
            "layer_path": "frontend",
            "navigation": [
                {
                    "label": "nav.treatmentPlans",
                    "section": "clinical",
                    "icon": "i-lucide-clipboard-list",
                    "to": "/treatment-plans",
                    "permission": "treatment_plan.plans.read",
                    "order": 30,
                },
            ],
        },
    }

    def on_activate(self) -> None:
        # In-memory cross-module registrations, re-attached on every boot
        # the module is installed (ADR 0020, issue #325 — these used to
        # run at import time, which would go live for an uninstalled
        # module because discovery imports every package on disk).
        from app.modules.agenda.planned_work import planned_work_registry

        from .agenda_provider import TreatmentPlanPlannedWorkProvider
        from .owner_resolvers import register as register_attachment_owners

        # ``plan_item`` attachment owner_type with media (media ∈ depends).
        register_attachment_owners()
        # Agenda's planned-work provider (issue #309): only this direction
        # is declarable (agenda ∈ depends; the reverse is a manifest cycle).
        planned_work_registry.register(TreatmentPlanPlannedWorkProvider())

    def get_models(self) -> list:
        return [TreatmentPlan, PlannedTreatmentItem, AppointmentTreatment]

    def get_router(self) -> APIRouter:
        return router

    def get_scheduled_jobs(self) -> list[ScheduledJob]:
        from .tasks import auto_close_expired_plans

        return [
            ScheduledJob(
                id="auto_close_expired_plans",
                func=auto_close_expired_plans,
                trigger="cron",
                trigger_args={"hour": 3, "minute": 0},
                name="Close pending plans whose budgets have been expired > N days (daily 03:00)",
            ),
        ]

    def get_permissions(self) -> list[str]:
        return [
            "plans.read",
            "plans.write",
            # Workflow transitions split out for fine-grained RBAC.
            "plans.confirm",
            "plans.close",
            "plans.reactivate",
        ]

    def get_event_handlers(self) -> dict[str, Any]:
        from .events import (
            on_appointment_completed,
            on_budget_accepted,
            on_budget_cancelled,
            on_budget_rejected,
            on_budget_renegotiated,
            on_budget_superseded,
            on_treatment_deleted,
            on_treatment_performed,
            on_treatment_surfaces_changed,
        )

        return {
            EventType.APPOINTMENT_COMPLETED: on_appointment_completed,
            EventType.BUDGET_ACCEPTED: on_budget_accepted,
            EventType.BUDGET_CANCELLED: on_budget_cancelled,
            EventType.BUDGET_REJECTED: on_budget_rejected,
            EventType.BUDGET_RENEGOTIATED: on_budget_renegotiated,
            EventType.BUDGET_SUPERSEDED: on_budget_superseded,
            EventType.ODONTOGRAM_TREATMENT_DELETED: on_treatment_deleted,
            EventType.ODONTOGRAM_TREATMENT_PERFORMED: on_treatment_performed,
            EventType.ODONTOGRAM_TREATMENT_SURFACES_CHANGED: on_treatment_surfaces_changed,
        }
