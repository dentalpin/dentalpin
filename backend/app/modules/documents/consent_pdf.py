"""Dedicated branded PDF HTML renderer for informed consents.

Kept separate from ``documents/pdf.py`` so prescriptions, medical certificates,
referrals and radiology requests remain byte-for-byte unchanged.

Safety invariants:
* Every dynamic value is HTML-escaped.
* The body comes exclusively from ``render_consent_body(content["text"])`` so
  the signed PDF reproduces the exact text shown on ``/p/consent``.
* Only inline ``data:image/`` logos are rendered (via ``letterhead_logo_html``),
  never external URLs; WeasyPrint is only invoked through ``app.core.pdf_render``.
"""

from __future__ import annotations

import re
from datetime import date
from html import escape
from typing import Any

from app.core.pdf_letterhead import letterhead_logo_html
from app.core.pdf_locales import RTL_LOCALES, format_pdf_date

from .consent_markdown import list_value_css, render_consent_body

CONSENT_PDF_LABELS: dict[str, dict[str, str]] = {
    "es": {
        "informed_consent": "Consentimiento informado",
        "consent_revocation_header": "Revocación de consentimiento",
        "consent_revocation_text": "El firmante revoca el consentimiento anterior.",
        "patient": "Paciente",
        "id_document": "DNI / Documento",
        "dob": "Fecha de nacimiento",
        "practitioner": "Facultativo",
        "license_no": "Colegiado nº",
        "registration_number": "Nº registro",
        "patient_signature": "Firma del paciente",
        "consent_patient": "Paciente",
        "consent_guardian": "Tutor legal",
        "consent_representative": "Representante",
        "consent_id_document": "Documento de identidad",
        "consent_draft": "BORRADOR",
        "signed_on": "Firmado el {date}",
        "integrity_note": "Documento con huella de integridad registrada.",
        "page_prefix": "Página ",
        "page_of": " de ",
        "page_suffix": "",
    },
    "en": {
        "informed_consent": "Informed consent",
        "consent_revocation_header": "Consent revocation",
        "consent_revocation_text": "The signer revokes the prior consent.",
        "patient": "Patient",
        "id_document": "ID document",
        "dob": "Date of birth",
        "practitioner": "Practitioner",
        "license_no": "Licence No.",
        "registration_number": "Reg. No.",
        "patient_signature": "Patient signature",
        "consent_patient": "Patient",
        "consent_guardian": "Legal guardian",
        "consent_representative": "Representative",
        "consent_id_document": "ID document",
        "consent_draft": "DRAFT",
        "signed_on": "Signed on {date}",
        "integrity_note": "Document with recorded integrity hash.",
        "page_prefix": "Page ",
        "page_of": " of ",
        "page_suffix": "",
    },
    "fr": {
        "informed_consent": "Consentement éclairé",
        "consent_revocation_header": "Révocation du consentement",
        "consent_revocation_text": "Le signataire révoque le consentement précédent.",
        "patient": "Patient",
        "id_document": "Pièce d'identité",
        "dob": "Date de naissance",
        "practitioner": "Praticien",
        "license_no": "N° d'ordre",
        "registration_number": "N° de licence",
        "patient_signature": "Signature du patient",
        "consent_patient": "Patient",
        "consent_guardian": "Tuteur légal",
        "consent_representative": "Représentant",
        "consent_id_document": "Pièce d'identité",
        "consent_draft": "BROUILLON",
        "signed_on": "Signé le {date}",
        "integrity_note": "Document avec empreinte d'intégrité enregistrée.",
        "page_prefix": "Page ",
        "page_of": " sur ",
        "page_suffix": "",
    },
    "pt": {
        "informed_consent": "Consentimento informado",
        "consent_revocation_header": "Revogação de consentimento",
        "consent_revocation_text": "O signatário revoga o consentimento anterior.",
        "patient": "Paciente",
        "id_document": "Documento de identificação",
        "dob": "Data de nascimento",
        "practitioner": "Clínico",
        "license_no": "Cédula n.º",
        "registration_number": "N.º de licença",
        "patient_signature": "Assinatura do paciente",
        "consent_patient": "Paciente",
        "consent_guardian": "Tutor legal",
        "consent_representative": "Representante",
        "consent_id_document": "Documento de identificação",
        "consent_draft": "RASCUNHO",
        "signed_on": "Assinado em {date}",
        "integrity_note": "Documento com registo de integridade.",
        "page_prefix": "Página ",
        "page_of": " de ",
        "page_suffix": "",
    },
    "de": {
        "informed_consent": "Einwilligung nach Aufklärung",
        "consent_revocation_header": "Widerruf der Einwilligung",
        "consent_revocation_text": "Die unterzeichnende Person widerruft die vorherige Einwilligung.",
        "patient": "Patient",
        "id_document": "Ausweisdokument",
        "dob": "Geburtsdatum",
        "practitioner": "Behandler",
        "license_no": "Approbationsnr.",
        "registration_number": "Lizenznummer",
        "patient_signature": "Unterschrift des Patienten",
        "consent_patient": "Patient",
        "consent_guardian": "Gesetzlicher Vormund",
        "consent_representative": "Vertretung",
        "consent_id_document": "Ausweisdokument",
        "consent_draft": "ENTWURF",
        "signed_on": "Unterzeichnet am {date}",
        "integrity_note": "Dokument mit erfasstem Integritätsnachweis.",
        "page_prefix": "Seite ",
        "page_of": " von ",
        "page_suffix": "",
    },
    "it": {
        "informed_consent": "Consenso informato",
        "consent_revocation_header": "Revoca del consenso",
        "consent_revocation_text": "Il firmatario revoca il consenso precedente.",
        "patient": "Paziente",
        "id_document": "Documento d'identità",
        "dob": "Data di nascita",
        "practitioner": "Medico",
        "license_no": "Albo n.",
        "registration_number": "N. licenza",
        "patient_signature": "Firma del paziente",
        "consent_patient": "Paziente",
        "consent_guardian": "Tutore legale",
        "consent_representative": "Rappresentante",
        "consent_id_document": "Documento d'identità",
        "consent_draft": "BOZZA",
        "signed_on": "Firmato il {date}",
        "integrity_note": "Documento con impronta di integrità registrata.",
        "page_prefix": "Pagina ",
        "page_of": " di ",
        "page_suffix": "",
    },
    "hu": {
        "informed_consent": "Tájékozott beleegyezés",
        "consent_revocation_header": "Beleegyezés visszavonása",
        "consent_revocation_text": "Az aláíró visszavonja a korábbi beleegyezést.",
        "patient": "Páciens",
        "id_document": "Személyazonosító okmány",
        "dob": "Születési dátum",
        "practitioner": "Kezelőorvos",
        "license_no": "Pecsétszám",
        "registration_number": "Engedélyszám",
        "patient_signature": "Páciens aláírása",
        "consent_patient": "Páciens",
        "consent_guardian": "Törvényes gyám",
        "consent_representative": "Képviselő",
        "consent_id_document": "Személyazonosító okmány",
        "consent_draft": "TERVEZET",
        "signed_on": "Aláírva: {date}",
        "integrity_note": "Rögzített integritási lenyomattal ellátott dokumentum.",
        "page_prefix": "",
        "page_of": " / ",
        "page_suffix": ". oldal",
    },
    "pl": {
        "informed_consent": "Świadoma zgoda",
        "consent_revocation_header": "Wycofanie zgody",
        "consent_revocation_text": "Podpisujący wycofuje wcześniejszą zgodę.",
        "patient": "Pacjent",
        "id_document": "Dokument tożsamości",
        "dob": "Data urodzenia",
        "practitioner": "Lekarz prowadzący",
        "license_no": "PWZ nr",
        "registration_number": "Nr licencji",
        "patient_signature": "Podpis pacjenta",
        "consent_patient": "Pacjent",
        "consent_guardian": "Opiekun prawny",
        "consent_representative": "Przedstawiciel",
        "consent_id_document": "Dokument tożsamości",
        "consent_draft": "PROJEKT",
        "signed_on": "Podpisano: {date}",
        "integrity_note": "Dokument z zarejestrowanym skrótem integralności.",
        "page_prefix": "Strona ",
        "page_of": " z ",
        "page_suffix": "",
    },
    "hi": {
        "informed_consent": "सूचित सहमति",
        "consent_revocation_header": "सहमति निरस्तीकरण",
        "consent_revocation_text": "हस्ताक्षरकर्ता पूर्व सहमति को निरस्त करते हैं।",
        "patient": "मरीज़",
        "id_document": "पहचान पत्र",
        "dob": "जन्म तिथि",
        "practitioner": "चिकित्सक",
        "license_no": "पंजीकरण सं.",
        "registration_number": "पंजीकरण संख्या",
        "patient_signature": "मरीज़ के हस्ताक्षर",
        "consent_patient": "मरीज़",
        "consent_guardian": "कानूनी अभिभावक",
        "consent_representative": "प्रतिनिधि",
        "consent_id_document": "पहचान पत्र",
        "consent_draft": "प्रारूप",
        "signed_on": "हस्ताक्षर तिथि: {date}",
        "integrity_note": "पंजीकृत अखंडता हैश सहित दस्तावेज़।",
        "page_prefix": "पृष्ठ ",
        "page_of": " / ",
        "page_suffix": "",
    },
    "ta": {
        "informed_consent": "தகவலறிந்த ஒப்புதல்",
        "consent_revocation_header": "ஒப்புதல் ரத்து",
        "consent_revocation_text": "கையொப்பமிட்டவர் முந்தைய ஒப்புதலை ரத்து செய்கிறார்.",
        "patient": "நோயாளி",
        "id_document": "அடையாள ஆவணம்",
        "dob": "பிறந்த தேதி",
        "practitioner": "மருத்துவர்",
        "license_no": "பதிவு எண்",
        "registration_number": "உரிம எண்",
        "patient_signature": "நோயாளி கையொப்பம்",
        "consent_patient": "நோயாளி",
        "consent_guardian": "சட்டப்பூர்வ பாதுகாவலர்",
        "consent_representative": "பிரதிநிதி",
        "consent_id_document": "அடையாள எண்",
        "consent_draft": "வரைவு",
        "signed_on": "கையொப்பமிட்ட தேதி: {date}",
        "integrity_note": "பதிவு செய்யப்பட்ட ஒருமைப்பாட்டு சரிபார்ப்பு ஆவணம்.",
        "page_prefix": "பக்கம் ",
        "page_of": " / ",
        "page_suffix": "",
    },
    "te": {
        "informed_consent": "సమాచారంతో కూడిన సమ్మతి",
        "consent_revocation_header": "సమ్మతి ఉపసంహరణ",
        "consent_revocation_text": "సంతకం చేసిన వ్యక్తి మునుపటి సమ్మతిని ఉపసంహరించుకుంటున్నారు.",
        "patient": "రోగి",
        "id_document": "గుర్తింపు పత్రం",
        "dob": "పుట్టిన తేదీ",
        "practitioner": "వైద్యుడు",
        "license_no": "నమోదు సంఖ్య",
        "registration_number": "లైసెన్స్ నంబర్",
        "patient_signature": "రోగి సంతకం",
        "consent_patient": "రోగి",
        "consent_guardian": "చట్టపరమైన సంరక్షకుడు",
        "consent_representative": "ప్రతినిధి",
        "consent_id_document": "గుర్తింపు పత్రం",
        "consent_draft": "ముసాయిదా",
        "signed_on": "సంతకం తేదీ: {date}",
        "integrity_note": "నమోదు చేయబడిన సమగ్రత హాష్‌తో కూడిన పత్రం.",
        "page_prefix": "పేజీ ",
        "page_of": " / ",
        "page_suffix": "",
    },
    "ar": {
        "informed_consent": "موافقة مستنيرة",
        "consent_revocation_header": "سحب الموافقة",
        "consent_revocation_text": "يسحب الموقّع الموافقة السابقة.",
        "patient": "المريض",
        "id_document": "وثيقة الهوية",
        "dob": "تاريخ الميلاد",
        "practitioner": "الطبيب المعالج",
        "license_no": "رقم الترخيص",
        "registration_number": "رقم التسجيل",
        "patient_signature": "توقيع المريض",
        "consent_patient": "المريض",
        "consent_guardian": "الوصي القانوني",
        "consent_representative": "الممثل",
        "consent_id_document": "وثيقة الهوية",
        "consent_draft": "مسودة",
        "signed_on": "وُقّع في {date}",
        "integrity_note": "وثيقة ببصمة سلامة مسجّلة.",
        "page_prefix": "صفحة ",
        "page_of": " من ",
        "page_suffix": "",
    },
    "fa": {
        "informed_consent": "رضایت‌نامه آگاهانه",
        "consent_revocation_header": "لغو رضایت‌نامه",
        "consent_revocation_text": "امضاکننده رضایت قبلی را لغو می‌کند.",
        "patient": "بیمار",
        "id_document": "مدرک شناسایی",
        "dob": "تاریخ تولد",
        "practitioner": "پزشک معالج",
        "license_no": "شماره نظام پزشکی",
        "registration_number": "شماره مجوز",
        "patient_signature": "امضای بیمار",
        "consent_patient": "بیمار",
        "consent_guardian": "سرپرست قانونی",
        "consent_representative": "نماینده",
        "consent_id_document": "مدرک شناسایی",
        "consent_draft": "پیش‌نویس",
        "signed_on": "امضا شده در {date}",
        "integrity_note": "سند دارای کد یکپارچگی ثبت‌شده.",
        "page_prefix": "صفحه ",
        "page_of": " از ",
        "page_suffix": "",
    },
    "zh-CN": {
        "informed_consent": "知情同意书",
        "consent_revocation_header": "撤销同意书",
        "consent_revocation_text": "签署人撤销此前作出的同意。",
        "patient": "患者",
        "id_document": "身份证件",
        "dob": "出生日期",
        "practitioner": "主诊医师",
        "license_no": "执业证号",
        "registration_number": "机构登记号",
        "patient_signature": "患者签名",
        "consent_patient": "患者",
        "consent_guardian": "法定监护人",
        "consent_representative": "代理人",
        "consent_id_document": "身份证件",
        "consent_draft": "草稿",
        "signed_on": "签署时间：{date}",
        "integrity_note": "已记录完整性校验摘要的文件。",
        "page_prefix": "第 ",
        "page_of": " 页 / 共 ",
        "page_suffix": " 页",
    },
}
CONSENT_PDF_LABELS["pt-BR"] = CONSENT_PDF_LABELS["pt"]

