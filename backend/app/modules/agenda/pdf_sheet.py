"""Shared look of the printed sheets that carry the clinic letterhead.

The monthly production settlement (reports) and the daily appointment sheet
(agenda) use the same palette, letterhead block, title, table style and
page footer, so a sheet handed to a professional looks the same whichever
screen produced it. WeasyPrint rendering stays in ``pdf_render``.
"""

from __future__ import annotations

from html import escape
from typing import Any

from app.core.pdf_letterhead import letterhead_logo_html, letterhead_overrides

INK = "#172332"
SEA = "#126d77"
TEAL = "#279ca9"
CORAL = "#e8896a"
LINE = "#cfe2e5"
PALE = "#eaf8fa"
MUTED = "#516875"


def address_text(address: dict | None) -> str:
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


def clinic_issuer(clinic: Any, *, tax_id_label: str, registration_label: str) -> dict[str, str]:
    """Letterhead pieces (all HTML-escaped) for the header and the footer."""
    letterhead = letterhead_overrides(clinic)
    native_name = getattr(clinic, "name", None) or "Dental Clinic"
    display_name = letterhead.get("name") or native_name
    legal_name = getattr(clinic, "legal_name", None) or native_name
    tax_id = getattr(clinic, "tax_id", None)
    registration = letterhead.get("registration_number")
    logo_html = letterhead_logo_html(letterhead)
    has_logo = bool(logo_html)
    fiscal = " · ".join(
        filter(
            None,
            [
                escape(legal_name) if (legal_name != display_name or has_logo) else "",
                f"{tax_id_label}: {escape(tax_id)}" if tax_id else "",
            ],
        )
    )
    registration_line = (
        f"{escape(registration_label)}: {escape(registration)}" if registration else ""
    )
    address = escape(address_text(getattr(clinic, "address", None)))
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
        "show_name": "" if has_logo else "1",
        "logo_html": logo_html,
        "details": "<br>".join(
            line for line in (address, contact, fiscal, registration_line) if line
        ),
        "address": address,
        "contact": contact,
    }


def sheet_header_html(issuer: dict[str, str], meta_html: str) -> str:
    """Letterhead on the left, ``meta_html`` (label/value pairs) on the right."""
    name_html = f'<div class="clinic-name">{issuer["name"]}</div>' if issuer["show_name"] else ""
    return f"""<div class="header">
                <div class="clinic-info">
                    {issuer["logo_html"]}
                    {name_html}
                    <div class="clinic-details">{issuer["details"]}</div>
                </div>
                <div class="doc-meta">
                    {meta_html}
                </div>
            </div>"""


def sheet_footer_html(issuer: dict[str, str]) -> str:
    return f"""<div class="footer">
    <div class="footer-row">
        <span class="footer-name">{issuer["name"]}</span>
        <span class="footer-contact">{issuer["contact"]}</span>
    </div>
    <div class="footer-row"><span>{issuer["address"]}</span><span></span></div>
</div>"""


def sheet_css() -> str:
    """Page, letterhead, title, table and footer rules shared by the sheets."""
    return f"""
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    @page {{
        size: A4;
        margin: 12mm 15mm 19mm 15mm;
        @bottom-right {{
            content: counter(page) " / " counter(pages);
            font-family: 'Noto Sans', sans-serif;
            font-size: 8pt;
            color: {MUTED};
            vertical-align: bottom;
            padding-bottom: 4.2mm;
        }}
    }}
    body {{
        font-family: 'Noto Sans', 'Helvetica Neue', Arial, 'Noto Sans CJK SC', 'Noto Sans Tamil', 'Noto Sans Telugu', 'Noto Sans Devanagari', 'Noto Sans Arabic', sans-serif;
        font-size: 9pt;
        line-height: 1.4;
        color: {INK};
    }}
    .page-break {{ page-break-before: always; }}
    .header {{
        display: flex; justify-content: space-between;
        margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid {LINE};
    }}
    .clinic-info {{ max-width: 58%; }}
    .clinic-logo {{ display: block; max-height: 14mm; max-width: 55mm; margin-bottom: 6px; }}
    .clinic-name {{ font-size: 17pt; font-weight: bold; color: {SEA}; margin-bottom: 5px; }}
    .clinic-details {{ font-size: 9pt; color: {MUTED}; }}
    .doc-meta {{ text-align: right; }}
    .meta-label {{ font-size: 8pt; color: {MUTED}; text-transform: uppercase; letter-spacing: .04em; }}
    .meta-value {{ font-size: 10.5pt; font-weight: bold; color: {SEA}; margin-bottom: 6px; }}
    .doc-title {{
        font-size: 20pt; line-height: 1.1; font-weight: bold; letter-spacing: -0.03em;
        color: {INK}; margin: 0 0 8px;
    }}
    .doc-title span {{ color: {TEAL}; padding-bottom: 2px; border-bottom: 3px solid {CORAL}; }}
    .sorted {{ font-size: 8pt; color: {MUTED}; margin-bottom: 10px; }}
    table {{ width: 100%; border-collapse: collapse; }}
    table.lines th {{
        background: {PALE}; color: {SEA}; font-size: 7.5pt; text-transform: uppercase;
        letter-spacing: .03em; text-align: left; padding: 6px 5px; border-bottom: 1px solid {LINE};
    }}
    table.lines th.num {{ text-align: right; }}
    table.lines td {{
        font-size: 8pt; padding: 5px; border-bottom: 1px solid {LINE}; vertical-align: top;
    }}
    table.lines tr {{ page-break-inside: avoid; }}
    table.lines thead {{ display: table-header-group; }}
    .num {{ text-align: right; white-space: nowrap; }}
    .nowrap {{ white-space: nowrap; }}
    .strong {{ font-weight: bold; }}
    .neg {{ color: #b42318; }}
    .sub {{ font-size: 7pt; color: {MUTED}; }}
    table.totals {{ width: 62%; margin: 14px 0 0 auto; page-break-inside: avoid; }}
    table.totals td {{ padding: 5px 8px; font-size: 9pt; }}
    table.totals tr.grand td {{
        background: {SEA}; color: #fff; font-weight: bold; font-size: 10.5pt;
    }}
    table.totals tr.grand td:first-child {{ border-radius: 14pt 0 0 14pt; padding-left: 14px; }}
    table.totals tr.grand td:last-child {{ border-radius: 0 14pt 14pt 0; padding-right: 14px; }}
    .warning {{
        margin-top: 10px; padding: 6px 10px; background: #fff4ee; border: 1px solid {CORAL};
        border-radius: 6px; color: #8a3b1c; font-size: 8pt;
    }}
    .formula {{ margin-top: 10px; font-size: 7.5pt; color: {MUTED}; }}
    .footer {{
        position: fixed; bottom: -14mm; left: 0; right: 0; font-size: 8pt; color: {MUTED};
        border-top: 1px solid {LINE}; padding-top: 7px;
    }}
    .footer-row {{ display: flex; justify-content: space-between; margin-bottom: 2px; }}
    .footer-name {{ font-size: 9pt; font-weight: bold; color: {SEA}; }}
    .footer-contact {{ font-size: 9pt; font-weight: bold; color: {INK}; }}
"""
