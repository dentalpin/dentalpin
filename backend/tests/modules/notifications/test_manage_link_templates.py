"""System templates show the cancel / change buttons only when the links exist (#1727)."""

import pytest

from app.core.email import email_service
from app.modules.notifications.template_variables import _EVENT_FIELDS, _OPTIONAL, example_context

LOCALES = ["ar", "de", "en", "es", "fr", "hi", "hu", "it", "pl", "pt", "pt-BR", "ta", "te"]
CANCEL = "https://example.invalid/p/booking/manage/c#t=tok&i=cancel"
CHANGE = "https://example.invalid/p/booking/manage/c#t=tok&i=change"


@pytest.mark.parametrize("key", ["appointment_confirmation", "appointment_reminder"])
@pytest.mark.parametrize("locale", LOCALES)
def test_buttons_render_only_with_links(key, locale):
    template, _ = email_service.bundled_template(key, locale, "html")
    base = {
        "patient_name": "Synthetic Patient",
        "clinic_name": "Synthetic Clinic",
        "appointment_date": "2027-03-08",
        "appointment_time": "09:30",
        "appointment_datetime": "2027-03-08 09:30",
    }
    plain = template.render(base)
    assert "appointment_cancel_url" not in plain and "#t=" not in plain
    full = template.render(
        {**base, "appointment_cancel_url": CANCEL, "appointment_change_url": CHANGE}
    )
    assert CANCEL.replace("&", "&amp;") in full or CANCEL in full
    assert CHANGE.replace("&", "&amp;") in full or CHANGE in full
    only_cancel = template.render({**base, "appointment_cancel_url": CANCEL})
    assert "i=change" not in only_cancel


def test_variables_are_optional_email_only_and_exampled():
    for key in ("appointment_confirmation", "appointment_reminder"):
        assert {"appointment_cancel_url", "appointment_change_url"} <= set(_EVENT_FIELDS[key])
        assert "appointment_cancelled" not in key
    assert {"appointment_cancel_url", "appointment_change_url"} <= _OPTIONAL
    from app.modules.notifications import template_variables as tv

    assert {"appointment_cancel_url", "appointment_change_url"} <= tv._PRIVATE_ON_WHATSAPP
    assert example_context  # example data keeps the editor preview working
