"""The PDF header dates the order on the clinic's day, not on UTC's (#1341).

``created_at`` is a UTC timestamptz; the header formatted it straight to a
date while the footer converted to the clinic zone, so an evening order in
Los Angeles printed tomorrow's date. Pure HTML builder: no DB, no WeasyPrint,
fixed datetimes only.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace as N
from uuid import uuid4

import pytest

from app.modules.purchase_orders.pdf import PurchaseOrderPDFService


def _response(created_at: datetime) -> dict:
    return {
        "id": uuid4(),
        "status": "sent",
        "supplier_name": "Acme",
        "lines": [],
        "notes": None,
        # A plain DATE column: no zone to convert, printed as-is.
        "expected_date": date(2026, 12, 10),
        "created_at": created_at,
    }


def _clinic(timezone: str | None) -> N:
    return N(name="Clinic", phone=None, currency="EUR", timezone=timezone)


@pytest.mark.parametrize(
    ("timezone", "created_at", "local_day", "utc_day"),
    [
        # 2026-12-01 02:30 UTC is 2026-11-30 18:30 in Los Angeles.
        (
            "America/Los_Angeles",
            datetime(2026, 12, 1, 2, 30, tzinfo=UTC),
            "30/11/2026",
            "01/12/2026",
        ),
        # 2026-11-30 20:00 UTC is 2026-12-01 09:00 in Auckland.
        ("Pacific/Auckland", datetime(2026, 11, 30, 20, 0, tzinfo=UTC), "01/12/2026", "30/11/2026"),
    ],
)
def test_header_date_is_the_clinic_day(
    timezone: str, created_at: datetime, local_day: str, utc_day: str
) -> None:
    html = PurchaseOrderPDFService._generate_html(_response(created_at), _clinic(timezone), "en")
    assert f"Date: {local_day}" in html
    assert f"Date: {utc_day}" not in html
    assert "10/12/2026" in html  # expected_date untouched


@pytest.mark.parametrize("timezone", [None, "Not/AZone"])
def test_missing_or_bad_zone_falls_back_to_utc(timezone: str | None) -> None:
    created_at = datetime(2026, 12, 1, 2, 30, tzinfo=UTC)
    html = PurchaseOrderPDFService._generate_html(_response(created_at), _clinic(timezone), "en")
    assert "Date: 01/12/2026" in html
