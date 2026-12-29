"""A draft edit and an issue of the same invoice are serialized (#1793).

The write endpoints checked "is it a draft" on an unlocked read, so an edit
could land on an invoice issued in between, and the issue could use lines read
before it got the lock. Production hands each request its own session, so these
tests do too.
"""

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select, text, update

from app.database import async_session_maker, get_db
from app.main import app
from app.modules.billing.models import Invoice, InvoiceItem

from .test_payment_bridge import _draft_invoice

pytestmark = pytest.mark.asyncio


async def _race(client, headers, invoice_id, statements, method, path, body):
    """Send the request while another transaction holds the invoice row.

    ``statements`` run in that transaction; it commits once the request waits
    for a lock (or has finished without waiting).
    """
    app.dependency_overrides.pop(get_db)
    async with async_session_maker() as holder, async_session_maker() as monitor:
        await holder.execute(select(Invoice.id).where(Invoice.id == invoice_id).with_for_update())
        for statement in statements:
            await holder.execute(statement)
        request = asyncio.create_task(
            client.request(method, f"/api/v1{path}", headers=headers, json=body)
        )
        for _ in range(200):
            waiting = await monitor.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            await monitor.rollback()
            if waiting or request.done():
                break
            await asyncio.sleep(0.05)
        await holder.commit()
        return await asyncio.wait_for(request, 30)


@pytest.mark.parametrize(
    ("method", "path", "body", "expected"),
    [
        ("PUT", "/billing/invoices/{id}", {"public_notes": "late"}, 400),
        ("PATCH", "/billing/invoices/{id}/billing-party", {"billing_name": "late"}, 422),
        ("DELETE", "/billing/invoices/{id}", None, 400),
        ("POST", "/billing/invoices/{id}/void", None, 400),
        (
            "POST",
            "/billing/invoices/{id}/items",
            {"description": "late", "unit_price": "10.00", "quantity": 1},
            400,
        ),
        ("PUT", "/billing/invoices/{id}/items/{item}", {"unit_price": "10.00"}, 400),
        ("DELETE", "/billing/invoices/{id}/items/{item}", None, 400),
        ("PUT", "/india_gst/invoices/{id}", {"place_of_supply": "27"}, 409),
    ],
)
async def test_a_draft_write_is_refused_when_the_invoice_is_issued_meanwhile(
    client, auth_headers, db_session, test_clinic, test_patient, method, path, body, expected
):
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    invoice_id = invoice.id
    item_id = await db_session.scalar(
        select(InvoiceItem.id).where(InvoiceItem.invoice_id == invoice_id)
    )
    issued = update(Invoice).where(Invoice.id == invoice_id).values(status="issued")

    response = await _race(
        client,
        auth_headers,
        invoice_id,
        [issued],
        method,
        path.format(id=invoice_id, item=item_id),
        body,
    )

    assert response.status_code == expected, response.text
    db_session.expire_all()
    invoice = await db_session.get(Invoice, invoice_id)
    assert (invoice.status, invoice.total, invoice.deleted_at) == (
        "issued",
        Decimal("100.00"),
        None,
    )
    assert (invoice.public_notes, invoice.billing_name) == (None, "Cliente Test")


async def test_issue_uses_the_lines_committed_while_it_waited(
    client, auth_headers, db_session, test_clinic, test_patient, monkeypatch
):
    from app.modules.billing.workflow import InvoiceWorkflowService

    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    invoice_id = invoice.id
    seen = {}
    issue = InvoiceWorkflowService.issue_invoice

    async def spy(db, draft, *args, **kwargs):
        seen["total"] = draft.total
        seen["lines"] = [line.line_total for line in draft.items]
        return await issue(db, draft, *args, **kwargs)

    monkeypatch.setattr(InvoiceWorkflowService, "issue_invoice", spy)
    amount = Decimal("60.00")
    response = await _race(
        client,
        auth_headers,
        invoice_id,
        [
            update(InvoiceItem)
            .where(InvoiceItem.invoice_id == invoice_id)
            .values(unit_price=amount, line_subtotal=amount, line_total=amount),
            update(Invoice).where(Invoice.id == invoice_id).values(subtotal=amount, total=amount),
        ],
        "POST",
        f"/billing/invoices/{invoice_id}/issue",
        {},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "issued"
    assert seen == {"total": amount, "lines": [amount]}
