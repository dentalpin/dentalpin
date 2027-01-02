"""Tidy a person's name that was typed or imported entirely in capitals.

``GARCÍA LÓPEZ`` becomes ``García López``. Many sources shout:
legacy-system exports, paper forms typed in by reception, patients filling
a form on a phone with caps lock on. Names shown in capitals are hard to
read and look wrong on printed documents.

The rule is deliberately conservative. A value is rewritten only when it is
*entirely* uppercase Latin letters, and only when the result can be produced
without guessing. Everything uncertain comes back untouched:

* a value that already has any lowercase letter (``McDonald``, ``García LÓPEZ``);
* digits or symbols, non-Latin scripts, one or two letters;
* organisation words (``SL``, ``CLINIC``…): not a person;
* prefixes whose case convention varies (``van``/``Van``, ``von``, ``der``…).

Accents are never added or removed. Small particles (``de``, ``del``, ``la``,
``y``…) stay lowercase unless they open the name; hyphens, apostrophes
(``O'Brien``), ordinals (``Mª``), ``Mc…`` and initials (``J.M.``) are kept.
"""

from __future__ import annotations

import re
import unicodedata

_PARTICLES = frozenset(
    {"de", "del", "la", "las", "los", "y", "e", "i", "da", "das", "do", "dos", "di"}
)
_ROMAN = frozenset({"II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII"})
# Prefixes written both ways (van / Van): the casing can't be guessed.
_AMBIGUOUS = frozenset({"VAN", "VON", "DER", "DEN", "TER", "TEN", "LE"})
_ORGANISATION = frozenset(
    {
        "SL", "SLU", "SA", "SAU", "SLL", "SC", "SCP", "CB", "LTD", "LLC", "INC", "GMBH", "SRL", "SPA",
        "CLINICA", "CLÍNICA", "CLINIC", "ASOCIACION", "ASOCIACIÓN", "FUNDACION", "FUNDACIÓN",
        "AYUNTAMIENTO", "SOCIEDAD", "COMUNIDAD", "HERMANOS", "HNOS", "HIJOS", "CIA", "COLEGIO",
        "INSTITUTO", "HOTEL", "RESTAURANTE", "TALLERES", "CONSTRUCCIONES", "SERVICIOS", "GRUPO",
        "EMPRESA", "FARMACIA", "CENTRO", "ASESORIA", "ASESORÍA", "COMPANY", "FOUNDATION",
    }
)  # fmt: skip
_VOWELS = frozenset("aeiouáéíóúüàèìòùâêîôû")
_SEPARATORS = re.compile(r"([-'’.ªº])")
_MC = re.compile(r"MC[^\W\d_]{3,}", re.IGNORECASE)
_ALLOWED = re.compile(r"[^\w\s\-'’.ªº]|\d|_")


def _letters(text: str) -> str:
    return "".join(c for c in text if c.isalpha() and c not in "ªº")


def _has_lower(text: str) -> bool:
    # ª and º count as lowercase letters in Unicode but are ordinal marks here.
    return any(c.islower() and c not in "ªº" for c in text)


def _is_latin(text: str) -> bool:
    return all(unicodedata.name(c, "").startswith("LATIN") for c in _letters(text))


def _cap(part: str) -> str:
    return part[:1].upper() + part[1:].lower()


def _token(token: str, index: int, count: int) -> str:
    letters = _letters(token)
    if 0 < index < count - 1 and token.lower() in _PARTICLES:
        return token.lower()
    if token.isalpha() and letters.upper() in _ROMAN:
        return token.upper()
    if re.fullmatch(r"[^\W\d_]{2}", token) and not set(letters.lower()) & _VOWELS:
        return token.upper()  # "JM": initials, not a word
    if _MC.fullmatch(token):
        return "Mc" + _cap(token[2:])
    pieces = _SEPARATORS.split(token)
    out: list[str] = []
    for part in pieces:
        out.append(part if _SEPARATORS.fullmatch(part) or not part else _cap(part))
    return "".join(out)


def normalize_person_name(value: str | None) -> str | None:
    """Return ``value`` in name case when it is entirely uppercase, else unchanged."""
    if not value:
        return value
    letters = _letters(value)
    if not letters or _has_lower(value) or not any(c.isupper() for c in letters):
        return value
    if _ALLOWED.search(value) or not _is_latin(value) or len(letters) <= 2:
        return value
    words = [re.sub(r"[.\-'’]", "", w).upper() for w in value.split()]
    if any(w in _ORGANISATION or w in _AMBIGUOUS for w in words) or re.search(
        r"\b[SC]\.[LAC]\.", value.upper()
    ):
        return value
    chunks = re.split(r"(\s+)", value)
    total = sum(1 for c in chunks if c.strip())
    out: list[str] = []
    position = 0
    for chunk in chunks:
        if chunk.strip():
            out.append(_token(chunk, position, total))
            position += 1
        else:
            out.append(chunk)
    return "".join(out)
