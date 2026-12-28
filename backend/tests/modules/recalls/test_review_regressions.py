from datetime import date
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.modules.recalls.service import RecallService


@pytest.mark.asyncio
async def test_link_lock_refreshes_existing_objects():
    db = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    await RecallService.auto_link_for_appointment(db, uuid4(), uuid4(), uuid4(), date(2026, 12, 1))
    query = db.execute.await_args.args[0]
    assert query.get_execution_options().get("populate_existing") is True


def test_list_due_tool_accepts_to_call():
    from app.modules.recalls.tools import ListDueRecallsArgs

    assert ListDueRecallsArgs(status="to_call").status == "to_call"
