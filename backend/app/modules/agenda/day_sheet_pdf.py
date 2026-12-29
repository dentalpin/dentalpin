"""PDF of the daily sheet, in the clinic's printed look (same letterhead,
palette, title and footer as the production settlement)."""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import TYPE_CHECKING

from babel.dates import format_date

from app.core.pdf_locales import LOCALE_BY_LANG, RTL_LOCALES, format_pdf_date
from app.core.pdf_render import html_to_pdf
from app.core.pdf_sheet import (
    CORAL,
    MUTED,
    SEA,
    clinic_issuer,
    sheet_css,
    sheet_header_html,
)

from .day_sheet import DaySheet, DaySheetProfessional, DaySheetRow

if TYPE_CHECKING:
    from app.core.auth.models import Clinic

_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "title": "Listado",
        "title_accent": "del día",
        "professional": "Profesional",
        "day": "Día",
        "time": "Hora",
        "patient": "Paciente",
        "treatment": "Tratamiento programado",
        "extra": "Datos para la consulta",
        "none": "Sin tratamiento indicado",
        "no_patient": "Sin paciente",
        "gap": "Hueco",
        "min": "min",
        "years": "años",
        "appointments": "citas",
        "appointment": "cita",
        "no_cancelled": "No incluye citas canceladas.",
        "empty": "No hay citas para este día.",
        "notes": "Notas",
        "last_treatment": "Último",
        "ortho": "Ortodoncia",
        "approx": "Dato migrado del programa anterior: orientativo.",
        "confidential": "CONFIDENCIAL · datos de salud",
        "handling": "Entregar al profesional y destruir el papel al terminar la jornada.",
        "printed": "Impreso por {who} el {when}",
        "tax_id": "NIF/CIF",
        "registration": "Nº colegiado",
    },
    "en": {
        "title": "Daily",
        "title_accent": "sheet",
        "professional": "Professional",
        "day": "Day",
        "time": "Time",
        "patient": "Patient",
        "treatment": "Scheduled treatment",
        "extra": "Consultation notes",
        "none": "No treatment indicated",
        "no_patient": "No patient",
        "gap": "Free",
        "min": "min",
        "years": "years",
        "appointments": "appointments",
        "appointment": "appointment",
        "no_cancelled": "Cancelled appointments are not included.",
        "empty": "No appointments for this day.",
        "notes": "Notes",
        "last_treatment": "Last",
        "ortho": "Orthodontics",
        "approx": "Migrated from the previous system: approximate.",
        "confidential": "CONFIDENTIAL · health data",
        "handling": "Hand to the professional and destroy the paper at the end of the day.",
        "printed": "Printed by {who} on {when}",
        "tax_id": "Tax ID",
        "registration": "License no.",
    },
}

_EXTRA_CSS = f"""
    @page {{
        @top-left {{
            content: "{{CONF}}";
            font-family: 'Noto Sans', sans-serif;
            font-size: 7.5pt; font-weight: bold; color: #8a1f1f;
            vertical-align: top; padding-top: 5mm;
        }}
    }}
    .meta-line {{ display: flex; justify-content: space-between; font-size: 8.5pt; color: {MUTED}; margin-bottom: 8px; }}
    table.lines td.time {{ white-space: nowrap; font-weight: bold; font-size: 9pt; width: 17mm; }}
    table.lines td.time .sub {{ font-weight: normal; }}
    .pname {{ font-weight: bold; font-size: 8.5pt; }}
    table.lines tr.gap td {{ color: #8a99a2; font-style: italic; background: #f7fafb; }}
    ul.extra {{ list-style: none; }}
    ul.extra li {{ font-size: 7.5pt; margin-bottom: 1.5px; }}
    ul.extra b {{ color: {SEA}; }}
    .empty {{ color: #8a99a2; }}
    .closing {{ margin-top: 12px; padding-top: 6px; border-top: 1px solid {CORAL}; font-size: 7.5pt; color: {MUTED}; page-break-inside: avoid; }}
    .closing .conf {{ font-weight: bold; color: #8a1f1f; }}
"""


def _lang(locale: str | None) -> str:
    return locale if locale in LOCALE_BY_LANG else "en"


def _clock(value: datetime) -> str:
    return value.strftime("%H:%M")


