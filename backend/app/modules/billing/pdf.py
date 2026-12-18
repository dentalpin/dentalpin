"""Invoice PDF generation service."""

import asyncio
import hashlib
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from io import BytesIO
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from babel.numbers import format_decimal as _babel_format_decimal

from app.core.pdf_letterhead import letterhead_logo_html, letterhead_overrides
from app.core.pdf_locales import LOCALE_BY_LANG as _LOCALE_BY_LANG
from app.core.pdf_locales import RTL_LOCALES, format_pdf_date, format_pdf_datetime
from app.core.utils.currency import format_currency as _fmt_currency

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.auth.models import Clinic

from .models import Invoice
from .workflow import clinic_national_id_is_tax_id, patient_billing_snapshot


class InvoicePDFService:
    """Service for generating invoice PDFs.

    Generates professional HTML-based PDFs with clinic branding.
    """

    @staticmethod
    def _format_address(address: dict | None) -> str:
        """Format address dict as a readable string."""
        if not address:
            return ""
        parts = []
        if address.get("street"):
            parts.append(address["street"])
        city_line = " ".join(filter(None, [address.get("postal_code"), address.get("city")]))
        if city_line:
            parts.append(city_line)
        if address.get("country"):
            parts.append(address["country"])
        return ", ".join(parts)

    @staticmethod
    def _issuer_header(clinic: "Clinic", labels: dict) -> dict:
        """Header block for the issuing clinic.

        The letterhead (``app.core.pdf_letterhead``) may change the display
        name, phone, email and logo. The fiscal identity an invoice must carry
        (legal name, tax id and registered address) always comes from the
        clinic profile, never from the letterhead.
        """
        letterhead = letterhead_overrides(clinic)
        native_name = getattr(clinic, "name", None) or "Dental Clinic"
        display_name = letterhead.get("name") or native_name
        # The issuer's legal name must appear on the invoice: printed apart
        # whenever the header shows a different (e.g. letterhead brand) name.
        legal_name = getattr(clinic, "legal_name", None) or native_name
        tax_id = getattr(clinic, "tax_id", None)
        fiscal = " · ".join(
            filter(
                None,
                [
                    escape(legal_name) if legal_name != display_name else "",
                    f"{labels['tax_id']}: {escape(tax_id)}" if tax_id else "",
                ],
            )
        )
        address = escape(InvoicePDFService._format_address(getattr(clinic, "address", None)))
        contact = escape(
            " | ".join(
                filter(
                    None,
                    [
                        letterhead.get("phone") or getattr(clinic, "phone", None),
                        letterhead.get("email") or getattr(clinic, "email", None),
                    ],
                )
            )
        )
        return {
            "name": escape(display_name),
            "details": "<br>".join(line for line in (address, contact, fiscal) if line),
            "logo_html": letterhead_logo_html(letterhead),
        }

    @staticmethod
    def _settings_text(namespace: dict, key: str) -> str | None:
        """Strip a stored text setting; None when unset, blank or non-str.

        The registry validates on write, but ``clinic.settings`` is
        plain JSONB a hand-edit could corrupt; the type guard keeps the
        PDF render from trusting it.
        """
        value = namespace.get(key)
        return value.strip() if isinstance(value, str) and value.strip() else None

    @staticmethod
    async def render(
        db: "AsyncSession", invoice: Invoice, locale: str, *, is_preview: bool = False
    ) -> bytes:
        """Share compliance, statutory notes and balances across downloads and email."""
        from app.core.auth.models import Clinic

        from .hooks import BillingHookRegistry
        from .service import compute_paid_summary, vat_legal_notes_for_invoice

        clinic = await db.get(Clinic, invoice.clinic_id)
        hook = BillingHookRegistry.get_for_clinic(clinic) if clinic else None
        extra = hook.enhance_pdf_data({}, invoice) if hook else None
        notes = await vat_legal_notes_for_invoice(db, invoice.clinic_id, invoice)
        if notes:
            extra = dict(extra or {})
            extra["legal_notices"] = [*notes, *(extra.get("legal_notices") or [])]
        paid, due = await compute_paid_summary(db, invoice.clinic_id, invoice.id)
        return await InvoicePDFService.generate_pdf(
            invoice,
            clinic,
            is_preview=is_preview,
            locale=locale,
            extra_pdf_data=extra,
            total_paid=paid,
            balance_due=due,
        )

    @staticmethod
    async def generate_pdf(
        invoice: Invoice,
        clinic: "Clinic",
        is_preview: bool = False,
        locale: str = "es",
        extra_pdf_data: dict | None = None,
        total_paid: Decimal | None = None,
        balance_due: Decimal | None = None,
    ) -> bytes:
        """Generate PDF for an invoice.

        Args:
            invoice: The invoice to generate PDF for
            clinic: The clinic for branding
            is_preview: If True, adds DRAFT watermark for draft invoices
            locale: Language for labels (es/en)
            extra_pdf_data: Optional dict produced by a country
                ``BillingComplianceHook.enhance_pdf_data``. Recognised
                keys: ``compliance_qr_png_b64`` (base64 PNG) renders the
                QR top-right; ``compliance_qr_label`` (default
                ``"VERI*FACTU"``); ``legal_notices`` (list[str]) appends
                to the legal-notices block; ``compliance_section``
                (dict: ``title``, ``rows`` of ``{label, value, amount?}``,
                optional ``hint``) renders a dedicated compliance section
                (e.g. India GST breakdown) after the payment-info block —
                structured data only, billing escapes and renders it;
                ``label_overrides`` (dict[str, str]) may override existing
                flat label strings (e.g. "VAT" → "GST");
                ``item_annotations`` (dict[str, list[str]], keyed by
                ``str(InvoiceItem.id)``) prints short per-line texts under
                the line's description (e.g. India GST "SAC 999312") —
                plain strings, billing escapes them.

        Returns:
            PDF content as bytes
        """
        # Generate HTML content. ``total_paid`` / ``balance_due`` are
        # computed by callers (billing service) since they are no longer
        # stored on Invoice.
        html_content = InvoicePDFService._generate_html(
            invoice,
            clinic,
            is_preview,
            locale,
            extra_pdf_data or {},
            total_paid=total_paid or Decimal("0"),
            balance_due=balance_due if balance_due is not None else invoice.total,
        )

        # WeasyPrint is CPU-bound; offload to a thread so the event
        # loop keeps serving other requests while it renders.
        return await asyncio.to_thread(InvoicePDFService._html_to_pdf, html_content)

    @staticmethod
    def generate_pdf_hash(pdf_bytes: bytes) -> str:
        """Generate SHA-256 hash of PDF content for signature verification."""
        return hashlib.sha256(pdf_bytes).hexdigest()

    @staticmethod
    def _generate_html(
        invoice: Invoice,
        clinic: "Clinic",
        is_preview: bool,
        locale: str,
        extra_pdf_data: dict | None = None,
        total_paid: Decimal = Decimal("0"),
        balance_due: Decimal | None = None,
    ) -> str:
        """Generate HTML content for the invoice."""
        extra = extra_pdf_data or {}
        # Label overrides from a country compliance hook (e.g. India GST
        # renames "VAT"/"Tax" to "GST"). Only known flat string labels may
        # be overridden — a hook can neither add new keys nor clobber the
        # nested ``status`` dict.
        label_overrides = extra.get("label_overrides") or {}
        labels = InvoicePDFService._get_labels(locale)
        labels.update(
            {
                k: v
                for k, v in label_overrides.items()
                if isinstance(labels.get(k), str) and isinstance(v, str)
            }
        )

        # Determine if this is a credit note
        is_credit_note = invoice.credit_note_for_id is not None

        # Format currency from clinic.currency, locale derived from language.
        money_locale = _LOCALE_BY_LANG.get(locale, "es_ES")

        def format_currency(amount: Decimal) -> str:
            return _fmt_currency(amount, clinic.currency, locale=money_locale)

        def format_vat_rate(rate: float) -> str:
            # Same locale-aware separators as the amounts — "0.0%" next to
            # "0,00 €" read as two different documents (#204). Babel drops
            # trailing zeros: 21 → "21%", 8.5 → "8,5%" (es).
            return f"{_babel_format_decimal(rate, locale=money_locale)}%"

        # Per-line annotations from a country compliance hook (e.g. the
        # India GST SAC code), keyed by ``str(item.id)``. Plain strings —
        # billing escapes them, hooks never send HTML.
        item_annotations = extra.get("item_annotations") or {}

        # Build items table rows
        items_html = ""
        for i, item in enumerate(invoice.items, 1):
            annotations_html = "".join(
                f'<br><small class="code">{escape(str(text))}</small>'
                for text in item_annotations.get(str(item.id)) or []
            )
            tooth_info = ""
            if item.tooth_number:
                tooth_info = f"#{item.tooth_number}"
                if item.surfaces:
                    tooth_info += f" ({', '.join(item.surfaces)})"

            items_html += f"""
            <tr>
                <td class="number">{i}</td>
                <td class="description">
                    {item.description}
                    {f'<br><small class="code">{item.internal_code}</small>' if item.internal_code else ""}
                    {f'<br><small class="tooth">{tooth_info}</small>' if tooth_info else ""}
                    {annotations_html}
                </td>
                <td class="quantity">{item.quantity}</td>
                <td class="price">{format_currency(item.unit_price)}</td>
                {f'<td class="discount">{format_currency(item.line_discount)}</td>' if item.line_discount else '<td class="discount">-</td>'}
                <td class="vat">{format_vat_rate(item.vat_rate)}</td>
                <td class="total">{format_currency(item.line_total)}</td>
            </tr>
            """

        # Footer timestamp: real generation time in the clinic's timezone —
        # date.today() rendered a date through %H:%M, so it always read
        # "00:00" (#204).
        try:
            clinic_tz = ZoneInfo(clinic.timezone or "UTC")
        except (KeyError, ValueError):
            clinic_tz = UTC
        generated_at = format_pdf_datetime(datetime.now(clinic_tz), locale)

        # Status badge
        status_label = labels["status"].get(invoice.status, invoice.status)

        # Watermark for preview or draft
        watermark_style = ""
        watermark_html = ""
        if is_preview or invoice.status == "draft":
            watermark_style = """
            .watermark {
                position: fixed;
                top: 50%;
                left: 50%;
                transform: translate(-50%, -50%) rotate(-45deg);
                font-size: 120px;
                color: rgba(200, 200, 200, 0.3);
                z-index: 1000;
                pointer-events: none;
            }
            """
            watermark_html = f'<div class="watermark">{labels["draft"]}</div>'

        # Patient info
        patient_name = ""
        if invoice.patient:
            patient_name = f"{invoice.patient.first_name} {invoice.patient.last_name}"

        # Billing block. Issued documents print their frozen snapshot; a
        # draft has none yet, so it shows what issuing will snapshot from
        # the patient (#1103).
        billing_name = invoice.billing_name
        billing_tax_id = invoice.billing_tax_id
        billing_address = invoice.billing_address
        if invoice.status == "draft" and billing_name is None and invoice.patient:
            snapshot = patient_billing_snapshot(
                invoice.patient, national_id_is_tax_id=clinic_national_id_is_tax_id(clinic)
            )
            billing_name = snapshot["billing_name"]
            billing_tax_id = snapshot["billing_tax_id"]
            billing_address = snapshot["billing_address"]
        billing_name = billing_name or ""

        # Dates in the locale's own order and separators (#1180).
        issue_date = format_pdf_date(invoice.issue_date, locale) if invoice.issue_date else "-"
        due_date = format_pdf_date(invoice.due_date, locale) if invoice.due_date else "-"
        # Payment terms only make sense while something is still owed (#204).
        payment_terms_html = (
            f'<div class="payment-info"><strong>{labels["payment_terms"]}:</strong> '
            f"{invoice.payment_term_days} {labels['days']}</div>"
            if balance_due is not None and balance_due > 0
            else ""
        )

        # Clinic billing settings (#755): the registry namespaces the
        # values under "billing" in the clinic JSONB; free text is
        # escaped (multiline kept via white-space: pre-line).
        billing_ns = (clinic.settings or {}).get("billing")
        billing_ns = billing_ns if isinstance(billing_ns, dict) else {}
        bank_account_info = InvoicePDFService._settings_text(billing_ns, "bank_account_info")
        bank_info_html = (
            f'<div class="payment-info"><strong>{labels["bank_account"]}:</strong>'
            f'<div class="settings-text">{escape(bank_account_info)}</div></div>'
            if bank_account_info
            else ""
        )
        invoice_footer_text = InvoicePDFService._settings_text(billing_ns, "invoice_footer_text")
        invoice_footer_html = (
            f'<div class="settings-footer">{escape(invoice_footer_text)}</div>'
            if invoice_footer_text
            else ""
        )

        # Document title
        doc_title = labels["credit_note"] if is_credit_note else labels["invoice"]
        doc_number = invoice.invoice_number or labels["draft"]

        # Credit note reference
        credit_note_ref_html = ""
        if is_credit_note and invoice.credit_note_for:
            ref_number = invoice.credit_note_for.invoice_number or "-"
            credit_note_ref_html = f"""
            <div class="credit-note-ref">
                <strong>{labels["credit_note_for"]}:</strong> {ref_number}
            </div>
            """

        # Compliance QR (e.g. AEAT VERI*FACTU). Country-agnostic block:
        # the country compliance hook supplies the base64 PNG via
        # ``extra_pdf_data['compliance_qr_png_b64']``. Sized 32 mm and
        # placed top-right per AEAT geometry; we render it as a sibling
        # of ``.invoice-info`` so it does not push the layout.
        qr_b64 = extra.get("compliance_qr_png_b64") or extra.get("verifactu_qr_png_b64")
        qr_label = extra.get("compliance_qr_label") or "VERI*FACTU"
        issuer = InvoicePDFService._issuer_header(clinic, labels)
        qr_block_html = ""
        if qr_b64:
            qr_block_html = f"""
            <div class="compliance-qr">
                <img src="data:image/png;base64,{qr_b64}" alt="{qr_label}" />
                <div class="compliance-qr-label">{qr_label}</div>
            </div>
            """

        # Legal notices appended by compliance hooks (e.g. "Factura
        # verificable en VERI*FACTU"). Rendered after the notes section.
        legal_notices = extra.get("legal_notices") or []
        legal_notices_html = ""
        if legal_notices:
            items_li = "".join(f"<li>{escape(str(notice))}</li>" for notice in legal_notices)
            legal_notices_html = f"""
            <div class="legal-notices">
                <ul>{items_li}</ul>
            </div>
            """

        # Compliance section (e.g. India GST breakdown) — structured data
        # from a country compliance hook's ``enhance_pdf_data``:
        # ``{"title": str, "rows": [{"label", "value", "amount"?}], "hint"?}``.
        # Billing renders and escapes it here; hooks never hand raw HTML
        # across the module boundary (row values include user-entered tax
        # ids and trade names).
        compliance_section = extra.get("compliance_section") or {}
        compliance_section_html = ""
        if compliance_section:
            comp_rows_html = ""
            for row in compliance_section.get("rows", []):
                row_cls = "gst-row gst-amount-row" if row.get("amount") else "gst-row"
                value_cls = "gst-value gst-amount" if row.get("amount") else "gst-value"
                comp_rows_html += (
                    f'<div class="{row_cls}">'
                    f'<span class="gst-label">{escape(str(row.get("label", "")))}</span>'
                    f'<span class="{value_cls}">{escape(str(row.get("value", "")))}</span>'
                    f"</div>"
                )
            hint = compliance_section.get("hint")
            if hint:
                comp_rows_html += f'<div class="gst-hint">{escape(str(hint))}</div>'
            section_title = escape(str(compliance_section.get("title", "")))
            compliance_section_html = f"""
            <div class="gst-section">
                <div class="section-title">{section_title}</div>
                <div class="gst-grid">
                    {comp_rows_html}
                </div>
            </div>
            """

        # Build HTML
        rtl_attr = ' dir="rtl"' if locale in RTL_LOCALES else ""
        html = f"""
        <!DOCTYPE html>
        <html lang="{locale}"{rtl_attr}>
        <head>
            <meta charset="UTF-8">
            <title>{doc_title} {doc_number}</title>
            <style>
                * {{
                    margin: 0;
                    padding: 0;
                    box-sizing: border-box;
                }}
                body {{
                    font-family: 'Noto Sans', 'Helvetica Neue', Arial, 'Noto Sans CJK SC', 'Noto Sans Tamil', 'Noto Sans Telugu', 'Noto Sans Devanagari', 'Noto Sans Arabic', sans-serif;
                    font-size: 11pt;
                    line-height: 1.4;
                    color: #333;
                    padding: 20mm;
                }}
                {watermark_style}
                .header {{
                    display: flex;
                    justify-content: space-between;
                    margin-bottom: 30px;
                    padding-bottom: 20px;
                    border-bottom: 2px solid #2563eb;
                }}
                .clinic-info {{
                    max-width: 60%;
                }}
                .clinic-logo {{
                    display: block;
                    max-height: 20mm;
                    max-width: 55mm;
                    margin-bottom: 6px;
                }}
                .clinic-name {{
                    font-size: 18pt;
                    font-weight: bold;
                    color: #1e40af;
                    margin-bottom: 5px;
                }}
                .clinic-details {{
                    font-size: 9pt;
                    color: #666;
                }}
                .invoice-info {{
                    text-align: right;
                }}
                .invoice-number {{
                    font-size: 14pt;
                    font-weight: bold;
                    color: #1e40af;
                }}
                .invoice-meta {{
                    font-size: 9pt;
                    color: #666;
                    margin-top: 5px;
                }}
                .status-badge {{
                    display: inline-block;
                    padding: 3px 10px;
                    border-radius: 12px;
                    font-size: 9pt;
                    font-weight: bold;
                    text-transform: uppercase;
                    margin-top: 8px;
                }}
                .status-draft {{ background: #e5e7eb; color: #374151; }}
                .status-issued {{ background: #dbeafe; color: #1e40af; }}
                .status-partial {{ background: #fef3c7; color: #92400e; }}
                .status-paid {{ background: #d1fae5; color: #065f46; }}
                .status-cancelled {{ background: #fee2e2; color: #991b1b; }}
                .status-voided {{ background: #e5e7eb; color: #6b7280; }}

                .credit-note-ref {{
                    margin-top: 10px;
                    padding: 8px 12px;
                    background: #fef3c7;
                    border-radius: 6px;
                    font-size: 10pt;
                }}

                .section {{
                    margin-bottom: 25px;
                }}
                .section-title {{
                    font-size: 11pt;
                    font-weight: bold;
                    color: #1e40af;
                    margin-bottom: 10px;
                    padding-bottom: 5px;
                    border-bottom: 1px solid #e5e7eb;
                }}
                .billing-info {{
                    display: flex;
                    gap: 40px;
                }}
                .info-group {{
                    min-width: 200px;
                }}
                .info-label {{
                    font-size: 9pt;
                    color: #666;
                    margin-bottom: 2px;
                }}
                .info-value {{
                    font-weight: 500;
                }}

                table {{
                    width: 100%;
                    border-collapse: collapse;
                    margin-bottom: 20px;
                }}
                th {{
                    background: #f3f4f6;
                    padding: 10px 8px;
                    text-align: start;
                    font-size: 9pt;
                    font-weight: 600;
                    color: #374151;
                    border-bottom: 2px solid #e5e7eb;
                }}
                td {{
                    padding: 10px 8px;
                    border-bottom: 1px solid #e5e7eb;
                    vertical-align: top;
                }}
                tr:last-child td {{
                    border-bottom: none;
                }}
                .number {{ width: 30px; text-align: center; }}
                .description {{ width: auto; }}
                .quantity {{ width: 50px; text-align: center; }}
                .price {{ width: 90px; text-align: end; }}
                .discount {{ width: 80px; text-align: end; color: #059669; }}
                .vat {{ width: 50px; text-align: center; }}
                .total {{ width: 100px; text-align: end; font-weight: 500; }}
                .code {{ color: #6b7280; }}
                .tooth {{ color: #9ca3af; }}

                .totals {{
                    float: right;
                    width: 320px;
                    margin-top: 20px;
                }}
                .totals table {{
                    margin-bottom: 0;
                }}
                .totals td {{
                    padding: 6px 8px;
                    border-bottom: none;
                }}
                .totals .label {{
                    text-align: left;
                    color: #666;
                }}
                .totals .value {{
                    text-align: right;
                    font-weight: 500;
                }}
                .totals .grand-total {{
                    font-size: 14pt;
                    font-weight: bold;
                    color: #1e40af;
                    border-top: 2px solid #1e40af;
                    padding-top: 10px;
                }}
                .totals .balance-due {{
                    font-size: 12pt;
                    font-weight: bold;
                    color: #dc2626;
                }}
                .totals .paid {{
                    color: #059669;
                }}

                .notes-section {{
                    clear: both;
                    padding-top: 30px;
                    margin-top: 30px;
                    border-top: 1px solid #e5e7eb;
                }}
                .notes-content {{
                    background: #f9fafb;
                    padding: 15px;
                    border-radius: 8px;
                    font-size: 10pt;
                    color: #4b5563;
                }}

                .payment-info {{
                    margin-top: 20px;
                    padding: 15px;
                    background: #eff6ff;
                    border-radius: 8px;
                    font-size: 10pt;
                }}
                .payment-info strong {{
                    color: #1e40af;
                }}
                .payment-info .settings-text {{
                    margin-top: 6px;
                    white-space: pre-line;
                }}

                .settings-footer {{
                    margin-top: 20px;
                    font-size: 8pt;
                    color: #6b7280;
                    text-align: center;
                    white-space: pre-line;
                }}

                .footer {{
                    position: fixed;
                    bottom: 15mm;
                    left: 20mm;
                    right: 20mm;
                    font-size: 8pt;
                    color: #9ca3af;
                    text-align: center;
                    border-top: 1px solid #e5e7eb;
                    padding-top: 10px;
                }}

                .compliance-qr {{
                    position: absolute;
                    top: 20mm;
                    right: 20mm;
                    text-align: center;
                    width: 32mm;
                }}
                .compliance-qr img {{
                    width: 32mm;
                    height: 32mm;
                    display: block;
                }}
                .compliance-qr-label {{
                    margin-top: 2mm;
                    font-size: 7pt;
                    font-weight: bold;
                    letter-spacing: 0.5px;
                    color: #111;
                }}

                .legal-notices {{
                    margin-top: 16px;
                    font-size: 8pt;
                    color: #6b7280;
                }}
                .legal-notices ul {{
                    list-style: none;
                    padding: 0;
                }}
                .legal-notices li {{
                    margin-bottom: 4px;
                }}

                .gst-section {{
                    clear: both;
                    margin-top: 24px;
                    padding: 16px;
                    background: #f0fdf4;
                    border: 1px solid #bbf7d0;
                    border-radius: 8px;
                }}
                .gst-section .section-title {{
                    font-size: 11pt;
                    font-weight: bold;
                    color: #065f46;
                    margin-bottom: 12px;
                    padding-bottom: 6px;
                    border-bottom: 1px solid #bbf7d0;
                }}
                .gst-grid {{
                    display: grid;
                    gap: 6px;
                }}
                .gst-row {{
                    display: flex;
                    justify-content: space-between;
                    align-items: baseline;
                    font-size: 10pt;
                }}
                .gst-label {{
                    color: #6b7280;
                }}
                .gst-value {{
                    font-weight: 500;
                    color: #1f2937;
                }}
                .gst-amount {{
                    font-variant-numeric: tabular-nums;
                    text-align: right;
                }}
                .gst-amount-row {{
                    padding-left: 16px;
                }}
                .gst-hint {{
                    margin-top: 8px;
                    padding-top: 8px;
                    border-top: 1px solid #d1fae5;
                    font-size: 8pt;
                    color: #6b7280;
                }}

                @media print {{
                    body {{ padding: 0; }}
                    .footer {{ position: fixed; }}
                }}
            </style>
        </head>
        <body>
            {watermark_html}
            {qr_block_html}

            <div class="header">
                <div class="clinic-info">
                    {issuer["logo_html"]}
                    <div class="clinic-name">{issuer["name"]}</div>
                    <div class="clinic-details">{issuer["details"]}</div>
                </div>
                <div class="invoice-info">
                    <div class="invoice-number">{doc_title} {doc_number}</div>
                    <div class="invoice-meta">
                        {labels["issue_date"]}: {issue_date}<br>
                        {labels["due_date"]}: {due_date}
                    </div>
                    <span class="status-badge status-{invoice.status}">{status_label}</span>
                    {credit_note_ref_html}
                </div>
            </div>

            <div class="section">
                <div class="section-title">{labels["billing_info"]}</div>
                <div class="billing-info">
                    <div class="info-group">
                        <div class="info-label">{labels["billing_name"]}</div>
                        <div class="info-value">{billing_name}</div>
                        {
            f'<div class="info-label" style="margin-top: 8px;">{labels["tax_id"]}</div><div class="info-value">{billing_tax_id}</div>'
            if billing_tax_id
            else ""
        }
                    </div>
                    <div class="info-group">
                        <div class="info-label">{labels["address"]}</div>
                        <div class="info-value">{
            InvoicePDFService._format_address(billing_address)
        }</div>
                    </div>
                    {
            f'''
                    <div class="info-group">
                        <div class="info-label">{labels["patient"]}</div>
                        <div class="info-value">{patient_name}</div>
                    </div>
                    '''
            if patient_name and patient_name != billing_name
            else ""
        }
                </div>
            </div>

            <div class="section">
                <div class="section-title">{labels["items"]}</div>
                <table>
                    <thead>
                        <tr>
                            <th class="number">#</th>
                            <th class="description">{labels["description"]}</th>
                            <th class="quantity">{labels["qty"]}</th>
                            <th class="price">{labels["unit_price"]}</th>
                            <th class="discount">{labels["discount"]}</th>
                            <th class="vat">{labels["vat"]}</th>
                            <th class="total">{labels["total"]}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {items_html}
                    </tbody>
                </table>

                <div class="totals">
                    <table>
                        <tr>
                            <td class="label">{labels["subtotal"]}:</td>
                            <td class="value">{format_currency(invoice.subtotal)}</td>
                        </tr>
                        {
            f'''
                        <tr>
                            <td class="label">{labels["total_discount"]}:</td>
                            <td class="value discount">{format_currency(-invoice.total_discount)}</td>
                        </tr>
                        '''
            if invoice.total_discount
            else ""
        }
                        <tr>
                            <td class="label">{labels["tax"]}:</td>
                            <td class="value">{format_currency(invoice.total_tax)}</td>
                        </tr>
                        <tr>
                            <td class="label grand-total">{labels["grand_total"]}:</td>
                            <td class="value grand-total">{format_currency(invoice.total)}</td>
                        </tr>
                        {
            f'''
                        <tr>
                            <td class="label paid">{labels["total_paid"]}:</td>
                            <td class="value paid">{format_currency(total_paid)}</td>
                        </tr>
                        '''
            if total_paid > 0
            else ""
        }
                        {
            f'''
                        <tr>
                            <td class="label balance-due">{labels["balance_due"]}:</td>
                            <td class="value balance-due">{format_currency(balance_due if balance_due is not None else invoice.total)}</td>
                        </tr>
                        '''
            if (balance_due if balance_due is not None else invoice.total) > 0
            else ""
        }
                    </table>
                </div>
            </div>

            {
            f'''
            <div class="notes-section">
                <div class="section-title">{labels["notes"]}</div>
                <div class="notes-content">{invoice.public_notes}</div>
            </div>
            '''
            if invoice.public_notes
            else ""
        }

            {payment_terms_html}

            {bank_info_html}

            {compliance_section_html}

            {legal_notices_html}

            <div class="footer">
                {labels["generated_by"]} DentalPin | {generated_at}
            </div>
            {invoice_footer_html}
        </body>
        </html>
        """

        return html

    @staticmethod
    def _html_to_pdf(html_content: str) -> bytes:
        """Convert HTML to PDF.

        Uses WeasyPrint if available, otherwise returns HTML as fallback.
        """
        try:
            from weasyprint import HTML

            pdf_buffer = BytesIO()
            HTML(string=html_content).write_pdf(pdf_buffer)
            return pdf_buffer.getvalue()
        except ImportError:
            # WeasyPrint not installed, return HTML content
            # In production, WeasyPrint should be installed
            return html_content.encode("utf-8")

    @staticmethod
    def _get_labels(locale: str) -> dict:
        """Get localized labels for PDF."""
        labels_es = {
            "invoice": "Factura",
            "credit_note": "Factura Rectificativa",
            "credit_note_for": "Rectifica a",
            "draft": "BORRADOR",
            "issue_date": "Fecha emisión",
            "due_date": "Fecha vencimiento",
            "billing_info": "Datos de Facturación",
            "billing_name": "Nombre/Razón social",
            "tax_id": "NIF/CIF",
            "address": "Dirección",
            "patient": "Paciente",
            "items": "Conceptos",
            "description": "Descripción",
            "qty": "Cant.",
            "unit_price": "Precio Unit.",
            "discount": "Descuento",
            "vat": "IVA",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Descuento total",
            "tax": "IVA",
            "grand_total": "TOTAL",
            "total_paid": "Total pagado",
            "balance_due": "Pendiente",
            "notes": "Observaciones",
            "payment_terms": "Plazo de pago",
            "days": "días",
            "bank_account": "Datos bancarios",
            "generated_by": "Generado por",
            "status": {
                "draft": "Borrador",
                "issued": "Emitida",
                "partial": "Pago Parcial",
                "paid": "Pagada",
                "cancelled": "Cancelada",
                "voided": "Anulada",
            },
        }

        labels_zh_cn = {
            "invoice": "发票",
            "credit_note": "贷项通知单",
            "credit_note_for": "更正",
            "draft": "草稿",
            "issue_date": "开票日期",
            "due_date": "到期日",
            "billing_info": "账单信息",
            "billing_name": "姓名/公司",
            "tax_id": "税号",
            "address": "地址",
            "patient": "患者",
            "items": "项目",
            "description": "描述",
            "qty": "数量",
            "unit_price": "单价",
            "discount": "折扣",
            "vat": "增值税",
            "total": "合计",
            "subtotal": "小计",
            "total_discount": "折扣合计",
            "tax": "增值税",
            "grand_total": "总计",
            "total_paid": "已付金额",
            "balance_due": "应付余额",
            "notes": "备注",
            "payment_terms": "付款条件",
            "days": "天",
            "bank_account": "银行信息",
            "generated_by": "生成人",
            "status": {
                "draft": "草稿",
                "issued": "已开具",
                "partial": "部分付款",
                "paid": "已付款",
                "cancelled": "已取消",
                "voided": "已作废",
            },
        }
        labels_en = {
            "invoice": "Invoice",
            "credit_note": "Credit Note",
            "credit_note_for": "Corrects",
            "draft": "DRAFT",
            "issue_date": "Issue date",
            "due_date": "Due date",
            "billing_info": "Billing Information",
            "billing_name": "Name/Company",
            "tax_id": "Tax ID",
            "address": "Address",
            "patient": "Patient",
            "items": "Items",
            "description": "Description",
            "qty": "Qty",
            "unit_price": "Unit Price",
            "discount": "Discount",
            "vat": "VAT",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Total discount",
            "tax": "VAT",
            "grand_total": "TOTAL",
            "total_paid": "Total paid",
            "balance_due": "Balance due",
            "notes": "Notes",
            "payment_terms": "Payment terms",
            "days": "days",
            "bank_account": "Bank details",
            "generated_by": "Generated by",
            "status": {
                "draft": "Draft",
                "issued": "Issued",
                "partial": "Partial",
                "paid": "Paid",
                "cancelled": "Cancelled",
                "voided": "Voided",
            },
        }

        labels_ta = {
            "invoice": "விலைப்பட்டியல்",
            "credit_note": "இரத்து விலைப்பட்டியல்",
            "credit_note_for": "இதை இரத்து செய்கிறது",
            "draft": "வரைவு",
            "issue_date": "வெளியிட்ட தேதி",
            "due_date": "செலுத்த வேண்டிய தேதி",
            "billing_info": "பில்லிங் தகவல்",
            "billing_name": "பெயர் / நிறுவனம்",
            "tax_id": "வரிச் சான்றிதழ்",
            "address": "முகவரி",
            "patient": "நோயாளி",
            "items": "பொருட்கள்",
            "description": "விளக்கம்",
            "qty": "அளவு",
            "unit_price": "அலகு விலை",
            "discount": "தள்ளை",
            # Neutral "tax" wording — the GST terminology for Indian
            # clinics arrives via the india_gst hook's label_overrides,
            # never hardcoded in billing.
            "vat": "வரி",
            "total": "மொத்தம்",
            "subtotal": "உள்விலை",
            "total_discount": "மொத்த தள்ளை",
            "tax": "வரி",
            "grand_total": "மொத்தம்",
            "total_paid": "செலுத்தப்பட்டது",
            "balance_due": "நிலுவைத் தொகை",
            "notes": "குறிப்புகள்",
            "payment_terms": "கட்டண காலம்",
            "days": "நாட்கள்",
            "bank_account": "வங்கி விவரங்கள்",
            "generated_by": "உருவாக்கியது",
            "status": {
                "draft": "வரைவு",
                "issued": "வெளியிடப்பட்டது",
                "partial": "பகுதி பணம்",
                "paid": "செலுத்தப்பட்டது",
                "cancelled": "ரத்து செய்யப்பட்டது",
                "voided": "செல்லாதது",
            },
        }

        labels_te = {
            "invoice": "ఇన్‌వాయిస్",
            "credit_note": "క్రెడిట్ నోట్",
            "credit_note_for": "దీనికి క్రెడిట్ నోట్",
            "draft": "డ్రాఫ్ట్",
            "issue_date": "జారీ తేదీ",
            "due_date": "గడువు తేదీ",
            "billing_info": "బిల్లింగ్ సమాచారం",
            "billing_name": "పేరు / సంస్థ",
            "tax_id": "పన్ను ID",
            "address": "చిరునామా",
            "patient": "రోగి",
            "items": "అంశాలు",
            "description": "వివరణ",
            "qty": "పరిమాణం",
            "unit_price": "యూనిట్ ధర",
            "discount": "రాయితీ",
            # Neutral "tax" wording — GST terminology arrives via the
            # india_gst hook's label_overrides, as for Tamil.
            "vat": "పన్ను",
            "total": "మొత్తం",
            "subtotal": "ఉప మొత్తం",
            "total_discount": "మొత్తం రాయితీ",
            "tax": "పన్ను",
            "grand_total": "మొత్తం",
            "total_paid": "చెల్లించినది",
            "balance_due": "చెల్లించాల్సిన బకాయి",
            "notes": "గమనికలు",
            "payment_terms": "చెల్లింపు నిబంధనలు",
            "days": "రోజులు",
            "bank_account": "బ్యాంక్ వివరాలు",
            "generated_by": "రూపొందించినవారు",
            "status": {
                "draft": "డ్రాఫ్ట్",
                "issued": "జారీ చేయబడింది",
                "partial": "పాక్షికంగా చెల్లించబడింది",
                "paid": "చెల్లించబడింది",
                "cancelled": "రద్దు చేయబడింది",
                "voided": "చెల్లనిదిగా చేయబడింది",
            },
        }

        labels_hi = {
            "invoice": "चालान",
            "credit_note": "क्रेडिट नोट",
            "credit_note_for": "इस चालान को सुधारता है",
            "draft": "मसौदा",
            "issue_date": "जारी करने की तिथि",
            "due_date": "देय तिथि",
            "billing_info": "बिलिंग जानकारी",
            "billing_name": "नाम / संस्था",
            "tax_id": "कर पहचान संख्या",
            "address": "पता",
            "patient": "मरीज़",
            "items": "मदें",
            "description": "विवरण",
            "qty": "मात्रा",
            "unit_price": "इकाई मूल्य",
            "discount": "छूट",
            # Neutral "tax" wording — the GST terminology for Indian
            # clinics arrives via the india_gst hook's label_overrides,
            # never hardcoded in billing.
            "vat": "कर",
            "total": "कुल",
            "subtotal": "उप-योग",
            "total_discount": "कुल छूट",
            "tax": "कर",
            "grand_total": "कुल योग",
            "total_paid": "कुल भुगतान",
            "balance_due": "शेष देय राशि",
            "notes": "टिप्पणियाँ",
            "payment_terms": "भुगतान की शर्तें",
            "days": "दिन",
            "bank_account": "बैंक विवरण",
            "generated_by": "द्वारा तैयार",
            "status": {
                "draft": "मसौदा",
                "issued": "जारी",
                "partial": "आंशिक भुगतान",
                "paid": "भुगतान हो गया",
                "cancelled": "रद्द",
                "voided": "अमान्य",
            },
        }

        labels_fr = {
            "invoice": "Facture",
            "credit_note": "Avoir",
            "credit_note_for": "Avoir pour",
            "draft": "Brouillon",
            "issue_date": "Date d'émission",
            "due_date": "Date d'échéance",
            "billing_info": "Données de facturation",
            "billing_name": "Nom de facturation",
            "tax_id": "Identifiant fiscal",
            "address": "Adresse",
            "patient": "Patient",
            "items": "Lignes",
            "description": "Description",
            "qty": "Quantité",
            "unit_price": "Prix unitaire",
            "discount": "Remise",
            "vat": "TVA",
            "total": "Total",
            "subtotal": "Sous-total",
            "total_discount": "Remise totale",
            "tax": "Taxe",
            "grand_total": "TOTAL",
            "total_paid": "Total payé",
            "balance_due": "Montant dû",
            "notes": "Notes",
            "payment_terms": "Conditions de paiement",
            "days": "jours",
            "bank_account": "Coordonnées bancaires",
            "generated_by": "Créé par",
            "status": {
                "draft": "Brouillon",
                "issued": "Émise",
                "partial": "Partiellement payée",
                "paid": "Payée",
                "cancelled": "Annulée",
                "voided": "Annulée",
            },
        }

        labels_pt = {
            "invoice": "Fatura",
            "credit_note": "Nota de crédito",
            "credit_note_for": "Nota de crédito de",
            "draft": "Rascunho",
            "issue_date": "Data de emissão",
            "due_date": "Data de vencimento",
            "billing_info": "Dados de faturação",
            "billing_name": "Nome de faturação",
            "tax_id": "NIF",
            "address": "Morada",
            "patient": "Paciente",
            "items": "Linhas",
            "description": "Descrição",
            "qty": "Quantidade",
            "unit_price": "Preço unitário",
            "discount": "Desconto",
            "vat": "IVA",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Desconto total",
            "tax": "Imposto",
            "grand_total": "TOTAL",
            "total_paid": "Total pago",
            "balance_due": "Saldo em dívida",
            "notes": "Notas",
            "payment_terms": "Condições de pagamento",
            "days": "dias",
            "bank_account": "Dados bancários",
            "generated_by": "Criada por",
            "status": {
                "draft": "Rascunho",
                "issued": "Emitida",
                "partial": "Parcialmente paga",
                "paid": "Paga",
                "cancelled": "Cancelada",
                "voided": "Anulada",
            },
        }

        labels_pt_br = {
            "tax_id": "CPF/CNPJ",
            "address": "Endereço",
        }

        labels_de = {
            "invoice": "Rechnung",
            "credit_note": "Rechnungskorrektur",
            "credit_note_for": "Rechnungskorrektur zu",
            "draft": "Entwurf",
            "issue_date": "Ausstellungsdatum",
            "due_date": "Fälligkeitsdatum",
            "billing_info": "Rechnungsdaten",
            "billing_name": "Rechnungsname",
            "tax_id": "Steuernummer",
            "address": "Adresse",
            "patient": "Patient",
            "items": "Positionen",
            "description": "Beschreibung",
            "qty": "Menge",
            "unit_price": "Einzelpreis",
            "discount": "Rabatt",
            "vat": "MwSt.",
            "total": "Gesamt",
            "subtotal": "Zwischensumme",
            "total_discount": "Gesamtrabatt",
            "tax": "Steuer",
            "grand_total": "GESAMTBETRAG",
            "total_paid": "Gesamt bezahlt",
            "balance_due": "Offener Betrag",
            "notes": "Notizen",
            "payment_terms": "Zahlungsbedingungen",
            "days": "Tage",
            "bank_account": "Bankverbindung",
            "generated_by": "Erstellt von",
            "status": {
                "draft": "Entwurf",
                "issued": "Ausgestellt",
                "partial": "Teilweise bezahlt",
                "paid": "Bezahlt",
                "cancelled": "Storniert",
                "voided": "Annulliert",
            },
        }

        labels_hu = {
            "invoice": "Számla",
            "credit_note": "Helyesbítő számla",
            "credit_note_for": "Az eredeti számla",
            "draft": "Piszkozat",
            "issue_date": "Kiállítás dátuma",
            "due_date": "Fizetési határidő",
            "billing_info": "Számlázási adatok",
            "billing_name": "Számlázási név",
            "tax_id": "Adószám",
            "address": "Cím",
            "patient": "Páciens",
            "items": "Tételek",
            "description": "Megnevezés",
            "qty": "Mennyiség",
            "unit_price": "Egységár",
            "discount": "Kedvezmény",
            "vat": "Áfa",
            "total": "Összesen",
            "subtotal": "Részösszeg",
            "total_discount": "Összes kedvezmény",
            "tax": "Adó",
            "grand_total": "VÉGÖSSZEG",
            "total_paid": "Befizetett összeg",
            "balance_due": "Fizetendő összeg",
            "notes": "Megjegyzések",
            "payment_terms": "Fizetési feltételek",
            "days": "nap",
            "bank_account": "Bankszámla-információ",
            "generated_by": "Létrehozta",
            "status": {
                "draft": "Piszkozat",
                "issued": "Kiállítva",
                "partial": "Részben fizetve",
                "paid": "Fizetve",
                "cancelled": "Törölve",
                "voided": "Érvénytelenítve",
            },
        }

        labels_pl = {
            "invoice": "Faktura",
            "credit_note": "Faktura korygująca",
            "credit_note_for": "Korekta do",
            "draft": "Wersja robocza",
            "issue_date": "Data wystawienia",
            "due_date": "Termin płatności",
            "billing_info": "Dane do faktury",
            "billing_name": "Nazwa na fakturze",
            "tax_id": "NIP",
            "address": "Adres",
            "patient": "Pacjent",
            "items": "Pozycje",
            "description": "Opis",
            "qty": "Ilość",
            "unit_price": "Cena jednostkowa",
            "discount": "Rabat",
            "vat": "VAT",
            "total": "Razem",
            "subtotal": "Suma częściowa",
            "total_discount": "Suma rabatów",
            "tax": "Podatek",
            "grand_total": "RAZEM DO ZAPŁATY",
            "total_paid": "Zapłacono łącznie",
            "balance_due": "Do zapłaty",
            "notes": "Notatki",
            "payment_terms": "Warunki płatności",
            "days": "dni",
            "bank_account": "Dane bankowe",
            "generated_by": "Utworzone przez",
            "status": {
                "draft": "Wersja robocza",
                "issued": "Wystawiona",
                "partial": "Częściowo opłacona",
                "paid": "Opłacona",
                "cancelled": "Anulowana",
                "voided": "Unieważniona",
            },
        }

        labels_it = {
            "invoice": "Fattura",
            "credit_note": "Nota di credito",
            "credit_note_for": "Nota di credito per",
            "draft": "Bozza",
            "issue_date": "Data di emissione",
            "due_date": "Scadenza",
            "billing_info": "Dati di fatturazione",
            "billing_name": "Intestazione fattura",
            "tax_id": "Codice fiscale / P. IVA",
            "address": "Indirizzo",
            "patient": "Paziente",
            "items": "Voci",
            "description": "Descrizione",
            "qty": "Quantità",
            "unit_price": "Prezzo unitario",
            "discount": "Sconto",
            "vat": "IVA",
            "total": "Totale",
            "subtotal": "Subtotale",
            "total_discount": "Sconto totale",
            "tax": "Imposta",
            "grand_total": "TOTALE",
            "total_paid": "Totale pagato",
            "balance_due": "Saldo dovuto",
            "notes": "Note",
            "payment_terms": "Termini di pagamento",
            "days": "giorni",
            "bank_account": "Coordinate bancarie",
            "generated_by": "Creata da",
            "status": {
                "draft": "Bozza",
                "issued": "Emessa",
                "partial": "Parzialmente pagata",
                "paid": "Pagata",
                "cancelled": "Annullata",
                "voided": "Stornata",
            },
        }

        labels_ar = {
            "invoice": "فاتورة",
            "credit_note": "إشعار دائن",
            "credit_note_for": "إشعار دائن عن",
            "draft": "مسودة",
            "issue_date": "تاريخ الإصدار",
            "due_date": "تاريخ الاستحقاق",
            "billing_info": "بيانات الفوترة",
            "billing_name": "اسم الفوترة",
            "tax_id": "الرقم الضريبي",
            "address": "العنوان",
            "patient": "المريض",
            "items": "البنود",
            "description": "الوصف",
            "qty": "الكمية",
            "unit_price": "سعر الوحدة",
            "discount": "الخصم",
            "vat": "ضريبة القيمة المضافة",
            "total": "الإجمالي",
            "subtotal": "المجموع الفرعي",
            "total_discount": "إجمالي الخصم",
            "tax": "الضريبة",
            "grand_total": "المجموع الإجمالي",
            "total_paid": "إجمالي المدفوع",
            "balance_due": "الرصيد المستحق",
            "notes": "ملاحظات",
            "payment_terms": "شروط الدفع",
            "days": "أيام",
            "bank_account": "البيانات المصرفية",
            "generated_by": "أنشأها",
            "status": {
                "draft": "مسودة",
                "issued": "صادرة",
                "partial": "مدفوعة جزئيًا",
                "paid": "مدفوعة",
                "cancelled": "ملغاة",
                "voided": "ملغاة قانونًا",
            },
        }

        labels_fa = {
            "invoice": "فاکتور",
            "credit_note": "فاکتور برگشتی",
            "credit_note_for": "فاکتور برگشتی برای",
            "draft": "پیش‌نویس",
            "issue_date": "تاریخ صدور",
            "due_date": "تاریخ سررسید",
            "billing_info": "اطلاعات صورت‌حساب",
            "billing_name": "نام در صورت‌حساب",
            "tax_id": "شناسه مالیاتی",
            "address": "نشانی",
            "patient": "بیمار",
            "items": "اقلام",
            "description": "شرح",
            "qty": "تعداد",
            "unit_price": "قیمت واحد",
            "discount": "تخفیف",
            "vat": "مالیات بر ارزش افزوده",
            "total": "جمع",
            "subtotal": "جمع جزء",
            "total_discount": "جمع تخفیف",
            "tax": "مالیات",
            "grand_total": "جمع کل",
            "total_paid": "جمع پرداختی",
            "balance_due": "مانده قابل پرداخت",
            "notes": "یادداشت‌ها",
            "payment_terms": "شرایط پرداخت",
            "days": "روز",
            "bank_account": "اطلاعات بانکی",
            "generated_by": "تهیه‌شده توسط",
            "status": {
                "draft": "پیش‌نویس",
                "issued": "صادرشده",
                "partial": "پرداخت جزئی",
                "paid": "پرداخت‌شده",
                "cancelled": "لغوشده",
                "voided": "ابطال‌شده",
            },
        }

        if locale == "es":
            return labels_es
        if locale == "ta":
            return labels_ta
        if locale == "te":
            return labels_te
        if locale == "hi":
            return labels_hi
        if locale == "fr":
            return labels_fr
        if locale == "pt":
            return labels_pt
        if locale == "pt-BR":
            return {**labels_pt, **labels_pt_br}
        if locale == "de":
            return labels_de
        if locale == "hu":
            return labels_hu
        if locale == "pl":
            return labels_pl
        if locale == "it":
            return labels_it
        if locale == "ar":
            return labels_ar
        if locale == "fa":
            return labels_fa
        if locale == "zh-CN":
            return labels_zh_cn
        return labels_en
