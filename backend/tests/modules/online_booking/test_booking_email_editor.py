"""Booking request emails are editable in the template editor (#1728)."""

from __future__ import annotations

import pytest
from booking_helpers import configure, dispatch, professional, proof_for, tomorrow_at
from sqlalchemy import select

from app.modules.notifications.channels import Channel
from app.modules.notifications.service import NotificationService
from app.modules.notifications.template_editor import (
    EditorValidationError,
    TemplateEditor,
    TemplatePreviewRequest,
)
from app.modules.online_booking.models import BookingRequest

COMMON = {
    "patient_name",
    "clinic_name",
    "locale",
    "appointment_date",
    "appointment_time",
    "clinic_phone",
    "clinic_address",
}
EXPECTED = {
    "booking_received": COMMON,
    "booking_confirmation": COMMON | {"confirm_url", "expires_minutes", "expires_hours"},
    "booking_rejection": COMMON | {"rejection_message"},
}
EXPECTED_OPTIONAL = {
    "booking_received": {"clinic_phone", "clinic_address"},
    "booking_confirmation": {"clinic_phone", "clinic_address", "expires_hours"},
    "booking_rejection": {"clinic_phone", "clinic_address", "rejection_message"},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(EXPECTED))
async def test_selection_preview_and_save(db_session, test_clinic, email_templates, key):
    editor = TemplateEditor(db_session, test_clinic, key, "es", Channel.EMAIL)
    selection = await editor.selection()
    assert selection.editable
    assert {variable.key for variable in selection.variables} == EXPECTED[key]
    assert {v.key for v in selection.variables if v.optional} == EXPECTED_OPTIONAL[key]
    assert selection.current is not None
    assert selection.current.body_html and not selection.has_override
    assert "{% extends" not in selection.current.body_html
    assert selection.current.body_text and "{% autoescape" not in selection.current.body_text

    default = await editor.preview(TemplatePreviewRequest(use_default=True))
    assert default.subject and default.body_html and default.body_text

    draft = await editor.preview(TemplatePreviewRequest(content=selection.current))
    assert draft.subject and draft.body_html and draft.body_text
    minimal = await editor.preview(TemplatePreviewRequest(content=selection.current, minimal=True))
    assert minimal.subject and minimal.body_html

    selection.current.subject = "Custom {{ clinic_name }}"
    await editor.save(selection.current)
    after = await editor.selection()
    assert after.has_override
    assert (await editor.preview(TemplatePreviewRequest())).subject.startswith("Custom ")

    assert await editor.restore()
    restored = await editor.selection()
    assert not restored.has_override


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("key", "bad_var"),
    [
        ("booking_rejection", "confirm_url"),
        ("booking_confirmation", "rejection_message"),
    ],
)
async def test_unknown_variables_are_rejected(
    db_session, test_clinic, email_templates, key, bad_var
):
    editor = TemplateEditor(db_session, test_clinic, key, "es", Channel.EMAIL)
    selection = await editor.selection()
    assert selection.current is not None
    selection.current.body_html = f"<p>{{{{ {bad_var} }}}}</p>"
    with pytest.raises(EditorValidationError) as exc_info:
        await editor.save(selection.current)
    assert exc_info.value.error.code == "unknown_variable"
    assert exc_info.value.error.variable == bad_var


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(EXPECTED))
async def test_whatsapp_is_refused(client, auth_headers, test_clinic, key):
    response = await client.get(
        f"/api/v1/notifications/templates/editor/{key}",
        params={"channel": "whatsapp", "locale": "es"},
        headers=auth_headers,
    )
    assert response.status_code == 422
    assert "email_only" in response.text


@pytest.mark.asyncio
async def test_clinic_copy_is_used_at_dispatch(
    client, auth_headers, db_session, test_clinic, open_hours, delivery
):
    configured = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, configured.id)

    confirm_editor = TemplateEditor(
        db_session, test_clinic, "booking_confirmation", "es", Channel.EMAIL
    )
    confirm_sel = await confirm_editor.selection()
    assert confirm_sel.current is not None
    confirm_sel.current.subject = "Mi asunto {{ appointment_date }}"
    confirm_sel.current.body_html = (
        "<p>Hola {{ patient_name }}, confirma: {{ confirm_url }} "
        "en {{ expires_minutes }} minutos</p>"
    )
    confirm_sel.current.body_text = "Texto {{ patient_name }}: {{ confirm_url }}"
    await confirm_editor.save(confirm_sel.current)
    assert (
        await NotificationService.get_template(
            db_session, test_clinic.id, "booking_confirmation", "es"
        )
    ).clinic_id == test_clinic.id

    reject_editor = TemplateEditor(
        db_session, test_clinic, "booking_rejection", "es", Channel.EMAIL
    )
    reject_sel = await reject_editor.selection()
    assert reject_sel.current is not None
    reject_sel.current.subject = "Rechazo personalizado {{ clinic_name }}"
    reject_sel.current.body_html = (
        "<p>Lo sentimos {{ patient_name }}: {{ rejection_message | default('') }}</p>"
    )
    reject_sel.current.body_text = "Motivo: {{ rejection_message | default('') }}"
    await reject_editor.save(reject_sel.current)

    response = await client.post(
        f"/api/v1/online_booking/public/{test_clinic.id}/requests",
        json={
            "start_time": tomorrow_at(16).isoformat(),
            "contact_name": "Synthetic",
            "contact_email": "custom@example.com",
            "language": "es",
            "contact_phone": "+34600123456",
            "reason": "checkup",
            "altcha": proof_for(test_clinic.id),
        },
    )
    assert response.status_code == 201, response.text
    assert await dispatch(db_session) == 1
    sent = delivery[0]
    assert sent.subject.startswith("Mi asunto ")
    assert "Hola Synthetic, confirma: " in sent.body_html and "#token=" in sent.body_html
    assert "Texto Synthetic: " in sent.body_text and "#token=" in sent.body_text

    row = await db_session.scalar(select(BookingRequest))
    reject_resp = await client.post(
        f"/api/v1/online_booking/requests/{row.id}/reject",
        json={"message": "Llamar a A & B"},
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
    )
    assert reject_resp.status_code == 200, reject_resp.text
    assert await dispatch(db_session) == 1
    rejected = delivery[1]
    assert rejected.subject.startswith("Rechazo personalizado ")
    assert "Lo sentimos Synthetic: Llamar a A &amp; B" in rejected.body_html
    assert "Motivo: Llamar a A & B" in rejected.body_text
