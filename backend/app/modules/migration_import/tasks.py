"""migration_import scheduled job: release imports a restart interrupted."""

from __future__ import annotations

import logging

from app.core.scheduling import ScheduledJob

from .service import ImportJobService

logger = logging.getLogger(__name__)


async def fail_interrupted_imports() -> None:
    failed = await ImportJobService.fail_interrupted_jobs()
    if failed:
        logger.warning("migration_import: %d interrupted imports marked failed", failed)


def scheduled_jobs() -> list[ScheduledJob]:
    return [
        ScheduledJob(
            id="migration_import_interrupted",
            func=fail_interrupted_imports,
            trigger="interval",
            trigger_args={"seconds": 60},
            name="Mark data imports interrupted by a restart as failed",
        )
    ]