_FONT_STACK = (
    "'Noto Sans', 'Helvetica Neue', Arial, 'Noto Sans CJK SC', "
    "'Noto Sans Tamil', 'Noto Sans Telugu', 'Noto Sans Devanagari', "
    "'Noto Sans Arabic', sans-serif"
)


def _nowrap(value: str) -> str:
    """Keep a phone number on one line: its spaces become non-breaking spaces."""
    return " ".join(value.split()).replace(" ", "\u00a0")


def _css_string(value: str) -> str:
    """Escape a plain string for use inside a CSS double-quoted ``content`` value."""
    # ASCII whitespace only: ``str.split()`` would also eat non-breaking spaces.
    single_line = re.sub(r"[ \t\r\n]+", " ", value).strip()
    return single_line.replace("\\", "\\\\").replace('"', '\\"')


def _css_page_token(value: str) -> str:
    """Escape a page-counter fragment, preserving edge spaces as non-breaking spaces.

    WeasyPrint collapses plain ASCII whitespace adjacent to ``counter(...)`` in
    ``@page`` margin-box ``content`` declarations; emitting a literal U+00A0
    (not a CSS hex escape, which would absorb following hex letters like ``d``
    or ``e`` in ``de``) keeps consistent spacing in every locale.
    """
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    if escaped.startswith(" "):
        escaped = "\u00a0" + escaped[1:]
    if escaped.endswith(" "):
        escaped = escaped[:-1] + "\u00a0"
    return escaped


