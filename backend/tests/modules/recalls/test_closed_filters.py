"""Closed recalls are optionally excluded in both list and CSV."""

import csv
import io
from datetime import date

import pytest

from .test_contact_cards import row


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "excluded,status,expected",
    [(False, None, 4), (True, None, 2), (True, "done", 1), (True, "to_call", 1)],
)
async def test_exclude_closed_list_and_csv(
    client, auth_headers, db_session, test_clinic, test_patient, excluded, status, expected
):
    month = date(2027, 1, 1)
    db_session.add_all(
        [
            row(test_clinic, test_patient, month, status=s)
            for s in ("pending", "contacted_declined", "done", "cancelled")
        ]
    )
    await db_session.commit()
    params = {"month": month.isoformat(), "exclude_closed": str(excluded).lower()}
    if status:
        params["status"] = status
    listed = await client.get("/api/v1/recalls/", headers=auth_headers, params=params)
    exported = await client.get("/api/v1/recalls/export.csv", headers=auth_headers, params=params)
    assert listed.status_code == exported.status_code == 200
    assert (
        listed.json()["total"] == len(list(csv.DictReader(io.StringIO(exported.text)))) == expected
    )
