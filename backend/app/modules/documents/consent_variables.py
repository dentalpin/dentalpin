"""Fill ``{{ variable }}`` placeholders when a consent is created from a template (#1171).

Substitution is a plain regex over an explicit allowlist: no Jinja, no
filters, no expressions, no attribute access. It runs once, server-side, at
snapshot time, so the professional sees the filled text, can still edit it
while unsigned, and what gets signed is exactly what was shown. Templates
keep the raw ``{{ ... }}`` text.

Values are inserted as plain text: whitespace is collapsed to one line and
Markdown-significant characters are backslash-escaped, so a patient named
``*Ana*`` or ``1. Foo`` cannot inject formatting into ``render_consent_body``
(which already escapes HTML). A missing value becomes a visible blank
of four em dashes (``————``): not Markdown syntax, so it renders as
written and reads naturally in the edit box, and the professional notices and
types it while editing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import date

from app.core.pdf_locales import format_pdf_date

# What is inserted for a missing value. Em dashes are not Markdown syntax (unlike
# an underscore run, which can pair with another blank into emphasis), so the
# blank needs no escaping and the edit box shows exactly what is printed.
BLANK = "\u2014" * 4

VARIABLE_PATTERN = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")

# Allowlist, in the order shown to template authors. Keep in sync with the
# help text (``documents.consent.variablesHelp``) and the module CLAUDE.md.
VARIABLE_NAMES: tuple[str, ...] = (
    "patient_name",
    "patient_id_document",
    "patient_birth_date",
    "patient_phone",
    "clinic_name",
    "professional_name",
    "professional_license",
    "treatment_teeth",
    "date",
)

# Variables staff are warned about (and can fill in) before handing the tablet
# to the patient when the template actually references them.
COMPLETABLE_VARIABLES: tuple[str, ...] = (
    "patient_id_document",
    "patient_birth_date",
    "patient_phone",
    "professional_license",
    "treatment_teeth",
)

_INLINE_SPECIAL = re.compile(r"([\\*_`])")
# A value that starts like a block marker would turn into a heading or list.
_BLOCK_START = re.compile(r"^(#|[-+]|\d{1,9}(?=[.)]))")
# Template text before a placeholder that still leaves it at a block start:
# nothing, or only list / heading markers ("- ", "1. ", "## ", "- 1. ").
_BLOCK_PREFIX = re.compile(r"\s*(?:(?:[-+*]|\d{1,9}[.)]|#{1,6})\s+)*")
_ALL_DIGITS = re.compile(r"\d{1,9}")


def escape_markdown_value(value: str, *, line_start: bool = True, next_char: str = "") -> str:
    """One line of plain text that renders literally through Markdown.

    ``line_start`` is whether the value lands at a block start (start of a line,
    possibly after list or heading markers), where a leading ``#``, ``-``, ``+``
    or ``1.`` would otherwise open a heading or list. ``next_char`` is the
    template character right after the placeholder: an all-digit value followed
    by ``.`` or ``)`` would also open an ordered list, so that character is
    escaped by ending the value with a backslash.
    """
    text = " ".join(str(value).split())
    text = _INLINE_SPECIAL.sub(r"\\\1", text)
    if not line_start:
        return text
    if next_char in ".)" and next_char and _ALL_DIGITS.fullmatch(text):
        return text + "\\"
    match = _BLOCK_START.match(text)
    if match is None:
        return text
    if match.group(1).isdigit():
        number = match.group(1)
        return f"{number}\\{text[len(number)]}{text[len(number) + 1 :]}"
    return "\\" + text


def build_values(
    *,
    patient,
    clinic_name: str,
    user,
    today: date,
    locale: str,
    overrides: Mapping[str, str | date | None] | None = None,
) -> dict[str, str | None]:
    """Raw (unescaped) values; ``None`` or empty means "missing"."""
    ov = overrides or {}

    def _override_str(key: str, fallback: str | None) -> str | None:
        raw = ov.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
        return fallback

    override_dob = ov.get("patient_birth_date")
    dob: date | None = None
    if isinstance(override_dob, date):
        dob = override_dob
    elif isinstance(override_dob, str) and override_dob.strip():
        try:
            dob = date.fromisoformat(override_dob.strip())
        except ValueError:
            dob = None
    if dob is None:
        dob = getattr(patient, "date_of_birth", None)

    professional_name = f"{user.first_name} {user.last_name}" if user is not None else None
    professional_license = _override_str(
        "professional_license",
        getattr(user, "professional_id", None) if user is not None else None,
    )
    return {
        "patient_name": f"{patient.first_name} {patient.last_name}",
        "patient_id_document": _override_str(
            "patient_id_document", getattr(patient, "national_id", None)
        ),
        "patient_birth_date": format_pdf_date(dob, locale) if dob else None,
        "patient_phone": _override_str("patient_phone", getattr(patient, "phone", None)),
        "clinic_name": clinic_name,
        "professional_name": professional_name,
        "professional_license": professional_license,
        # Typed by staff (or proposed by the form from the treatment); never stored on the patient.
        "treatment_teeth": _override_str("treatment_teeth", None),
        "date": format_pdf_date(today, locale),
    }


def age_and_minor(birth: date | None, today: date) -> tuple[int | None, bool]:
    if birth is None:
        return None, False
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    return age, age < 18


def template_variables_used(text: str) -> list[str]:
    """Allowlisted variable names referenced in ``text``, once each in order."""
    used: list[str] = []
    for match in VARIABLE_PATTERN.finditer(text):
        name = match.group(1)
        if name in VARIABLE_NAMES and name not in used:
            used.append(name)
    return used


def consent_readiness(
    template_body: str,
    values: Mapping[str, str | None],
    *,
    checked_variables: tuple[str, ...] = COMPLETABLE_VARIABLES,
) -> list[str]:
    """Return missing completable variables among those ``template_body`` uses.

    Pure and reusable (shared by consent creation, draft completion and future
    inbox readiness checks). A variable the template does not reference is
    never reported.
    """
    missing: list[str] = []
    for name in template_variables_used(template_body):
        if name not in checked_variables:
            continue
        value = values.get(name)
        if value is None or not str(value).strip():
            missing.append(name)
    return missing


def fill_template_variables(text: str, values: Mapping[str, str | None]) -> tuple[str, list[str]]:
    """Return ``(filled_text, unknown_variable_names)``.

    Unknown names are left verbatim and reported once each, in order of
    appearance. Substituted values are never re-scanned.
    """
    unknown: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in VARIABLE_NAMES:
            if name not in unknown:
                unknown.append(name)
            return match.group(0)
        value = values.get(name)
        if value is None or not str(value).strip():
            return BLANK
        before = text[text.rfind("\n", 0, match.start()) + 1 : match.start()]
        line_start = _BLOCK_PREFIX.fullmatch(before) is not None
        next_char = text[match.end() : match.end() + 1]
        return escape_markdown_value(value, line_start=line_start, next_char=next_char)

    replacer: Callable[[re.Match[str]], str] = replace
    return VARIABLE_PATTERN.sub(replacer, text), unknown