def _format_address(address: dict | None) -> str:
    if not address:
        return ""
    parts = []
    if address.get("street"):
        parts.append(str(address["street"]))
    city_line = " ".join(
        filter(None, [str(address.get("postal_code") or ""), str(address.get("city") or "")])
    )
    if city_line:
        parts.append(city_line)
    if address.get("country"):
        parts.append(str(address["country"]))
    return ", ".join(parts)


def resolve_letterhead(clinic: Any) -> dict[str, str]:
    raw: dict[str, Any] = {}
    if clinic is not None and isinstance(getattr(clinic, "settings", None), dict):
        doc_block = clinic.settings.get("documents") or {}
        if isinstance(doc_block, dict):
            raw = doc_block.get("letterhead") or {}
    if clinic is None:
        return {
            "name": "",
            "address": "",
            "phone": "",
            "email": "",
            "registration_number": "",
            "logo": "",
        }

    def pick(key: str, native: str) -> str:
        val = raw.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
        return (native or "").strip()

    address = _format_address(getattr(clinic, "address", None))
    return {
        "name": pick("name", getattr(clinic, "name", None) or "Dental Clinic"),
        "address": pick("address", address),
        "phone": pick("phone", getattr(clinic, "phone", None) or ""),
        "email": pick("email", getattr(clinic, "email", None) or ""),
        "registration_number": pick("registration_number", getattr(clinic, "tax_id", None) or ""),
        "logo": str(raw.get("logo") or "").strip(),
    }


