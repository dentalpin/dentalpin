"""Email ``<html dir>`` follows ``core.pdf_locales.RTL_LOCALES`` (#1329).

``base.html`` used to test ``locale == 'ar'``; it now reads the same
right-to-left list as the PDFs. Every shipped template is rendered in its
own language through the service's real Jinja environment, so Arabic
emails still render right to left and every other language left to right.
Persian has no templates yet (they come with the fa emails), so it is
checked through the English fallback and the notification layout.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.core.email.service import TEMPLATES_DIR, EmailService

SHIPPED = [
    (folder.name, template.stem)
    for folder in sorted(TEMPLATES_DIR.iterdir())
    if folder.is_dir()
    for template in sorted(folder.glob("*.html"))
]


# The one value a shipped template calls a method on (verifactu_cert_expiry).
CONTEXT = {"valid_until": date(2026, 12, 4)}


def _html_tag(html: str) -> str:
    match = re.search(r"<html[^>]*>", html)
    assert match, html[:200]
    return match.group(0)


def _env():
    service = EmailService()
    service._initialize()
    assert service._jinja_env is not None
    return service, service._jinja_env


def test_every_locale_folder_is_covered() -> None:
    assert {locale for locale, _ in SHIPPED} >= {"ar", "en", "es"}


@pytest.mark.parametrize(("locale", "key"), SHIPPED)
def test_shipped_template_direction(locale: str, key: str) -> None:
    # get_template + render (not _render_template) so a template error fails
    # here instead of silently falling back to the English file.
    _, env = _env()
    html = env.get_template(f"{locale}/{key}.html").render({"locale": locale, **CONTEXT})
    direction = "rtl" if locale == "ar" else "ltr"
    assert _html_tag(html) == f'<html lang="{locale}" dir="{direction}">'


@pytest.mark.parametrize(("locale", "direction"), [("fa", "rtl"), ("ar", "rtl"), ("es", "ltr")])
def test_fallback_template_takes_the_requested_direction(locale: str, direction: str) -> None:
    service, _ = _env()
    html = service._render_template("appointment_confirmation", locale, {})
    assert html is not None
    assert _html_tag(html) == f'<html lang="{locale}" dir="{direction}">'


@pytest.mark.parametrize(("locale", "direction"), [("fa", "rtl"), ("ar", "rtl"), ("de", "ltr")])
def test_notification_layout_direction(locale: str, direction: str) -> None:
    service, _ = _env()
    html = service.render_notification_html("<p>Hola</p>", {}, locale)
    assert _html_tag(html) == f'<html lang="{locale}" dir="{direction}">'
