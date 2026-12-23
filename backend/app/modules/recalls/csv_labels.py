"""Words for the reason / priority / status codes in the CSV export (#1828).

The call list renders these codes through the module's own UI messages
(``frontend/i18n/locales/<lang>.json`` → ``recalls.reasons``,
``recalls.priority``, ``recalls.status``). The export reads the same
files, so the file says what the screen said and there is no second copy
of the wording to keep in step.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

_LOCALES_DIR = Path(__file__).parent / "frontend" / "i18n" / "locales"
_FIELDS = ("reasons", "priority", "status")


@cache
def _labels(lang: str) -> dict[str, dict[str, str]]:
    path = _LOCALES_DIR / f"{lang}.json"
    if not path.is_file():
        return {}
    messages = json.loads(path.read_text(encoding="utf-8")).get("recalls", {})
    return {field: messages.get(field) or {} for field in _FIELDS}


def recall_label(field: str, code: str, locale: str | None) -> str:
    """``code`` in ``locale`` (``pt-BR`` → ``pt``, a language the module
    has no words for → English), or the code itself if none has it."""
    lang = (locale or "en").replace("_", "-")
    for candidate in (lang, lang.split("-")[0], "en"):
        label = _labels(candidate).get(field, {}).get(code)
        if label:
            return label
    return code