class DaySheetPDFService:
    @staticmethod
    def generate_pdf(
        clinic: Clinic,
        sheet: DaySheet,
        *,
        locale: str | None,
        printed_by: str,
        printed_at: datetime,
    ) -> bytes:
        return html_to_pdf(
            DaySheetPDFService.generate_html(
                clinic, sheet, locale=locale, printed_by=printed_by, printed_at=printed_at
            )
        )

    @staticmethod
    def _row(
        row: DaySheetRow,
        labels: dict[str, str],
        fields: list[str],
        has_extra: bool,
        show_treatment: bool,
    ) -> str:
        span = 2 + (1 if show_treatment else 0) + (1 if has_extra else 0)
        if row.kind == "gap":
            return (
                f'<tr class="gap"><td class="time">{_clock(row.start)}</td>'
                f'<td colspan="{span - 1}">{labels["gap"]} · {row.duration_minutes} {labels["min"]}</td></tr>'
            )
        sub = []
        if row.age is not None:
            sub.append(f"{row.age} {labels['years']}")
        patient = escape(row.patient_name) if row.patient_name else labels["no_patient"]
        treatment_cell = ""
        if show_treatment:
            treatment = (
                escape(" · ".join(row.treatments))
                if row.treatments
                else f'<span class="empty">— {labels["none"].lower()} —</span>'
            )
            treatment_cell = f"<td>{treatment}</td>"
        extra_cell = ""
        if has_extra:
            items = []
            for key in fields:
                for line in row.extras.get(key, []):
                    mark = " *" if line["approximate"] else ""
                    items.append(f"<li><b>{labels[key]}:</b> {escape(line['text'])}{mark}</li>")
            extra_cell = f'<td><ul class="extra">{"".join(items)}</ul></td>'
        return (
            "<tr>"
            f'<td class="time">{_clock(row.start)}<div class="sub">{row.duration_minutes} {labels["min"]}</div></td>'
            f'<td><div class="pname">{patient}</div><div class="sub">{" · ".join(sub)}</div></td>'
            f"{treatment_cell}{extra_cell}</tr>"
        )

    @staticmethod
    def _section(
        clinic_issuer_: dict[str, str],
        professional: DaySheetProfessional,
        sheet: DaySheet,
        labels: dict[str, str],
        lang: str,
        first: bool,
        printed_line: str,
    ) -> str:
        has_extra = bool(sheet.fields)
        day_text = format_date(sheet.date, "full", locale=LOCALE_BY_LANG[lang])
        meta = (
            f'<div class="meta-label">{labels["professional"]}</div>'
            f'<div class="meta-value">{escape(professional.name)}</div>'
            f'<div class="meta-label">{labels["day"]}</div>'
            f'<div class="meta-value">{escape(day_text)}</div>'
        )
        appointments = [r for r in professional.rows if r.kind == "appointment"]
        starts = appointments[0].start if appointments else None
        ends = max((r.end for r in appointments), default=None)
        count_word = labels["appointment"] if len(appointments) == 1 else labels["appointments"]
        span_text = f" · {_clock(starts)} – {_clock(ends)}" if starts and ends else ""
        head = (
            f"<th>{labels['time']}</th><th>{labels['patient']}</th>"
            + (f"<th>{labels['treatment']}</th>" if sheet.show_treatment else "")
            + (f"<th>{labels['extra']}</th>" if has_extra else "")
        )
        body = "".join(
            DaySheetPDFService._row(r, labels, sheet.fields, has_extra, sheet.show_treatment)
            for r in professional.rows
        )
        approx = any(
            line["approximate"]
            for r in appointments
            for key in sheet.fields
            for line in r.extras.get(key, [])
        )
        footnote = f'<p class="formula">* {labels["approx"]}</p>' if approx else ""
        break_class = "" if first else " page-break"
        return f"""
        <section class="sheet{break_class}">
            {sheet_header_html(clinic_issuer_, meta)}
            <h1 class="doc-title">{labels["title"]} <span>{labels["title_accent"]}</span></h1>
            <div class="meta-line"><span>{len(appointments)} {count_word}{span_text}</span><span>{labels["no_cancelled"]}</span></div>
            <table class="lines"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>
            {footnote}
            <div class="closing"><span class="conf">{labels["confidential"]}.</span> {labels["handling"]}<br>{escape(printed_line)}</div>
        </section>"""

    @staticmethod
    def generate_html(
        clinic: Clinic,
        sheet: DaySheet,
        *,
        locale: str | None,
        printed_by: str,
        printed_at: datetime,
    ) -> str:
        lang = _lang(locale)
        labels = _LABELS.get(lang, _LABELS["en"])
        # Not an invoice: the header carries only the clinic logo (or its name when
        # there is no logo) - no legal name, tax id, address or contact, and no
        # page footer with them.
        issuer = {
            **clinic_issuer(
                clinic, tax_id_label=labels["tax_id"], registration_label=labels["registration"]
            ),
            "details": "",
        }
        printed_line = labels["printed"].format(
            who=printed_by,
            when=f"{format_pdf_date(printed_at, lang)} {printed_at.strftime('%H:%M')}",
        )
        sections = [
            DaySheetPDFService._section(issuer, p, sheet, labels, lang, index == 0, printed_line)
            for index, p in enumerate(sheet.professionals)
        ]
        if not sections:
            meta = (
                f'<div class="meta-label">{labels["day"]}</div>'
                f'<div class="meta-value">{escape(format_pdf_date(sheet.date, lang))}</div>'
            )
            sections.append(
                f"""<section class="sheet">{sheet_header_html(issuer, meta)}
                <h1 class="doc-title">{labels["title"]} <span>{labels["title_accent"]}</span></h1>
                <p>{escape(labels["empty"])}</p>
                <div class="closing"><span class="conf">{labels["confidential"]}.</span> {labels["handling"]}</div></section>"""
            )
        direction = "rtl" if lang in RTL_LOCALES else "ltr"
        title_parts = [f"{labels['title']} {labels['title_accent']}"]
        if len(sheet.professionals) == 1:
            title_parts.append(sheet.professionals[0].name)
        title_parts.append(format_pdf_date(sheet.date, lang))
        extra_css = _EXTRA_CSS.replace("{CONF}", labels["confidential"])
        return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="UTF-8">
<title>{escape(" · ".join(title_parts))}</title>
<style>
{sheet_css()}
{extra_css}
</style>
</head>
<body>
{"".join(sections)}
</body>
</html>"""
