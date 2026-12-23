"""No PDF may read server files, whatever text a user or patient typed."""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

import pytest

from app.core.pdf_render import html_to_pdf
from app.modules.billing.pdf import InvoicePDFService
from app.modules.budget.pdf import BudgetPDFService

MODULES = Path(__file__).parents[1] / "app"
PAYLOAD = '"><link rel="attachment" href="file:///etc/passwd">'


@pytest.mark.parametrize(
    "tag",
    [
        '<link rel="attachment" href="{}">',
        '<a rel="attachment" href="{}">x</a>',
    ],
)
def test_file_urls_are_not_embedded(tmp_path, tag):
    secret = tmp_path / "secret.txt"
    secret.write_text("canary")
    pdf = html_to_pdf(f"<p>x</p>{tag.format(secret.as_uri())}")
    assert pdf.startswith(b"%PDF")
    assert b"/EmbeddedFile" not in pdf


def test_data_images_still_render():
    png = (
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
        "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    assert b"/Image" in html_to_pdf(f'<img src="{png}">')


def test_only_the_shared_renderer_calls_weasyprint():
    users = {
        p.relative_to(MODULES).as_posix()
        for p in MODULES.rglob("*.py")
        if re.search(r"^\s*(from|import) weasyprint", p.read_text(), re.M)
    }
    assert users == {"core/pdf_render.py"}


@pytest.mark.parametrize("data", [None, {"png": "data:image/png" + PAYLOAD}])
def test_quote_signature_is_escaped(data):
    signature = N(
        signature_data=data,
        signature_method="drawn" if data else "click_accept",
        signed_by_name=PAYLOAD,
        signed_at=datetime(2026, 12, 1, tzinfo=UTC),
        document_hash=None,
    )
    html = BudgetPDFService._render_signature_section(
        signature, BudgetPDFService._get_labels("en"), "en", UTC
    )
    assert "<link" not in html


def test_invoice_text_is_escaped():
    zero = Decimal("0")
    item = N(
        id=1,
        description=PAYLOAD,
        internal_code=PAYLOAD,
        tooth_number=11,
        surfaces=[PAYLOAD],
        quantity=1,
        unit_price=zero,
        line_discount=zero,
        vat_rate=0.0,
        line_total=zero,
    )
    invoice = N(
        items=[item],
        status="issued",
        patient=N(first_name=PAYLOAD, last_name="x"),
        billing_name=PAYLOAD,
        billing_tax_id=PAYLOAD,
        billing_address={"street": PAYLOAD},
        issue_date=date(2026, 12, 1),
        due_date=None,
        payment_term_days=0,
        invoice_number=PAYLOAD,
        credit_note_for_id=1,
        credit_note_for=N(invoice_number=PAYLOAD),
        subtotal=zero,
        total_discount=zero,
        total_tax=zero,
        total=zero,
        public_notes=PAYLOAD,
    )
    clinic = N(name="C", timezone="UTC", currency="EUR", settings={})
    html = InvoicePDFService._generate_html(invoice, clinic, False, "en")
    assert "<link" not in html