def patient_id_document(patient: Any, overrides: dict[str, Any]) -> str:
    number = (getattr(patient, "national_id", None) or "").strip()
    if number:
        kind = (getattr(patient, "national_id_type", None) or "").strip().upper()
        return f"{kind} {number}" if kind else number
    override = overrides.get("patient_id_document")
    if isinstance(override, str) and override.strip():
        return override.strip()
    return ""


def patient_birth(patient: Any, overrides: dict[str, Any], locale: str) -> str:
    dob = getattr(patient, "date_of_birth", None)
    if dob is None:
        raw = overrides.get("patient_birth_date")
        if isinstance(raw, date):
            dob = raw
        elif isinstance(raw, str) and raw.strip():
            try:
                dob = date.fromisoformat(raw.strip())
            except ValueError:
                dob = None
    return format_pdf_date(dob, locale) if dob is not None else ""


def professional_info(professional: Any, overrides: dict[str, Any]) -> tuple[str, str]:
    """Return ``(full_name, license_number)``; both empty for legacy drafts without a practitioner."""
    if professional is None:
        return "", ""
    first = (getattr(professional, "first_name", None) or "").strip()
    last = (getattr(professional, "last_name", None) or "").strip()
    name = " ".join(part for part in (first, last) if part)
    license_no = (getattr(professional, "professional_id", None) or "").strip()
    if not license_no:
        override = overrides.get("professional_license")
        if isinstance(override, str) and override.strip():
            license_no = override.strip()
    return name, license_no


