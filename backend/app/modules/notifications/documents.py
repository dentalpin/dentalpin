"""Resolve document events at delivery. The outbox holds only a reference."""

import re
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.models import Invoice
from app.modules.billing.pdf import InvoicePDFService
from app.modules.billing.service import InvoiceService
from app.modules.budget.models import Budget
from app.modules.budget.pdf import BudgetPDFService
from app.modules.budget.service import BudgetService

from .channels import OutboundMessage
from .models import CommunicationMessage


def document_id(row: CommunicationMessage) -> UUID | None:
    """Only trust references attached by the two staff send events."""
    if (row.triggered_by_event, row.template_key) not in {
        ("budget.sent", "budget_sent"),
        ("invoice.sent", "invoice_sent"),
    }:
        return None
    raw = (row.context_data or {}).get("_pdf_id")
    return UUID(raw) if raw is not None else None


async def _load_document(
    db: AsyncSession, msg: CommunicationMessage | OutboundMessage, pdf_id: UUID
) -> Budget | Invoice | None:
    if msg.patient_id is None:
        return None
    if msg.template_key == "budget_sent":
        budget = await BudgetService.get_budget(db, msg.clinic_id, pdf_id)
        if budget and budget.patient_id == msg.patient_id and budget.status == "sent":
            return budget
    elif msg.template_key == "invoice_sent":
        invoice = await InvoiceService.get_invoice(
            db, msg.clinic_id, pdf_id, include_payments=False
        )
        if (
            invoice
            and invoice.patient_id == msg.patient_id
            and not invoice.is_historical
            and invoice.status in {"issued", "partial", "paid"}
        ):
            return invoice
    return None


async def validate_document(db: AsyncSession, row: CommunicationMessage) -> bool:
    """Check the draft still belongs to this patient before opening WhatsApp."""
    pdf_id = document_id(row)
    return pdf_id is not None and await _load_document(db, row, pdf_id) is not None


async def pdf_attachment(db: AsyncSession, msg: OutboundMessage, pdf_id: UUID) -> dict | None:
    document = await _load_document(db, msg, pdf_id)
    if document is None or not document.patient or document.patient.email != msg.to_address:
        return None
    if isinstance(document, Budget):
        clinic = await db.get(Clinic, msg.clinic_id)
        content = await BudgetPDFService.generate_pdf(document, clinic, locale=msg.locale)
        name = f"presupuesto_{document.budget_number}_v{document.version}"
    else:
        content = await InvoicePDFService.render(db, document, msg.locale)
        name = f"factura_{document.invoice_number}"
    if not content.startswith(b"%PDF-"):
        raise ValueError("Invalid generated PDF")
    filename = re.sub(r"[^\w.-]", "_", name) + ".pdf"
    return {"filename": filename, "content": content, "mime_type": "application/pdf"}
