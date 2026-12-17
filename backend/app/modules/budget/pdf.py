"""Budget PDF generation service."""

import asyncio
import hashlib
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from io import BytesIO
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.core.pdf_locales import LOCALE_BY_LANG as _LOCALE_BY_LANG
from app.core.pdf_locales import RTL_LOCALES, format_pdf_date, format_pdf_datetime
from app.core.utils.currency import format_currency as _fmt_currency

if TYPE_CHECKING:
    from app.core.auth.models import Clinic

from .models import Budget, BudgetSignature
from .pricing import allocate_global_discount, net_line_total

# Every UI locale renders (#441): labels are es/en with English as the
# fallback, but amounts and dates follow the viewer's own locale.


class BudgetPDFService:
    """Service for generating budget PDFs.

    MVP: Generates simple HTML-based PDF.
    Future: Integration with professional PDF templates.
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
        # The country is left out: a two-letter code ("ES") reads as noise on
        # a document that stays in the clinic's own country.
        return ", ".join(parts)

    @staticmethod
    async def generate_pdf(
        budget: Budget,
        clinic: "Clinic",
        is_preview: bool = False,
        locale: str = "es",
        signature: "BudgetSignature | None" = None,
    ) -> bytes:
        """Generate PDF for a budget.

        Args:
            budget: The budget to generate PDF for
            clinic: The clinic for branding
            is_preview: If True, adds DRAFT watermark
            locale: UI language; labels are es/en (English fallback)
            signature: Optional accepted signature. When set, the PDF
                replaces the empty patient signature line with the
                captured PNG (for ``signature_method='drawn'``) and
                appends an audit footer with signer name, date,
                channel and document hash. At acceptance, the caller
                hashes this rendering and stores the fingerprint on
                ``BudgetSignature.document_hash``.

        Returns:
            PDF content as bytes
        """
        # Generate HTML content
        html_content = BudgetPDFService._generate_html(
            budget, clinic, is_preview, locale, signature
        )

        # WeasyPrint is CPU-bound; offload to a thread so the event
        # loop keeps serving other requests while it renders.
        return await asyncio.to_thread(BudgetPDFService._html_to_pdf, html_content)

    @staticmethod
    def generate_pdf_hash(pdf_bytes: bytes) -> str:
        """Generate SHA-256 hash of PDF content for signature verification."""
        return hashlib.sha256(pdf_bytes).hexdigest()

    @staticmethod
    def _letterhead_overrides(clinic: "Clinic") -> dict:
        """Letterhead overrides saved by the documents module, or ``{}``."""
        settings = getattr(clinic, "settings", None)
        if not isinstance(settings, dict):
            return {}
        block = settings.get("documents") or {}
        letterhead = block.get("letterhead") if isinstance(block, dict) else None
        if not isinstance(letterhead, dict):
            return {}
        return {k: str(v) for k, v in letterhead.items() if isinstance(v, str) and v.strip()}

    @staticmethod
    def _render_signature_section(
        signature: "BudgetSignature | None",
        labels: dict,
        locale: str,
        clinic_tz: ZoneInfo | None = None,
    ) -> str:
        """Render the signature block — empty when no signature, with
        the captured PNG + audit footer otherwise."""
        if signature is None:
            return f"""
            <div class="signature-section">
                <div class="signature-box">
                    <div class="signature-line"></div>
                    <div class="signature-label">{labels["patient_signature"]}</div>
                </div>
                <div class="signature-box">
                    <div class="signature-line"></div>
                    <div class="signature-label">{labels["clinic_signature"]}</div>
                </div>
            </div>
            """

        # Resolve signature image. ``signature_method='drawn'`` carries
        # the PNG as a data URI under ``signature_data.png``. Other
        # methods (click_accept, external) just render the typed name
        # under the line.
        png_data = None
        if isinstance(signature.signature_data, dict):
            raw_png = signature.signature_data.get("png")
            if isinstance(raw_png, str) and raw_png.startswith("data:image"):
                png_data = raw_png

        # The column is timestamptz, so the value is UTC: render it in the
        # clinic's own zone or the audit line is an hour or two off the
        # moment the patient actually signed.
        signed_at_str = (
            format_pdf_datetime(signature.signed_at.astimezone(clinic_tz or UTC), locale)
            if signature.signed_at
            else "—"
        )
        method_key = signature.signature_method or "click_accept"
        method_label = labels.get(
            f"signature_method_{method_key}",
            labels.get("signature_method_click_accept", method_key),
        )
        signature_visual = (
            f'<img src="{png_data}" alt="" style="max-width: 100%; max-height: 80px;" />'
            if png_data
            else f'<div style="font-family: cursive; font-size: 14pt; '
            f'padding: 18px 0 4px; border-bottom: 1px solid #333;">'
            f"{signature.signed_by_name}</div>"
        )
        # Document hash is set by accept_budget after rendering once.
        # Render placeholder when missing (first-pass render).
        doc_hash_short = (signature.document_hash[:16] + "…") if signature.document_hash else "—"

        return f"""
        <div class="signature-section">
            <div class="signature-box signature-box-signed">
                <div class="signature-line">{signature_visual}</div>
                <div class="signature-label">{labels["patient_signature"]}</div>
                <div class="signature-meta">
                    <div><strong>{labels["signed_by"]}:</strong> {signature.signed_by_name}</div>
                    <div><strong>{labels["signed_at"]}:</strong> {signed_at_str}</div>
                    <div><strong>{labels["signature_method"]}:</strong> {method_label}</div>
                    <div class="signature-hash">
                        <strong>{labels["document_hash"]}:</strong> <code>{doc_hash_short}</code>
                    </div>
                </div>
            </div>
            <div class="signature-box">
                <div class="signature-line"></div>
                <div class="signature-label">{labels["clinic_signature"]}</div>
            </div>
        </div>
        """

    @staticmethod
    def _generate_html(
        budget: Budget,
        clinic: "Clinic",
        is_preview: bool,
        locale: str,
        signature: "BudgetSignature | None" = None,
    ) -> str:
        """Generate HTML content for the budget."""
        # Localized labels
        labels = BudgetPDFService._get_labels(locale)

        # Printed timestamps belong to the clinic, not to the server: the
        # columns are timestamptz (UTC) and the footer is "now" (#204, fixed
        # in billing/pdf.py at the time and missed here).
        try:
            clinic_tz = ZoneInfo(clinic.timezone or "UTC")
        except (KeyError, ValueError):
            clinic_tz = UTC
        created_at_str = format_pdf_date(budget.created_at.astimezone(clinic_tz), locale)
        generated_at = format_pdf_datetime(datetime.now(clinic_tz), locale)

        # Format currency from clinic.currency, locale derived from language.
        money_locale = _LOCALE_BY_LANG.get(locale, "es_ES")

        def format_currency(amount: Decimal) -> str:
            return _fmt_currency(amount, clinic.currency, locale=money_locale)

        # Build items table rows. Discount column = line + prorated global
        # share; total column = what the patient pays (issue #181).
        shares = allocate_global_discount(
            budget.global_discount_type, budget.global_discount_value, budget.items
        )
        rows = []
        for item, share in zip(budget.items, shares, strict=True):
            line_discount = (Decimal(str(item.line_discount)) + share).quantize(Decimal("0.01"))
            net_total = net_line_total(item, share)
            # Strike the line total only when the global discount share lowers
            # it, as the budget page and the public quote page do: line_total
            # is already after the line's own discount.
            line_total = Decimal(str(item.line_total))
            struck = f"<s>{format_currency(line_total)}</s><br>" if net_total < line_total else ""
            item_name = ""
            if item.catalog_item:
                item_name = item.catalog_item.names.get(locale, "")
                if not item_name:
                    # Fallback to first available name
                    item_name = next(iter(item.catalog_item.names.values()), "")

            # FDI tooth number in its own column; surfaces underneath.
            tooth_html = ""
            if item.tooth_number:
                tooth_html = f"{item.tooth_number}"
                if item.surfaces:
                    tooth_html += f'<div class="surfaces">{escape(", ".join(item.surfaces))}</div>'

            notes_html = f'<div class="item-notes">{escape(item.notes)}</div>' if item.notes else ""
            rows.append((line_discount, item_name, notes_html, tooth_html, item, struck, net_total))

        show_discount = any(row[0] for row in rows)
        show_tooth = any(row[3] for row in rows)
        items_html = ""
        for line_discount, item_name, notes_html, tooth_html, item, struck, net_total in rows:
            discount_cell = (
                f'<td class="discount">{"-" + format_currency(line_discount) if line_discount else ""}</td>'
                if show_discount
                else ""
            )
            tooth_cell = f'<td class="tooth">{tooth_html}</td>' if show_tooth else ""
            items_html += f"""
            <tr>
                <td class="description"><div class="item-name">{escape(item_name)}</div>{notes_html}</td>
                {tooth_cell}
                <td class="quantity">{item.quantity}</td>
                <td class="price">{format_currency(item.unit_price)}</td>
                {discount_cell}
                <td class="total">{struck}{format_currency(net_total)}</td>
            </tr>
            """

        # Status badge
        status_label = labels["status"].get(budget.status, budget.status)

        # Watermark for preview
        watermark_html = ""
        if is_preview or budget.status == "draft":
            watermark_html = f'<div class="watermark">{labels["draft"]}</div>'

        # Patient info
        patient_name = ""
        if budget.patient:
            patient_name = f"{budget.patient.first_name} {budget.patient.last_name}"

        # Professional info
        professional_name = ""
        if budget.assigned_professional:
            professional_name = f"{budget.assigned_professional.first_name} {budget.assigned_professional.last_name}"

        # Validity period
        valid_until = (
            format_pdf_date(budget.valid_until, locale)
            if budget.valid_until
            else labels["no_expiry"]
        )

        # Clinic identity: trade name big, legal name and tax id small, so the
        # quote says who is making the offer. Name, address, phone, email and
        # logo honour the documents letterhead (Settings > Billing > Document
        # letterhead), read from clinic.settings so budget needs no import
        # of the documents module; every key falls back to the clinic profile.
        letterhead = BudgetPDFService._letterhead_overrides(clinic)
        native_name = getattr(clinic, "name", None) or "Dental Clinic"
        clinic_name = escape(letterhead.get("name") or native_name)
        legal_name = getattr(clinic, "legal_name", None)
        tax_id = getattr(clinic, "tax_id", None)
        identity = " · ".join(
            filter(
                None,
                [
                    escape(legal_name) if legal_name and legal_name != native_name else "",
                    f"{labels['tax_id']} {escape(tax_id)}" if tax_id else "",
                ],
            )
        )
        address = escape(
            letterhead.get("address")
            or BudgetPDFService._format_address(getattr(clinic, "address", None))
        )
        contact = escape(
            " · ".join(
                filter(
                    None,
                    [
                        letterhead.get("phone") or getattr(clinic, "phone", None),
                        letterhead.get("email") or getattr(clinic, "email", None),
                    ],
                )
            )
        )
        clinic_lines = "".join(
            f"<div>{line}</div>" for line in (identity, address, contact) if line
        )
        # Only an inline image: a URL here would make the renderer fetch it.
        logo = letterhead.get("logo") or ""
        logo_html = (
            f'<img class="clinic-logo" src="{escape(logo)}" alt="" />'
            if logo.startswith("data:image/")
            else ""
        )

        def info_cell(label: str, value: str) -> str:
            return f'<td><div class="info-label">{label}</div><div class="info-value">{value}</div></td>'

        info_cells = info_cell(labels["patient"], escape(patient_name))
        if professional_name:
            info_cells += info_cell(labels["professional"], escape(professional_name))
        info_cells += info_cell(labels["date"], created_at_str)
        info_cells += info_cell(labels["valid_until"], valid_until)

        discount_row = (
            f"""
                <tr>
                    <td class="label">{labels["total_discount"]}</td>
                    <td class="value">-{format_currency(budget.total_discount)}</td>
                </tr>"""
            if budget.total_discount
            else ""
        )
        tax_row = (
            f"""
                <tr>
                    <td class="label">{labels["tax"]}</td>
                    <td class="value">{format_currency(budget.total_tax)}</td>
                </tr>"""
            if budget.total_tax
            else ""
        )
        # A lone subtotal equal to the total is noise: show it only when
        # something (discount, tax) sits between them.
        subtotal_row = (
            f"""
                <tr>
                    <td class="label">{labels["subtotal"]}</td>
                    <td class="value">{format_currency(budget.subtotal)}</td>
                </tr>"""
            if discount_row or tax_row
            else ""
        )

        notes_html = (
            f"""
            <div class="notes-section">
                <div class="section-title">{labels["notes"]}</div>
                <div class="notes-content">{escape(budget.patient_notes)}</div>
            </div>
            """
            if budget.patient_notes
            else ""
        )

        # RTL_LOCALES (Arabic, Persian) mirror the whole document; every other host locale is
        # left-to-right (#485, same treatment as the invoice in #484).
        rtl_attr = ' dir="rtl"' if locale in RTL_LOCALES else ""

        accent = "#1e3a5f"

        # Build HTML
        html = f"""
        <!DOCTYPE html>
        <html lang="{locale}"{rtl_attr}>
        <head>
            <meta charset="UTF-8">
            <title>{labels["budget"]} {budget.budget_number}</title>
            <style>
                * {{
                    margin: 0;
                    padding: 0;
                    box-sizing: border-box;
                }}
                body {{
                    /* Noto Sans first: the image ships it (fonts-noto-core) but
                       not Helvetica or Arial, so Latin text used to fall
                       through to the CJK face's Latin glyphs, with no real bold.
                       Scripts Noto Sans lacks fall back along the list. */
                    font-family: 'Noto Sans', 'Helvetica Neue', Arial, 'Noto Sans CJK SC', 'Noto Sans Tamil', 'Noto Sans Telugu', 'Noto Sans Devanagari', 'Noto Sans Arabic', sans-serif;
                    font-size: 10pt;
                    line-height: 1.45;
                    color: #1f2937;
                }}
                .watermark {{
                    position: fixed;
                    top: 45%;
                    left: 50%;
                    transform: translate(-50%, -50%) rotate(-35deg);
                    font-size: 90pt;
                    font-weight: bold;
                    letter-spacing: 6pt;
                    color: rgba(30, 58, 95, 0.06);
                    z-index: -1;
                }}
                .header {{
                    width: 100%;
                    border-collapse: collapse;
                    margin-bottom: 18pt;
                }}
                .header td {{
                    vertical-align: top;
                    padding: 0 0 12pt;
                    border-bottom: 2pt solid {accent};
                }}
                .clinic-logo {{
                    display: block;
                    max-height: 20mm;
                    max-width: 55mm;
                    margin-bottom: 6pt;
                }}
                .clinic-name {{
                    font-size: 17pt;
                    font-weight: bold;
                    color: {accent};
                    line-height: 1.2;
                    margin-bottom: 4pt;
                }}
                .clinic-details {{
                    font-size: 8.5pt;
                    color: #4b5563;
                    line-height: 1.5;
                }}
                .doc-info {{
                    text-align: end;
                    width: 40%;
                }}
                .doc-title {{
                    font-size: 9pt;
                    font-weight: bold;
                    letter-spacing: 1.5pt;
                    text-transform: uppercase;
                    color: #6b7280;
                }}
                .doc-number {{
                    font-size: 15pt;
                    font-weight: bold;
                    color: #111827;
                    line-height: 1.3;
                }}
                .doc-meta {{
                    font-size: 8.5pt;
                    color: #6b7280;
                }}
                .status-badge {{
                    display: inline-block;
                    padding: 1pt 7pt;
                    border-radius: 8pt;
                    font-size: 7.5pt;
                    font-weight: bold;
                    text-transform: uppercase;
                    letter-spacing: 0.5pt;
                    margin-top: 4pt;
                }}
                .status-draft {{ background: #e5e7eb; color: #374151; }}
                .status-sent {{ background: #dbeafe; color: #1e40af; }}
                .status-accepted {{ background: #d1fae5; color: #065f46; }}
                .status-rejected {{ background: #fee2e2; color: #991b1b; }}
                .status-expired {{ background: #fef3c7; color: #92400e; }}

                .info {{
                    width: 100%;
                    border-collapse: collapse;
                    background: #f3f5f8;
                    margin-bottom: 20pt;
                }}
                .info td {{
                    padding: 8pt 10pt;
                    vertical-align: top;
                }}
                .info-label {{
                    font-size: 7.5pt;
                    text-transform: uppercase;
                    letter-spacing: 0.6pt;
                    color: #6b7280;
                }}
                .info-value {{
                    font-size: 10pt;
                    font-weight: bold;
                    color: #111827;
                }}

                .items {{
                    width: 100%;
                    border-collapse: collapse;
                }}
                .items th {{
                    padding: 0 6pt 5pt;
                    /* Logical, not physical: in a right-to-left document a physical
                       ``left`` puts the header at the opposite edge of a
                       wide column from its own cells (#485). */
                    text-align: start;
                    font-size: 7.5pt;
                    font-weight: bold;
                    text-transform: uppercase;
                    letter-spacing: 0.6pt;
                    color: #6b7280;
                    border-bottom: 1pt solid #9ca3af;
                }}
                .items td {{
                    padding: 7pt 6pt;
                    border-bottom: 0.5pt solid #e5e7eb;
                    vertical-align: top;
                }}
                .items tr {{
                    break-inside: avoid;
                }}
                .items .description {{ width: auto; }}
                .item-name {{ font-weight: bold; color: #111827; }}
                .item-notes {{ font-size: 8.5pt; color: #6b7280; }}
                .items .tooth {{ width: 50pt; text-align: center; }}
                .surfaces {{ font-size: 8pt; color: #6b7280; }}
                .items .quantity {{ width: 38pt; text-align: center; }}
                .items .price {{ width: 70pt; text-align: end; white-space: nowrap; }}
                .items .discount {{ width: 66pt; text-align: end; white-space: nowrap; }}
                .items td.discount {{ color: #047857; }}
                .items .total {{ width: 76pt; text-align: end; white-space: nowrap; font-weight: bold; }}
                .items .total s {{ font-size: 8pt; font-weight: normal; color: #9ca3af; text-decoration: line-through; }}

                .summary {{
                    break-inside: avoid;
                    margin-top: 14pt;
                }}
                .totals {{
                    margin-inline-start: auto;
                    width: 220pt;
                    border-collapse: collapse;
                }}
                .totals td {{
                    padding: 3pt 6pt;
                }}
                .totals .label {{
                    text-align: start;
                    color: #4b5563;
                }}
                .totals .value {{
                    text-align: end;
                    white-space: nowrap;
                }}
                .totals .grand-total td {{
                    background: {accent};
                    color: #ffffff;
                    font-size: 13pt;
                    font-weight: bold;
                    padding: 7pt 8pt;
                }}

                .notes-section {{
                    break-inside: avoid;
                    margin-top: 20pt;
                }}
                .section-title {{
                    font-size: 7.5pt;
                    font-weight: bold;
                    text-transform: uppercase;
                    letter-spacing: 0.6pt;
                    color: #6b7280;
                    margin-bottom: 4pt;
                }}
                .notes-content {{
                    border-inline-start: 2pt solid {accent};
                    padding: 2pt 0 2pt 10pt;
                    font-size: 9pt;
                    color: #374151;
                    white-space: pre-line;
                }}

                .signature-section {{
                    break-inside: avoid;
                    margin-top: 36pt;
                    display: flex;
                    gap: 30pt;
                }}
                .signature-box {{
                    flex: 1;
                }}
                .signature-line {{
                    border-bottom: 0.75pt solid #374151;
                    height: 60pt;
                    margin-bottom: 4pt;
                    display: flex;
                    align-items: flex-end;
                    justify-content: center;
                }}
                .signature-label {{
                    font-size: 8.5pt;
                    color: #4b5563;
                }}
                .signature-meta {{
                    margin-top: 8pt;
                    font-size: 7.5pt;
                    color: #475569;
                    line-height: 1.5;
                }}
                .signature-meta strong {{
                    color: #0f172a;
                }}
                .signature-hash code {{
                    font-family: ui-monospace, Menlo, Consolas, monospace;
                    font-size: 7pt;
                    color: #64748b;
                }}

                .footer {{
                    position: fixed;
                    bottom: -13mm;
                    left: 0;
                    right: 0;
                    font-size: 7.5pt;
                    color: #9ca3af;
                    border-top: 0.5pt solid #e5e7eb;
                    padding-top: 6pt;
                }}
                .page-number::after {{
                    content: " | {labels["page"]} " counter(page) " / " counter(pages);
                }}

                @page {{
                    size: A4;
                    margin: 18mm 18mm 26mm;
                }}
            </style>
        </head>
        <body>
            {watermark_html}

            <table class="header">
                <tr>
                    <td>
                        {logo_html}
                        <div class="clinic-name">{clinic_name}</div>
                        <div class="clinic-details">{clinic_lines}</div>
                    </td>
                    <td class="doc-info">
                        <div class="doc-title">{labels["budget"]}</div>
                        <div class="doc-number">{budget.budget_number}</div>
                        <div class="doc-meta">{labels["version"]} {budget.version}</div>
                        <span class="status-badge status-{budget.status}">{status_label}</span>
                    </td>
                </tr>
            </table>

            <table class="info">
                <tr>{info_cells}</tr>
            </table>

            <table class="items">
                <thead>
                    <tr>
                        <th class="description">{labels["description"]}</th>
                        {f'<th class="tooth">{labels["tooth"]}</th>' if show_tooth else ""}
                        <th class="quantity">{labels["qty"]}</th>
                        <th class="price">{labels["unit_price"]}</th>
                        {f'<th class="discount">{labels["discount"]}</th>' if show_discount else ""}
                        <th class="total">{labels["total"]}</th>
                    </tr>
                </thead>
                <tbody>
                    {items_html}
                </tbody>
            </table>

            <div class="summary">
                <table class="totals">
                    {subtotal_row}{discount_row}{tax_row}
                    <tr class="grand-total">
                        <td class="label">{labels["grand_total"]}</td>
                        <td class="value">{format_currency(budget.total)}</td>
                    </tr>
                </table>
            </div>

            {notes_html}

            {BudgetPDFService._render_signature_section(signature, labels, locale, clinic_tz)}

            <div class="footer">
                {labels["generated_by"]} DentalPin | {generated_at}<span class="page-number"></span>
            </div>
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
            "budget": "Presupuesto",
            "version": "Versión",
            "date": "Fecha",
            "draft": "BORRADOR",
            "patient_info": "Información del Paciente",
            "patient": "Paciente",
            "professional": "Profesional",
            "treatments": "Tratamientos",
            "description": "Descripción",
            "qty": "Cant.",
            "unit_price": "Precio Unit.",
            "discount": "Descuento",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Descuento total",
            "tax": "IVA",
            "grand_total": "TOTAL",
            "validity": "Validez",
            "from": "desde",
            "until": "hasta",
            "no_expiry": "sin fecha de caducidad",
            "notes": "Observaciones",
            "patient_signature": "Firma del Paciente",
            "clinic_signature": "Firma de la Clínica",
            "signed_by": "Firmado por",
            "signed_at": "Fecha de firma",
            "signature_method": "Canal",
            "signature_method_drawn": "Firma manuscrita",
            "signature_method_click_accept": "Aceptación digital",
            "signature_method_external": "Firma externa",
            "document_hash": "Hash del documento",
            "generated_by": "Generado por",
            "tax_id": "NIF/CIF",
            "tooth": "Pieza",
            "page": "Página",
            "valid_until": "Válido hasta",
            "status": {
                "draft": "Borrador",
                "sent": "Enviado",
                "accepted": "Aceptado",
                "in_progress": "En Progreso",
                "completed": "Completado",
                "invoiced": "Facturado",
                "rejected": "Rechazado",
                "expired": "Caducado",
                "cancelled": "Cancelado",
            },
        }

        labels_zh_cn = {
            "budget": "报价单",
            "version": "版本",
            "date": "日期",
            "draft": "草稿",
            "patient_info": "患者信息",
            "patient": "患者",
            "professional": "医生",
            "treatments": "治疗项目",
            "description": "描述",
            "qty": "数量",
            "unit_price": "单价",
            "discount": "折扣",
            "total": "合计",
            "subtotal": "小计",
            "total_discount": "折扣总额",
            "tax": "增值税",
            "grand_total": "总计",
            "validity": "有效期",
            "from": "自",
            "until": "至",
            "no_expiry": "无到期日",
            "notes": "备注",
            "patient_signature": "患者签名",
            "clinic_signature": "诊所签名",
            "signed_by": "签署人",
            "signed_at": "签署时间",
            "signature_method": "签署渠道",
            "signature_method_drawn": "手写签名",
            "signature_method_click_accept": "电子确认",
            "signature_method_external": "外部签名",
            "document_hash": "文档哈希",
            "generated_by": "生成人",
            "tax_id": "税号",
            "tooth": "牙位",
            "page": "页",
            "valid_until": "有效期至",
            "status": {
                "draft": "草稿",
                "sent": "已发送",
                "accepted": "已接受",
                "in_progress": "进行中",
                "completed": "已完成",
                "invoiced": "已开票",
                "rejected": "已拒绝",
                "expired": "已过期",
                "cancelled": "已取消",
            },
        }
        labels_en = {
            "budget": "Quote",
            "version": "Version",
            "date": "Date",
            "draft": "DRAFT",
            "patient_info": "Patient Information",
            "patient": "Patient",
            "professional": "Professional",
            "treatments": "Treatments",
            "description": "Description",
            "qty": "Qty",
            "unit_price": "Unit Price",
            "discount": "Discount",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Total discount",
            "tax": "VAT",
            "grand_total": "TOTAL",
            "validity": "Validity",
            "from": "from",
            "until": "until",
            "no_expiry": "no expiry date",
            "notes": "Notes",
            "patient_signature": "Patient Signature",
            "clinic_signature": "Clinic Signature",
            "signed_by": "Signed by",
            "signed_at": "Signed on",
            "signature_method": "Channel",
            "signature_method_drawn": "Handwritten signature",
            "signature_method_click_accept": "Digital acceptance",
            "signature_method_external": "External signature",
            "document_hash": "Document hash",
            "generated_by": "Generated by",
            "tax_id": "Tax ID",
            "tooth": "Tooth",
            "page": "Page",
            "valid_until": "Valid until",
            "status": {
                "draft": "Draft",
                "sent": "Sent",
                "accepted": "Accepted",
                "in_progress": "In Progress",
                "completed": "Completed",
                "invoiced": "Invoiced",
                "rejected": "Rejected",
                "expired": "Expired",
                "cancelled": "Cancelled",
            },
        }

        labels_fr = {
            "budget": "Devis",
            "version": "Version",
            "date": "Date",
            "draft": "BROUILLON",
            "patient_info": "Informations du patient",
            "patient": "Patient",
            "professional": "Praticien",
            "treatments": "Traitements",
            "description": "Description",
            "qty": "Quantité",
            "unit_price": "Prix unitaire",
            "discount": "Remise",
            "total": "Total",
            "subtotal": "Sous-total",
            "total_discount": "Remise totale",
            "tax": "TVA",
            "grand_total": "TOTAL",
            "validity": "Validité",
            "from": "du",
            "until": "au",
            "no_expiry": "sans date d'expiration",
            "notes": "Observations",
            "patient_signature": "Signature du patient",
            "clinic_signature": "Signature du cabinet",
            "signed_by": "Signé par",
            "signed_at": "Signé le",
            "signature_method": "Canal",
            "signature_method_drawn": "Signature manuscrite",
            "signature_method_click_accept": "Acceptation numérique",
            "signature_method_external": "Signature externe",
            "document_hash": "Empreinte du document",
            "generated_by": "Créé par",
            "tax_id": "Identifiant fiscal",
            "tooth": "Dent",
            "page": "Page",
            "valid_until": "Valable jusqu'au",
            "status": {
                "draft": "Brouillon",
                "sent": "Envoyé",
                "accepted": "Accepté",
                "in_progress": "En cours",
                "completed": "Terminé",
                "invoiced": "Facturé",
                "rejected": "Refusé",
                "expired": "Expiré",
                "cancelled": "Annulé",
            },
        }

        labels_pt = {
            "budget": "Orçamento",
            "version": "Versão",
            "date": "Data",
            "draft": "RASCUNHO",
            "patient_info": "Informação do paciente",
            "patient": "Paciente",
            "professional": "Profissional",
            "treatments": "Tratamentos",
            "description": "Descrição",
            "qty": "Quantidade",
            "unit_price": "Preço unitário",
            "discount": "Desconto",
            "total": "Total",
            "subtotal": "Subtotal",
            "total_discount": "Desconto total",
            "tax": "IVA",
            "grand_total": "TOTAL",
            "validity": "Validade",
            "from": "de",
            "until": "até",
            "no_expiry": "sem data de validade",
            "notes": "Observações",
            "patient_signature": "Assinatura do paciente",
            "clinic_signature": "Assinatura da clínica",
            "signed_by": "Assinado por",
            "signed_at": "Assinado em",
            "signature_method": "Canal",
            "signature_method_drawn": "Assinatura manuscrita",
            "signature_method_click_accept": "Aceitação digital",
            "signature_method_external": "Assinatura externa",
            "document_hash": "Hash do documento",
            "generated_by": "Criado por",
            "tax_id": "NIF / CNPJ",
            "tooth": "Dente",
            "page": "Página",
            "valid_until": "Válido até",
            "status": {
                "draft": "Rascunho",
                "sent": "Enviado",
                "accepted": "Aceite",
                "in_progress": "Em curso",
                "completed": "Concluído",
                "invoiced": "Faturado",
                "rejected": "Recusado",
                "expired": "Expirado",
                "cancelled": "Cancelado",
            },
        }

        labels_de = {
            "budget": "Kostenvoranschlag",
            "version": "Version",
            "date": "Datum",
            "draft": "ENTWURF",
            "patient_info": "Patientendaten",
            "patient": "Patient",
            "professional": "Behandler",
            "treatments": "Behandlungen",
            "description": "Beschreibung",
            "qty": "Menge",
            "unit_price": "Einzelpreis",
            "discount": "Rabatt",
            "total": "Gesamt",
            "subtotal": "Zwischensumme",
            "total_discount": "Gesamtrabatt",
            "tax": "MwSt.",
            "grand_total": "GESAMTBETRAG",
            "validity": "Gültigkeit",
            "from": "von",
            "until": "bis",
            "no_expiry": "ohne Ablaufdatum",
            "notes": "Anmerkungen",
            "patient_signature": "Unterschrift des Patienten",
            "clinic_signature": "Unterschrift der Praxis",
            "signed_by": "Unterschrieben von",
            "signed_at": "Unterschrieben am",
            "signature_method": "Kanal",
            "signature_method_drawn": "Handschriftliche Unterschrift",
            "signature_method_click_accept": "Digitale Zustimmung",
            "signature_method_external": "Externe Unterschrift",
            "document_hash": "Dokument-Hash",
            "generated_by": "Erstellt von",
            "tax_id": "Steuernummer",
            "tooth": "Zahn",
            "page": "Seite",
            "valid_until": "Gültig bis",
            "status": {
                "draft": "Entwurf",
                "sent": "Gesendet",
                "accepted": "Angenommen",
                "in_progress": "In Bearbeitung",
                "completed": "Abgeschlossen",
                "invoiced": "Abgerechnet",
                "rejected": "Abgelehnt",
                "expired": "Abgelaufen",
                "cancelled": "Storniert",
            },
        }

        labels_hu = {
            "budget": "Árajánlat",
            "version": "Verzió",
            "date": "Dátum",
            "draft": "PISZKOZAT",
            "patient_info": "Páciens adatai",
            "patient": "Páciens",
            "professional": "Kezelőorvos",
            "treatments": "Kezelések",
            "description": "Megnevezés",
            "qty": "Mennyiség",
            "unit_price": "Egységár",
            "discount": "Kedvezmény",
            "total": "Összesen",
            "subtotal": "Részösszeg",
            "total_discount": "Összes kedvezmény",
            "tax": "Áfa",
            "grand_total": "VÉGÖSSZEG",
            "validity": "Érvényesség",
            "from": "ettől",
            "until": "eddig",
            "no_expiry": "nincs lejárati dátum",
            "notes": "Megjegyzések",
            "patient_signature": "Páciens aláírása",
            "clinic_signature": "Rendelő aláírása",
            "signed_by": "Aláírta",
            "signed_at": "Aláírás dátuma",
            "signature_method": "Csatorna",
            "signature_method_drawn": "Kézzel írt aláírás",
            "signature_method_click_accept": "Digitális elfogadás",
            "signature_method_external": "Külső aláírás",
            "document_hash": "Dokumentum hash",
            "generated_by": "Létrehozta",
            "tax_id": "Adószám",
            "tooth": "Fog",
            "page": "Oldal",
            "valid_until": "Érvényes",
            "status": {
                "draft": "Piszkozat",
                "sent": "Elküldve",
                "accepted": "Elfogadva",
                "in_progress": "Folyamatban",
                "completed": "Befejezve",
                "invoiced": "Kiszámlázva",
                "rejected": "Elutasítva",
                "expired": "Lejárt",
                "cancelled": "Törölve",
            },
        }

        labels_pl = {
            "budget": "Kosztorys",
            "version": "Wersja",
            "date": "Data",
            "draft": "WERSJA ROBOCZA",
            "patient_info": "Dane pacjenta",
            "patient": "Pacjent",
            "professional": "Lekarz prowadzący",
            "treatments": "Zabiegi",
            "description": "Opis",
            "qty": "Ilość",
            "unit_price": "Cena jednostkowa",
            "discount": "Rabat",
            "total": "Razem",
            "subtotal": "Suma częściowa",
            "total_discount": "Suma rabatów",
            "tax": "VAT",
            "grand_total": "RAZEM DO ZAPŁATY",
            "validity": "Ważność",
            "from": "od",
            "until": "do",
            "no_expiry": "bez daty ważności",
            "notes": "Uwagi",
            "patient_signature": "Podpis pacjenta",
            "clinic_signature": "Podpis kliniki",
            "signed_by": "Podpisano przez",
            "signed_at": "Data podpisu",
            "signature_method": "Kanał",
            "signature_method_drawn": "Podpis odręczny",
            "signature_method_click_accept": "Akceptacja cyfrowa",
            "signature_method_external": "Podpis zewnętrzny",
            "document_hash": "Skrót dokumentu",
            "generated_by": "Utworzone przez",
            "tax_id": "NIP",
            "tooth": "Ząb",
            "page": "Strona",
            "valid_until": "Ważny do",
            "status": {
                "draft": "Wersja robocza",
                "sent": "Wysłany",
                "accepted": "Zaakceptowany",
                "in_progress": "W trakcie",
                "completed": "Zakończony",
                "invoiced": "Zafakturowany",
                "rejected": "Odrzucony",
                "expired": "Wygasły",
                "cancelled": "Anulowany",
            },
        }

        labels_it = {
            "budget": "Preventivo",
            "version": "Versione",
            "date": "Data",
            "draft": "BOZZA",
            "patient_info": "Informazioni del paziente",
            "patient": "Paziente",
            "professional": "Professionista",
            "treatments": "Trattamenti",
            "description": "Descrizione",
            "qty": "Quantità",
            "unit_price": "Prezzo unitario",
            "discount": "Sconto",
            "total": "Totale",
            "subtotal": "Subtotale",
            "total_discount": "Sconto totale",
            "tax": "IVA",
            "grand_total": "TOTALE",
            "validity": "Validità",
            "from": "dal",
            "until": "al",
            "no_expiry": "senza data di scadenza",
            "notes": "Note",
            "patient_signature": "Firma del paziente",
            "clinic_signature": "Firma dello studio",
            "signed_by": "Firmato da",
            "signed_at": "Firmato il",
            "signature_method": "Canale",
            "signature_method_drawn": "Firma autografa",
            "signature_method_click_accept": "Accettazione digitale",
            "signature_method_external": "Firma esterna",
            "document_hash": "Hash del documento",
            "generated_by": "Creato da",
            "tax_id": "Codice fiscale / P. IVA",
            "tooth": "Dente",
            "page": "Pagina",
            "valid_until": "Valido fino al",
            "status": {
                "draft": "Bozza",
                "sent": "Inviato",
                "accepted": "Accettato",
                "in_progress": "In corso",
                "completed": "Completato",
                "invoiced": "Fatturato",
                "rejected": "Rifiutato",
                "expired": "Scaduto",
                "cancelled": "Annullato",
            },
        }

        labels_ar = {
            "budget": "عرض أسعار",
            "version": "الإصدار",
            "date": "التاريخ",
            "draft": "مسودة",
            "patient_info": "بيانات المريض",
            "patient": "المريض",
            "professional": "الطبيب المعالج",
            "treatments": "العلاجات",
            "description": "الوصف",
            "qty": "الكمية",
            "unit_price": "سعر الوحدة",
            "discount": "الخصم",
            "total": "الإجمالي",
            "subtotal": "المجموع الفرعي",
            "total_discount": "إجمالي الخصم",
            "tax": "ضريبة القيمة المضافة",
            "grand_total": "المجموع الإجمالي",
            "validity": "الصلاحية",
            "from": "من",
            "until": "إلى",
            "no_expiry": "بدون تاريخ انتهاء",
            "notes": "ملاحظات",
            "patient_signature": "توقيع المريض",
            "clinic_signature": "توقيع العيادة",
            "signed_by": "وقّع بواسطة",
            "signed_at": "تاريخ التوقيع",
            "signature_method": "القناة",
            "signature_method_drawn": "توقيع بخط اليد",
            "signature_method_click_accept": "قبول رقمي",
            "signature_method_external": "توقيع خارجي",
            "document_hash": "بصمة المستند",
            "generated_by": "أنشأها",
            "tax_id": "الرقم الضريبي",
            "tooth": "السن",
            "page": "صفحة",
            "valid_until": "صالح حتى",
            "status": {
                "draft": "مسودة",
                "sent": "مُرسل",
                "accepted": "مقبول",
                "in_progress": "قيد التنفيذ",
                "completed": "مكتمل",
                "invoiced": "تمت فوترته",
                "rejected": "مرفوض",
                "expired": "منتهي الصلاحية",
                "cancelled": "ملغي",
            },
        }

        labels_fa = {
            "budget": "برآورد هزینه",
            "version": "نسخه",
            "date": "تاریخ",
            "draft": "پیش‌نویس",
            "patient_info": "اطلاعات بیمار",
            "patient": "بیمار",
            "professional": "پزشک معالج",
            "treatments": "درمان‌ها",
            "description": "شرح",
            "qty": "تعداد",
            "unit_price": "قیمت واحد",
            "discount": "تخفیف",
            "total": "جمع",
            "subtotal": "جمع جزء",
            "total_discount": "جمع تخفیف",
            "tax": "مالیات بر ارزش افزوده",
            "grand_total": "جمع کل",
            "validity": "اعتبار",
            "from": "از",
            "until": "تا",
            "no_expiry": "بدون تاریخ انقضا",
            "notes": "یادداشت‌ها",
            "patient_signature": "امضای بیمار",
            "clinic_signature": "امضای کلینیک",
            "signed_by": "امضاکننده",
            "signed_at": "تاریخ امضا",
            "signature_method": "روش امضا",
            "signature_method_drawn": "امضای دستی",
            "signature_method_click_accept": "تأیید آنلاین",
            "signature_method_external": "امضای خارجی",
            "document_hash": "هش فایل",
            "generated_by": "تهیه‌شده توسط",
            "tax_id": "شناسه مالیاتی",
            "tooth": "دندان",
            "page": "صفحه",
            "valid_until": "معتبر تا",
            "status": {
                "draft": "پیش‌نویس",
                "sent": "ارسال‌شده",
                "accepted": "پذیرفته‌شده",
                "in_progress": "در حال انجام",
                "completed": "انجام‌شده",
                "invoiced": "فاکتور صادرشده",
                "rejected": "ردشده",
                "expired": "منقضی‌شده",
                "cancelled": "لغوشده",
            },
        }

        labels_ta = {
            "budget": "மதிப்பீடு",
            "version": "பதிப்பு",
            "date": "தேதி",
            "draft": "வரைவு",
            "patient_info": "நோயாளி விவரங்கள்",
            "patient": "நோயாளி",
            "professional": "மருத்துவர்",
            "treatments": "சிகிச்சைகள்",
            "description": "விளக்கம்",
            "qty": "அளவு",
            "unit_price": "அலகு விலை",
            "discount": "தள்ளுபடி",
            "total": "மொத்தம்",
            "subtotal": "இடைத்தொகை",
            "total_discount": "மொத்தத் தள்ளுபடி",
            "tax": "வரி",
            "grand_total": "இறுதித் தொகை",
            "validity": "செல்லுபடியாகும் காலம்",
            "from": "முதல்",
            "until": "வரை",
            "no_expiry": "காலாவதி தேதி இல்லை",
            "notes": "குறிப்புகள்",
            "patient_signature": "நோயாளி கையொப்பம்",
            "clinic_signature": "மருத்துவமனை கையொப்பம்",
            "signed_by": "கையொப்பமிட்டவர்",
            "signed_at": "கையொப்பமிட்ட தேதி",
            "signature_method": "வழி",
            "signature_method_drawn": "கையால் எழுதிய கையொப்பம்",
            "signature_method_click_accept": "இணையவழி ஒப்புதல்",
            "signature_method_external": "வெளிப்புற கையொப்பம்",
            "document_hash": "ஆவண ஹாஷ்",
            "generated_by": "உருவாக்கியது",
            "tax_id": "வரிச் சான்றிதழ்",
            "tooth": "பல்",
            "page": "பக்கம்",
            "valid_until": "செல்லுபடியாகும் வரை",
            "status": {
                "draft": "வரைவு",
                "sent": "அனுப்பப்பட்டது",
                "accepted": "ஏற்கப்பட்டது",
                "in_progress": "நடைபெறுகிறது",
                "completed": "நிறைவடைந்தது",
                "invoiced": "விலைப்பட்டியல் வழங்கப்பட்டது",
                "rejected": "நிராகரிக்கப்பட்டது",
                "expired": "காலாவதியானது",
                "cancelled": "ரத்து செய்யப்பட்டது",
            },
        }

        labels_te = {
            "budget": "అంచనా",
            "version": "వెర్షన్",
            "date": "తేదీ",
            "draft": "డ్రాఫ్ట్",
            "patient_info": "రోగి వివరాలు",
            "patient": "రోగి",
            "professional": "వైద్యుడు",
            "treatments": "చికిత్సలు",
            "description": "వివరణ",
            "qty": "పరిమాణం",
            "unit_price": "యూనిట్ ధర",
            "discount": "రాయితీ",
            "total": "మొత్తం",
            "subtotal": "ఉప మొత్తం",
            "total_discount": "మొత్తం రాయితీ",
            "tax": "పన్ను",
            "grand_total": "తుది మొత్తం",
            "validity": "చెల్లుబాటు కాలం",
            "from": "నుండి",
            "until": "వరకు",
            "no_expiry": "గడువు తేదీ లేదు",
            "notes": "గమనికలు",
            "patient_signature": "రోగి సంతకం",
            "clinic_signature": "క్లినిక్ సంతకం",
            "signed_by": "సంతకం చేసినవారు",
            "signed_at": "సంతకం చేసిన తేదీ",
            "signature_method": "పద్ధతి",
            "signature_method_drawn": "చేతితో గీసిన సంతకం",
            "signature_method_click_accept": "ఆన్‌లైన్ అంగీకారం",
            "signature_method_external": "బాహ్య సంతకం",
            "document_hash": "పత్రం హాష్",
            "generated_by": "రూపొందించినవారు",
            "tax_id": "పన్ను ID",
            "tooth": "దంతం",
            "page": "పేజీ",
            "valid_until": "చెల్లుబాటు గడువు",
            "status": {
                "draft": "డ్రాఫ్ట్",
                "sent": "పంపబడింది",
                "accepted": "అంగీకరించబడింది",
                "in_progress": "పురోగతిలో",
                "completed": "పూర్తయింది",
                "invoiced": "ఇన్‌వాయిస్ చేయబడింది",
                "rejected": "తిరస్కరించబడింది",
                "expired": "గడువు ముగిసింది",
                "cancelled": "రద్దు చేయబడింది",
            },
        }

        labels_hi = {
            "budget": "उपचार अनुमान",
            "version": "संस्करण",
            "date": "तिथि",
            "draft": "मसौदा",
            "patient_info": "मरीज़ की जानकारी",
            "patient": "मरीज़",
            "professional": "चिकित्सक",
            "treatments": "उपचार",
            "description": "विवरण",
            "qty": "मात्रा",
            "unit_price": "इकाई मूल्य",
            "discount": "छूट",
            "total": "कुल",
            "subtotal": "उप-योग",
            "total_discount": "कुल छूट",
            "tax": "कर",
            "grand_total": "कुल योग",
            "validity": "वैधता",
            "from": "से",
            "until": "तक",
            "no_expiry": "कोई समाप्ति तिथि नहीं",
            "notes": "टिप्पणियाँ",
            "patient_signature": "मरीज़ के हस्ताक्षर",
            "clinic_signature": "क्लिनिक के हस्ताक्षर",
            "signed_by": "हस्ताक्षरकर्ता",
            "signed_at": "हस्ताक्षर की तिथि",
            "signature_method": "तरीका",
            "signature_method_drawn": "हस्तलिखित हस्ताक्षर",
            "signature_method_click_accept": "ऑनलाइन स्वीकृति",
            "signature_method_external": "बाहरी हस्ताक्षर",
            "document_hash": "दस्तावेज़ हैश",
            "generated_by": "द्वारा तैयार",
            "tax_id": "कर पहचान संख्या",
            "tooth": "दांत",
            "page": "पृष्ठ",
            "valid_until": "तक मान्य",
            "status": {
                "draft": "मसौदा",
                "sent": "भेजा गया",
                "accepted": "स्वीकृत",
                "in_progress": "प्रगति पर",
                "completed": "पूर्ण",
                "invoiced": "चालान जारी",
                "rejected": "अस्वीकृत",
                "expired": "समाप्त",
                "cancelled": "रद्द",
            },
        }
        # English is the fallback for a locale we have not translated yet
        # (#485): the route accepts every host locale, so returning the
        # Spanish set for everything non-es printed a Spanish quote to a
        # German clinic, and English to everyone else.
        by_locale = {
            "es": labels_es,
            "en": labels_en,
            "fr": labels_fr,
            "pt": labels_pt,
            "pt-BR": labels_pt,
            "de": labels_de,
            "hu": labels_hu,
            "pl": labels_pl,
            "it": labels_it,
            "ar": labels_ar,
            "fa": labels_fa,
            "ta": labels_ta,
            "te": labels_te,
            "hi": labels_hi,
            "zh-CN": labels_zh_cn,
        }
        return by_locale.get(locale, labels_en)
