"""Clinic letterhead overrides shared by the generated PDFs.

The documents module stores them under
``clinic.settings["documents"]["letterhead"]`` (Settings > Billing > Document
letterhead). Quotes and invoices read the same block here, so neither module
has to import ``documents``; every unset key falls back to the clinic profile.
"""

from __future__ import annotations

from html import escape
from typing import Any


def letterhead_overrides(clinic: Any) -> dict[str, str]:
    """Non-blank string overrides, or ``{}`` when none are saved."""
    settings = getattr(clinic, "settings", None)
    if not isinstance(settings, dict):
        return {}
    block = settings.get("documents")
    letterhead = block.get("letterhead") if isinstance(block, dict) else None
    if not isinstance(letterhead, dict):
        return {}
    return {k: v.strip() for k, v in letterhead.items() if isinstance(v, str) and v.strip()}


def letterhead_logo_html(letterhead: dict[str, str], css_class: str = "clinic-logo") -> str:
    """``<img>`` for an inline logo; ``""`` otherwise.

    Only ``data:image/`` URIs: a URL here would make WeasyPrint fetch it
    while rendering.
    """
    logo = letterhead.get("logo") or ""
    if not logo.startswith("data:image/"):
        return ""
    return f'<img class="{css_class}" src="{escape(logo)}" alt="" />'