def render_consent_html(
    document: Any,
    clinic: Any,
    patient: Any,
    *,
    locale: str = "es",
    professional: Any = None,
) -> str:
    """Build the self-contained HTML for an informed consent or revocation PDF."""
    labels = CONSENT_PDF_LABELS.get(locale, CONSENT_PDF_LABELS["en"])
    header = resolve_letterhead(clinic)
    content = getattr(document, "content", None) or {}
    overrides = content.get("overrides") if isinstance(content.get("overrides"), dict) else {}

    is_revocation = content.get("purpose") == "revoke"
    kicker = labels["consent_revocation_header"] if is_revocation else labels["informed_consent"]
    doc_title = (getattr(document, "title", None) or "").strip() or kicker

    signature_raw = content.get("signature")
    signature = str(signature_raw) if isinstance(signature_raw, str) and signature_raw else ""
    is_draft = not bool(signature)

    # Header brand: letterhead logo when present, clinic name text otherwise.
    logo_html = letterhead_logo_html(header, css_class="clinic-logo")
    brand_html = (
        f'<div class="clinic-logo-wrap">{logo_html}</div>'
        if logo_html
        else f'<div class="clinic-name">{escape(header["name"])}</div>'
    )

    detail_line_1 = " · ".join(
        escape(part)
        for part in (header["address"], _nowrap(header["phone"]), header["email"])
        if part
    )
    detail_line_2 = (
        f"{escape(labels['registration_number'])}: {escape(header['registration_number'])}"
        if header["registration_number"]
        else ""
    )
    clinic_details_html = "<br>".join(line for line in (detail_line_1, detail_line_2) if line)

    # Metadata strip: Patient, ID document (when known), DOB (when known), Practitioner (when set).
    patient_name = ""
    if patient is not None:
        patient_name = " ".join(
            part
            for part in (
                (getattr(patient, "first_name", None) or "").strip(),
                (getattr(patient, "last_name", None) or "").strip(),
            )
            if part
        )
    id_document = patient_id_document(patient, overrides)
    birth_date = patient_birth(patient, overrides, locale)
    prof_name, prof_license = professional_info(professional, overrides)

    meta_items: list[tuple[str, str, str]] = [
        (labels["patient"], patient_name or "—", ""),
    ]
    if id_document:
        meta_items.append((labels["id_document"], id_document, ""))
    if birth_date:
        meta_items.append((labels["dob"], birth_date, ""))
    if prof_name:
        sub = f"{labels['license_no']} {prof_license}" if prof_license else ""
        meta_items.append((labels["practitioner"], prof_name, sub))

    meta_cells_html = "".join(
        '<div class="meta-cell">'
        f'<div class="meta-label">{escape(label)}</div>'
        f'<div class="meta-value">{escape(value)}</div>'
        + (f'<div class="meta-sub">{escape(sub)}</div>' if sub else "")
        + "</div>"
        for label, value, sub in meta_items
    )

    # Body: rendered exclusively from content["text"] via consent_markdown.
    body_html = render_consent_body(content.get("text"))
    value_css = list_value_css(body_html)

    revocation_html = (
        f'<div class="revocation-box">{escape(labels["consent_revocation_text"])}</div>'
        if is_revocation
        else ""
    )

    # Signature block (never splits across pages).
    if signature:
        rel_key = f"consent_{content.get('relationship_to_patient', '')}"
        relationship = labels.get(rel_key, "")
        signer_name = str(content.get("signer_name") or "").strip()
        signer_id_val = (content.get("signer_id_document") or "").strip()
        signer_parts = [p for p in (signer_name, relationship) if p]
        if signer_id_val:
            signer_parts.append(f"{labels['consent_id_document']}: {signer_id_val}")
        patient_sig_caption = " · ".join(signer_parts)
        patient_sig_visual = (
            '<div class="sig-area"><div class="sig-area-inner">'
            f'<img class="sig-img" src="{escape(signature)}" alt="" />'
            "</div></div>"
        )
    else:
        patient_sig_caption = (
            f"{labels['patient_signature']} · {patient_name}"
            if patient_name
            else labels["patient_signature"]
        )
        patient_sig_visual = '<div class="sig-area sig-area-blank"></div>'

    patient_sig_col = (
        '<div class="sig-col">'
        f"{patient_sig_visual}"
        f'<div class="sig-line">{escape(patient_sig_caption)}</div>'
        "</div>"
    )

    # Consents the clinic collects as data controller (WhatsApp, RGPD…) have no
    # practitioner: the clinic is named there instead.
    prof_sig_col = ""
    prof_sig_caption = ""
    if prof_name:
        prof_sig_parts = [prof_name]
        if prof_license:
            prof_sig_parts.append(f"{labels['license_no']} {prof_license}")
        prof_sig_caption = " · ".join(prof_sig_parts)
    elif header.get("name"):
        prof_sig_caption = header["name"]
    if prof_sig_caption:
        prof_sig_col = (
            # Name and licence only: the practitioner does not sign on the tablet, so no
            # empty signature line (decision of the clinic, 23/12).
            '<div class="sig-col sig-col-prof">'
            f'<div class="sig-line sig-line-plain">{escape(prof_sig_caption)}</div>'
            "</div>"
        )

    signed_at = str(content.get("signed_at") or "").strip()
    signed_meta_html = ""
    if signature and signed_at:
        signed_label = labels["signed_on"].format(date=signed_at)
        signed_meta_html = (
            f'<div class="sig-meta">{escape(signed_label)} · '
            f"{escape(labels['integrity_note'])}</div>"
        )

    draft_badge_html = (
        f'<div class="draft-badge">{escape(labels["consent_draft"])}</div>' if is_draft else ""
    )

    # Page footer (WeasyPrint @page margin boxes; no "Generated with DentalPin").
    footer_clinic = _css_string(
        " · ".join(
            part for part in (header["name"], header["address"], _nowrap(header["phone"])) if part
        )
    )
    page_expr = (
        f'"{_css_page_token(labels["page_prefix"])}" counter(page) '
        f'"{_css_page_token(labels["page_of"])}" counter(pages)'
        + (f' "{_css_page_token(labels["page_suffix"])}"' if labels["page_suffix"] else "")
    )
    is_rtl = locale in RTL_LOCALES
    rtl_attr = ' dir="rtl"' if is_rtl else ""
    if is_rtl:
        bottom_left_content = page_expr
        bottom_right_content = f'"{footer_clinic}"'
        bottom_left_align = "left"
        bottom_right_align = "right"
        bottom_left_width, bottom_right_width = "24%", "76%"
    else:
        bottom_left_content = f'"{footer_clinic}"'
        bottom_right_content = page_expr
        bottom_left_align = "left"
        bottom_right_align = "right"
        bottom_left_width, bottom_right_width = "76%", "24%"

    extra_list_style = f"<style>{value_css}</style>" if value_css else ""

    return f"""<!DOCTYPE html>
<html lang="{escape(locale)}"{rtl_attr}>
<head>
    <meta charset="UTF-8">
    <title>{escape(doc_title)} — {escape(patient_name)}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        @page {{
            size: A4;
            margin: 16mm 18mm 20mm 18mm;
            @bottom-left {{
                content: {bottom_left_content};
                font-family: {_FONT_STACK};
                font-size: 7.5pt;
                color: #516875;
                border-top: 0.75pt solid #cfe2e5;
                padding-top: 3mm;
                vertical-align: top;
                text-align: {bottom_left_align};
                width: {bottom_left_width};
            }}
            @bottom-center {{
                content: "\u00a0";
                width: 0;
                font-size: 7.5pt;
                border-top: 0.75pt solid #cfe2e5;
                padding-top: 3mm;
            }}
            @bottom-right {{
                content: {bottom_right_content};
                font-family: {_FONT_STACK};
                font-size: 7.5pt;
                color: #516875;
                border-top: 0.75pt solid #cfe2e5;
                padding-top: 3mm;
                vertical-align: top;
                text-align: {bottom_right_align};
                white-space: nowrap;
                width: {bottom_right_width};
            }}
        }}
        body {{
            font-family: {_FONT_STACK};
            font-size: 9.5pt;
            line-height: 1.5;
            color: #172332;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 16px;
            padding-bottom: 10px;
            margin-bottom: 16px;
            border-bottom: 1pt solid #cfe2e5;
        }}
        .clinic-brand {{
            max-width: 68%;
        }}
        .clinic-logo-wrap {{
            margin-bottom: 4px;
        }}
        .clinic-logo {{
            max-height: 18mm;
            max-width: 56mm;
            display: block;
        }}
        .clinic-name {{
            font-size: 14.5pt;
            font-weight: 700;
            color: #126d77;
            line-height: 1.2;
            margin-bottom: 3px;
        }}
        .clinic-details {{
            font-size: 8pt;
            color: #516875;
            line-height: 1.4;
        }}
        .header-right {{
            text-align: end;
            flex-shrink: 0;
        }}
        .doc-kicker {{
            font-size: 8.5pt;
            font-weight: 600;
            letter-spacing: 0.02em;
            color: #516875;
        }}
        .draft-badge {{
            display: inline-block;
            margin-top: 6px;
            padding: 2px 8px;
            border-radius: 3px;
            border: 1pt solid #e8896a;
            background: #fff5f1;
            color: #b54d2b;
            font-size: 7.5pt;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
        }}
        .title-block {{
            margin-bottom: 14px;
        }}
        .consent-title {{
            display: inline-block;
            font-size: 15.5pt;
            font-weight: 700;
            color: #126d77;
            line-height: 1.25;
            padding-bottom: 4px;
            border-bottom: 2.5pt solid #e8896a;
            overflow-wrap: anywhere;
        }}
        .meta-strip {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px 20px;
            background: #eaf8fa;
            border: 0.5pt solid #cfe2e5;
            border-radius: 5px;
            padding: 9px 14px;
            margin-bottom: 18px;
        }}
        .meta-cell {{
            min-width: 0;
            flex: 1 1 110px;
            overflow-wrap: anywhere;
        }}
        .meta-label {{
            font-size: 6.8pt;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #126d77;
            margin-bottom: 2px;
        }}
        .meta-value {{
            font-size: 9pt;
            font-weight: 500;
            color: #172332;
        }}
        .meta-sub {{
            font-size: 7.8pt;
            color: #516875;
            margin-top: 1px;
        }}
        .consent-body {{
            color: #172332;
            overflow-wrap: anywhere;
        }}
        .consent-body p {{
            margin-bottom: 7px;
        }}
        .consent-body h2, .consent-body h3, .consent-body h4 {{
            font-weight: 700;
            color: #126d77;
            break-after: avoid;
            page-break-after: avoid;
            overflow-wrap: anywhere;
        }}
        .consent-body h2 {{
            font-size: 11pt;
            margin: 15px 0 7px;
            padding-bottom: 3px;
            border-bottom: 0.75pt solid #cfe2e5;
        }}
        .consent-body h3 {{
            font-size: 10pt;
            margin: 13px 0 6px;
            padding-bottom: 2px;
            border-bottom: 0.5pt solid #cfe2e5;
        }}
        .consent-body h4 {{
            font-size: 9.5pt;
            color: #279ca9;
            margin: 10px 0 5px;
        }}
        .consent-body ul, .consent-body ol {{
            padding-inline-start: 18px;
            margin: 4px 0 9px;
        }}
        .consent-body li {{
            margin-bottom: 4px;
        }}
        .consent-body > :first-child {{
            margin-top: 0;
        }}
        .consent-body > :last-child {{
            margin-bottom: 0;
        }}
        /* The signature block never sits alone: the last blocks of the text it
           certifies stay with it on the same page. */
        .consent-body {{
            break-after: avoid;
            page-break-after: avoid;
        }}
        .consent-body > :nth-last-child(-n+3) {{
            break-after: avoid;
            page-break-after: avoid;
        }}
        .consent-body > p:nth-last-child(-n+2) {{
            break-inside: avoid;
            page-break-inside: avoid;
        }}
        .consent-body > :last-child li:last-child {{
            break-before: avoid;
            page-break-before: avoid;
        }}
        .revocation-box {{
            margin-top: 16px;
            padding: 9px 12px;
            background: #eaf8fa;
            border-inline-start: 3pt solid #279ca9;
            color: #172332;
            font-weight: 600;
            font-size: 9pt;
        }}
        .signatures {{
            margin-top: 24px;
            break-inside: avoid;
            page-break-inside: avoid;
        }}
        .sig-row {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 24px;
        }}
        .sig-col {{
            flex: 1 1 0;
            min-width: 0;
            max-width: 48%;
        }}
        .sig-area {{
            display: table;
            width: 100%;
            height: 20mm;
        }}
        .sig-area-inner {{
            display: table-cell;
            vertical-align: bottom;
            padding-bottom: 4px;
        }}
        .sig-area-blank {{
            height: 20mm;
        }}
        .sig-img {{
            max-width: 52mm;
            max-height: 18mm;
            width: auto;
            height: auto;
            display: block;
        }}
        .sig-line {{
            border-top: 0.75pt solid #516875;
            padding-top: 5px;
            font-size: 8pt;
            color: #172332;
            overflow-wrap: anywhere;
        }}
        .sig-line-plain {{
            border-top: none;
            padding-top: 0;
        }}
        .sig-col-prof {{
            align-self: flex-end;
            text-align: right;
        }}
        .sig-meta {{
            margin-top: 8px;
            font-size: 7.5pt;
            color: #516875;
        }}
    </style>
    {extra_list_style}
</head>
<body>
    <div class="header">
        <div class="clinic-brand">
            {brand_html}
            <div class="clinic-details">{clinic_details_html}</div>
        </div>
        <div class="header-right">
            <div class="doc-kicker">{escape(kicker)}</div>
            {draft_badge_html}
        </div>
    </div>

    <div class="title-block">
        <h1 class="consent-title">{escape(doc_title)}</h1>
    </div>

    <div class="meta-strip">
        {meta_cells_html}
    </div>

    <div class="consent-body">{body_html}</div>

    {revocation_html}

    <div class="signatures">
        <div class="sig-row">
            {patient_sig_col}
            {prof_sig_col}
        </div>
        {signed_meta_html}
    </div>
</body>
</html>
"""
