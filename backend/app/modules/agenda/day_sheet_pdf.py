"""PDF of the daily sheet, in the clinic's printed look (same letterhead,
palette, title and footer as the production settlement)."""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import TYPE_CHECKING

from babel.dates import format_date

from app.core.pdf_locales import LOCALE_BY_LANG, RTL_LOCALES, format_pdf_date
from app.core.pdf_render import html_to_pdf

from .day_sheet import DaySheet, DaySheetProfessional, DaySheetRow
from .pdf_sheet import (
    CORAL,
    MUTED,
    SEA,
    clinic_issuer,
    sheet_css,
    sheet_header_html,
)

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
    "fr": {
        "title": "Feuille",
        "title_accent": "du jour",
        "professional": "Praticien",
        "day": "Jour",
        "time": "Heure",
        "patient": "Patient",
        "treatment": "Traitement prévu",
        "extra": "Notes de consultation",
        "none": "Aucun traitement indiqué",
        "no_patient": "Sans patient",
        "gap": "Libre",
        "min": "min",
        "years": "ans",
        "appointments": "rendez-vous",
        "appointment": "rendez-vous",
        "no_cancelled": "Les rendez-vous annulés ne sont pas inclus.",
        "empty": "Aucun rendez-vous pour ce jour.",
        "notes": "Notes",
        "last_treatment": "Dernier",
        "ortho": "Orthodontie",
        "approx": "Donnée migrée de l'ancien système : indicative.",
        "confidential": "CONFIDENTIEL · données de santé",
        "handling": "Remettre au praticien et détruire la feuille en fin de journée.",
        "printed": "Imprimé par {who} le {when}",
        "tax_id": "N° TVA",
        "registration": "N° d'ordre",
    },
    "pt": {
        "title": "Lista",
        "title_accent": "do dia",
        "professional": "Profissional",
        "day": "Dia",
        "time": "Hora",
        "patient": "Paciente",
        "treatment": "Tratamento agendado",
        "extra": "Dados para a consulta",
        "none": "Sem tratamento indicado",
        "no_patient": "Sem paciente",
        "gap": "Livre",
        "min": "min",
        "years": "anos",
        "appointments": "consultas",
        "appointment": "consulta",
        "no_cancelled": "Não inclui consultas canceladas.",
        "empty": "Não há consultas para este dia.",
        "notes": "Notas",
        "last_treatment": "Último",
        "ortho": "Ortodontia",
        "approx": "Dado migrado do sistema anterior: orientativo.",
        "confidential": "CONFIDENCIAL · dados de saúde",
        "handling": "Entregar ao profissional e destruir o papel no final do dia.",
        "printed": "Impresso por {who} em {when}",
        "tax_id": "NIF",
        "registration": "N.º cédula",
    },
    "pt-BR": {
        "title": "Agenda",
        "title_accent": "do dia",
        "professional": "Profissional",
        "day": "Dia",
        "time": "Hora",
        "patient": "Paciente",
        "treatment": "Tratamento agendado",
        "extra": "Dados para a consulta",
        "none": "Sem tratamento indicado",
        "no_patient": "Sem paciente",
        "gap": "Livre",
        "min": "min",
        "years": "anos",
        "appointments": "consultas",
        "appointment": "consulta",
        "no_cancelled": "Não inclui consultas canceladas.",
        "empty": "Não há consultas para este dia.",
        "notes": "Notas",
        "last_treatment": "Último",
        "ortho": "Ortodontia",
        "approx": "Dado migrado do sistema anterior: orientativo.",
        "confidential": "CONFIDENCIAL · dados de saúde",
        "handling": "Entregar ao profissional e destruir o papel ao final do dia.",
        "printed": "Impresso por {who} em {when}",
        "tax_id": "CNPJ/CPF",
        "registration": "CRO",
    },
    "de": {
        "title": "Tages",
        "title_accent": "liste",
        "professional": "Behandler",
        "day": "Tag",
        "time": "Uhrzeit",
        "patient": "Patient",
        "treatment": "Geplante Behandlung",
        "extra": "Hinweise für den Termin",
        "none": "Keine Behandlung angegeben",
        "no_patient": "Kein Patient",
        "gap": "Frei",
        "min": "Min.",
        "years": "Jahre",
        "appointments": "Termine",
        "appointment": "Termin",
        "no_cancelled": "Abgesagte Termine sind nicht enthalten.",
        "empty": "Keine Termine für diesen Tag.",
        "notes": "Notizen",
        "last_treatment": "Letzte",
        "ortho": "Kieferorthopädie",
        "approx": "Aus dem Vorsystem migriert: Richtwert.",
        "confidential": "VERTRAULICH · Gesundheitsdaten",
        "handling": "Dem Behandler aushändigen und am Tagesende vernichten.",
        "printed": "Gedruckt von {who} am {when}",
        "tax_id": "Steuernummer",
        "registration": "Zulassungsnr.",
    },
    "hu": {
        "title": "Napi",
        "title_accent": "lista",
        "professional": "Szakember",
        "day": "Nap",
        "time": "Időpont",
        "patient": "Páciens",
        "treatment": "Tervezett kezelés",
        "extra": "Konzultációs adatok",
        "none": "Nincs megadott kezelés",
        "no_patient": "Nincs páciens",
        "gap": "Szabad",
        "min": "perc",
        "years": "év",
        "appointments": "időpont",
        "appointment": "időpont",
        "no_cancelled": "A lemondott időpontok nem szerepelnek.",
        "empty": "Nincs időpont erre a napra.",
        "notes": "Jegyzetek",
        "last_treatment": "Utolsó",
        "ortho": "Fogszabályozás",
        "approx": "Korábbi rendszerből migrált adat: tájékoztató jellegű.",
        "confidential": "BIZALMAS · egészségügyi adatok",
        "handling": "Adja át a szakembernek, és a nap végén semmisítse meg a papírt.",
        "printed": "Nyomtatta: {who}, {when}",
        "tax_id": "Adószám",
        "registration": "Pecsétszám",
    },
    "pl": {
        "title": "Lista",
        "title_accent": "dzienna",
        "professional": "Specjalista",
        "day": "Dzień",
        "time": "Godzina",
        "patient": "Pacjent",
        "treatment": "Planowany zabieg",
        "extra": "Uwagi do wizyty",
        "none": "Nie wskazano zabiegu",
        "no_patient": "Brak pacjenta",
        "gap": "Wolne",
        "min": "min",
        "years": "lat",
        "appointments": "wizyt",
        "appointment": "wizyta",
        "no_cancelled": "Odwołane wizyty nie są uwzględnione.",
        "empty": "Brak wizyt na ten dzień.",
        "notes": "Notatki",
        "last_treatment": "Ostatni",
        "ortho": "Ortodoncja",
        "approx": "Dane zmigrowane z poprzedniego systemu: orientacyjne.",
        "confidential": "POUFNE · dane medyczne",
        "handling": "Przekazać specjaliście i zniszczyć wydruk na koniec dnia.",
        "printed": "Wydrukowano przez {who} dnia {when}",
        "tax_id": "NIP",
        "registration": "Nr PWZ",
    },
    "it": {
        "title": "Elenco",
        "title_accent": "del giorno",
        "professional": "Professionista",
        "day": "Giorno",
        "time": "Ora",
        "patient": "Paziente",
        "treatment": "Trattamento previsto",
        "extra": "Note per la visita",
        "none": "Nessun trattamento indicato",
        "no_patient": "Nessun paziente",
        "gap": "Libero",
        "min": "min",
        "years": "anni",
        "appointments": "appuntamenti",
        "appointment": "appuntamento",
        "no_cancelled": "Gli appuntamenti annullati non sono inclusi.",
        "empty": "Nessun appuntamento per questo giorno.",
        "notes": "Note",
        "last_treatment": "Ultimo",
        "ortho": "Ortodonzia",
        "approx": "Dato migrato dal sistema precedente: indicativo.",
        "confidential": "RISERVATO · dati sanitari",
        "handling": "Consegnare al professionista e distruggere il foglio a fine giornata.",
        "printed": "Stampato da {who} il {when}",
        "tax_id": "P. IVA / CF",
        "registration": "N. iscrizione",
    },
    "ar": {
        "title": "قائمة",
        "title_accent": "اليوم",
        "professional": "الأخصائي",
        "day": "اليوم",
        "time": "الوقت",
        "patient": "المريض",
        "treatment": "العلاج المجدول",
        "extra": "بيانات الاستشارة",
        "none": "لا يوجد علاج محدد",
        "no_patient": "بدون مريض",
        "gap": "متاح",
        "min": "دقيقة",
        "years": "سنة",
        "appointments": "مواعيد",
        "appointment": "موعد",
        "no_cancelled": "لا تشمل المواعيد الملغاة.",
        "empty": "لا توجد مواعيد لهذا اليوم.",
        "notes": "ملاحظات",
        "last_treatment": "الأخير",
        "ortho": "تقويم الأسنان",
        "approx": "بيانات منقولة من النظام السابق: تقريبية.",
        "confidential": "سري · بيانات صحية",
        "handling": "يُسلّم للأخصائي وتُتلف الورقة في نهاية اليوم.",
        "printed": "طُبع بواسطة {who} في {when}",
        "tax_id": "الرقم الضريبي",
        "registration": "رقم الترخيص",
    },
    "fa": {
        "title": "فهرست",
        "title_accent": "روزانه",
        "professional": "پزشک",
        "day": "روز",
        "time": "ساعت",
        "patient": "بیمار",
        "treatment": "درمان برنامه‌ریزی‌شده",
        "extra": "اطلاعات ویزیت",
        "none": "درمانی مشخص نشده است",
        "no_patient": "بدون بیمار",
        "gap": "خالی",
        "min": "دقیقه",
        "years": "سال",
        "appointments": "نوبت",
        "appointment": "نوبت",
        "no_cancelled": "نوبت‌های لغوشده شامل نمی‌شوند.",
        "empty": "هیچ نوبتی برای این روز وجود ندارد.",
        "notes": "یادداشت‌ها",
        "last_treatment": "آخرین",
        "ortho": "ارتودنسی",
        "approx": "داده منتقل‌شده از سیستم قبلی: تقریبی.",
        "confidential": "محرمانه · اطلاعات سلامت",
        "handling": "به پزشک تحویل دهید و در پایان روز برگه را امحا کنید.",
        "printed": "چاپ توسط {who} در {when}",
        "tax_id": "شناسه مالیاتی",
        "registration": "شماره نظام پزشکی",
    },
    "ta": {
        "title": "தினசரி",
        "title_accent": "பட்டியல்",
        "professional": "மருத்துவர்",
        "day": "நாள்",
        "time": "நேரம்",
        "patient": "நோயாளி",
        "treatment": "திட்டமிட்ட சிகிச்சை",
        "extra": "ஆலோசனைக் குறிப்புகள்",
        "none": "சிகிச்சை குறிப்பிடப்படவில்லை",
        "no_patient": "நோயாளி இல்லை",
        "gap": "காலி",
        "min": "நிமி",
        "years": "வயது",
        "appointments": "சந்திப்புகள்",
        "appointment": "சந்திப்பு",
        "no_cancelled": "ரத்து செய்யப்பட்ட சந்திப்புகள் சேர்க்கப்படவில்லை.",
        "empty": "இந்த நாளுக்கு சந்திப்புகள் இல்லை.",
        "notes": "குறிப்புகள்",
        "last_treatment": "கடைசி",
        "ortho": "பல் சீரமைப்பு",
        "approx": "முந்தைய அமைப்பிலிருந்து மாற்றப்பட்ட தரவு: தோராயமானது.",
        "confidential": "ரகசியம் · சுகாதாரத் தரவு",
        "handling": "மருத்துவரிடம் ஒப்படைத்து நாள் முடிவில் தாளை அழிக்கவும்.",
        "printed": "{who} அச்சிட்டது: {when}",
        "tax_id": "வரி எண்",
        "registration": "பதிவு எண்",
    },
    "te": {
        "title": "రోజువారీ",
        "title_accent": "జాబితా",
        "professional": "వైద్యుడు",
        "day": "రోజు",
        "time": "సమయం",
        "patient": "రోగి",
        "treatment": "నిర్ణయించిన చికిత్స",
        "extra": "సంప్రదింపు గమనికలు",
        "none": "చికిత్స సూచించబడలేదు",
        "no_patient": "రోగి లేరు",
        "gap": "ఖాళీ",
        "min": "నిమి",
        "years": "సం.",
        "appointments": "అపాయింట్‌మెంట్లు",
        "appointment": "అపాయింట్‌మెంట్",
        "no_cancelled": "రద్దు చేయబడిన అపాయింట్‌మెంట్లు చేర్చబడలేదు.",
        "empty": "ఈ రోజుకు అపాయింట్‌మెంట్లు లేవు.",
        "notes": "గమనికలు",
        "last_treatment": "చివరిది",
        "ortho": "ఆర్థోడాంటిక్స్",
        "approx": "మునుపటి సిస్టమ్ నుండి బదిలీ చేయబడిన డేటా: సుమారు.",
        "confidential": "గోప్యం · ఆరోగ్య డేటా",
        "handling": "వైద్యుడికి అప్పగించి రోజు చివరలో కాగితాన్ని నాశనం చేయండి.",
        "printed": "{who} ముద్రించారు: {when}",
        "tax_id": "పన్ను ID",
        "registration": "నమోదు సంఖ్య",
    },
    "hi": {
        "title": "दैनिक",
        "title_accent": "सूची",
        "professional": "चिकित्सक",
        "day": "दिन",
        "time": "समय",
        "patient": "रोगी",
        "treatment": "निर्धारित उपचार",
        "extra": "परामर्श विवरण",
        "none": "कोई उपचार निर्दिष्ट नहीं",
        "no_patient": "कोई रोगी नहीं",
        "gap": "खाली",
        "min": "मिनट",
        "years": "वर्ष",
        "appointments": "अपॉइंटमेंट",
        "appointment": "अपॉइंटमेंट",
        "no_cancelled": "रद्द किए गए अपॉइंटमेंट शामिल नहीं हैं।",
        "empty": "इस दिन के लिए कोई अपॉइंटमेंट नहीं है।",
        "notes": "नोट्स",
        "last_treatment": "पिछला",
        "ortho": "ऑर्थोडॉन्टिक्स",
        "approx": "पिछली प्रणाली से स्थानांतरित डेटा: अनुमानित।",
        "confidential": "गोपनीय · स्वास्थ्य डेटा",
        "handling": "चिकित्सक को सौंपें और दिन के अंत में कागज़ नष्ट कर दें।",
        "printed": "{who} द्वारा {when} को मुद्रित",
        "tax_id": "कर आईडी",
        "registration": "पंजीकरण सं.",
    },
    "zh-CN": {
        "title": "每日",
        "title_accent": "日程表",
        "professional": "医生",
        "day": "日期",
        "time": "时间",
        "patient": "患者",
        "treatment": "预约治疗",
        "extra": "诊疗备注",
        "none": "未注明治疗项目",
        "no_patient": "无患者",
        "gap": "空闲",
        "min": "分钟",
        "years": "岁",
        "appointments": "次预约",
        "appointment": "次预约",
        "no_cancelled": "不包含已取消的预约。",
        "empty": "当天没有预约。",
        "notes": "备注",
        "last_treatment": "上次",
        "ortho": "正畸",
        "approx": "从旧系统迁移的数据：仅供参考。",
        "confidential": "机密 · 健康数据",
        "handling": "请交予接诊医生，并于当日结束后销毁纸质件。",
        "printed": "由 {who} 于 {when} 打印",
        "tax_id": "税号",
        "registration": "执业证号",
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
