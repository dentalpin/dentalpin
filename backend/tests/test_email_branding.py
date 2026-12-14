"""Synthetic clinic design and delivery, without a network provider."""

import base64
import io
import random
from datetime import date
from uuid import uuid4

import pytest
from lxml import html
from PIL import Image

from app.core.auth.models import Clinic, ClinicBranding
from app.core.email.branding import apply_branding, compact_logo, foreground
from app.core.email.providers.base import EmailResult, EmailStatus
from app.core.email.providers.smtp import SMTPProvider
from app.core.email.service import TEMPLATES_DIR, EmailService
from app.core.plugins import module_registry
from app.modules.notifications.models import ClinicSmtpSettings
from app.modules.online_booking.models import BookingSettings

PATH = "/api/v1/notifications/email-branding"


def png():
    stream = io.BytesIO()
    Image.new("RGB", (800, 120), "green").save(stream, "PNG")
    return stream.getvalue()


def design():
    return {
        "accent_color": "#fff299",
        "logo": {"filename": "mark.png", "data": base64.b64encode(png()).decode()},
    }


@pytest.mark.parametrize(
    "color,expected",
    [
        ("#000000", "#ffffff"),
        ("#757575", "#ffffff"),
        ("#767676", "#000000"),
        ("#ffffff", "#000000"),
    ],
)
def test_contrast(color, expected):
    assert foreground(color) == expected


@pytest.mark.parametrize(
    "path",
    sorted(TEMPLATES_DIR.glob("*/*.html")),
    ids=lambda path: str(path.relative_to(TEMPLATES_DIR)),
)
def test_shared_layout_in_every_locale(path):
    if 'extends "base.html"' not in path.read_text():
        pytest.skip("standalone document")
    service = EmailService()
    template, _ = service.bundled_template(path.stem, path.parent.name, "html")
    body = template.render(
        locale=path.parent.name,
        clinic_name="A & B",
        is_expired=False,
        valid_until=date(2030, 1, 1),
        clinic_phone="example",
        checkin_url="https://example.invalid",
        public_url="https://example.invalid",
    )
    assert apply_branding(body, None).html == body
    assert "linear-gradient" in body
    brand = ClinicBranding(accent_color="#002233")
    rendered = apply_branding(body, brand)
    doc = html.fromstring(rendered.html)
    assert doc.find_class("logo")[0].text == "A & B"
    assert "#002233" in doc.find_class("email-header")[0].get("style")
    assert "Powered by" in rendered.html
    for anchor in doc.iter("a"):
        assert "#002233" in anchor.get("style")
    assert not rendered.content_id


@pytest.mark.parametrize(("accent", "ink"), [("#00695C", "#ffffff"), ("#F4D680", "#000000")])
def test_info_callout_matches_header_and_preserves_other_alerts(accent, ink):
    service = EmailService()
    template, _ = service.bundled_template("appointment_reminder", "es", "html")
    body = template.render(locale="es", clinic_name="Example")
    assert "Recuerda" in body
    assert apply_branding(body, None).html == body
    assert html.fromstring(body).find_class("alert-info")[0].get("style") is None
    brand = ClinicBranding(accent_color=accent)
    expected = f"background:{accent};color:{ink}"
    for preview in (True, False):
        doc = html.fromstring(apply_branding(body, brand, preview=preview).html)
        assert expected in doc.find_class("email-header")[0].get("style")
        assert expected + ";border:0" in doc.find_class("alert-info")[0].get("style")

    fragment = service.render_notification_html(
        '<div class="alert alert-info"><p><a href="#">Info</a></p></div>'
        '<div class="alert alert-warning">Warning</div>',
        {},
        "ar",
    )
    doc = html.fromstring(apply_branding(fragment, brand).html)
    assert doc.get("dir") == "rtl"
    info = doc.find_class("alert-info")[0]
    assert expected in info.get("style")
    assert ink in info.find("p").get("style")
    assert ink in info.find("p/a").get("style")
    assert doc.find_class("alert-warning")[0].get("style") is None


def test_logo_height_alpha_and_no_upscaling():
    for original, expected in [((768, 512), (300, 200)), ((40, 20), (40, 20))]:
        buf = io.BytesIO()
        Image.new("RGBA", original, (0, 100, 50, 128)).save(buf, "PNG")
        with Image.open(io.BytesIO(compact_logo(buf.getvalue()))) as logo:
            assert logo.size == expected
            assert logo.getpixel((0, 0))[3] == 128


async def test_validation_preview_and_restore(client, auth_headers, test_clinic, db_session):
    for invalid in (
        {"accent_color": "#f00"},
        {"accent_color": "#eeeeee;background:red"},
        {"clinic_id": str(uuid4())},
        {"logo": {"filename": "bad.png", "data": "PHN2Zy8+"}},
        {"logo": {"filename": "bad.svg", "data": "PHN2Zy8+"}},
        {"logo": {"filename": "bad.webp", "data": base64.b64encode(png()).decode()}},
        {"logo": {"filename": "big.png", "data": "A" * 700000}},
    ):
        assert (await client.put(PATH, headers=auth_headers, json=invalid)).status_code == 422
    preview = await client.post(PATH + "/preview?locale=ar", headers=auth_headers, json=design())
    assert preview.status_code == 200
    body = preview.json()["data"]
    assert 'dir="rtl"' in body and "data:image/png;base64," in body
    assert "background:#fff299;color:#000000" in body
    assert await db_session.get(ClinicBranding, test_clinic.id) is None
    saved = await client.put(PATH, headers=auth_headers, json=design())
    assert saved.status_code == 200
    logo = base64.b64decode(saved.json()["data"]["logo"]["data"])
    assert Image.open(io.BytesIO(logo)).size == (600, 90)
    editor = await client.post(
        "/api/v1/notifications/templates/editor/appointment_reminder/preview?locale=en&channel=email",
        headers=auth_headers,
        json={"content": {"body_html": "<p>Example</p>"}},
    )
    assert "data:image/png;base64," in editor.json()["data"]["body_html"]
    assert (await client.put(PATH, headers=auth_headers, json={})).status_code == 200
    assert await db_session.get(ClinicBranding, test_clinic.id) is None


async def test_booking_is_optional_and_never_implicitly_applied(
    client, auth_headers, test_clinic, db_session, monkeypatch
):
    db_session.add(
        BookingSettings(clinic_id=test_clinic.id, logo_data=png(), accent_color="#334455")
    )
    await db_session.commit()
    data = (await client.get(PATH, headers=auth_headers)).json()["data"]
    assert data["booking"]["accent_color"] == "#334455" and data["booking"]["logo"]
    assert data["current"] == {"logo": None, "accent_color": None}

    async def denied(*_args):
        return False

    with monkeypatch.context() as patch:
        patch.setattr("app.modules.notifications.branding_router.has_permission_for", denied)
        assert (await client.get(PATH, headers=auth_headers)).json()["data"]["booking"] is None

    active = module_registry.is_active
    monkeypatch.setattr(
        module_registry, "is_active", lambda name: name != "online_booking" and active(name)
    )
    assert (await client.get(PATH, headers=auth_headers)).json()["data"]["booking"] is None

    monkeypatch.setattr("app.core.auth.dependencies.has_permission_for", denied)
    assert (await client.get(PATH, headers=auth_headers)).status_code == 403
    assert (await client.put(PATH, headers=auth_headers, json={})).status_code == 403
    assert (
        await client.post(PATH + "/preview?locale=en", headers=auth_headers, json={})
    ).status_code == 403


async def test_clinic_scoped_mime_and_legacy_documents(
    client, auth_headers, test_clinic, db_session, monkeypatch
):
    other = Clinic(id=uuid4(), name="Other", tax_id="OTHER")
    db_session.add(other)
    await db_session.flush()
    for clinic in (other, test_clinic):
        db_session.add(
            ClinicSmtpSettings(
                clinic_id=clinic.id, host="smtp.example.invalid", provider="smtp", is_active=True
            )
        )
    await db_session.commit()
    forbidden = f"{PATH}?clinic_id={other.id}"
    assert (await client.get(forbidden, headers=auth_headers)).status_code == 403
    assert (await client.put(forbidden, headers=auth_headers, json=design())).status_code == 403
    # Deliberately noisy synthetic JPEG exercises the encoded-size fallback.
    raw = random.Random(1597).randbytes(900 * 300 * 3)
    upload = io.BytesIO()
    Image.frombytes("RGB", (900, 300), raw).save(upload, "JPEG", quality=90)
    payload = design()
    payload["logo"] = {
        "filename": "noise.jpg",
        "data": base64.b64encode(upload.getvalue()).decode(),
    }
    response = await client.put(PATH, headers=auth_headers, json=payload)
    assert response.status_code == 200
    saved = base64.b64decode(response.json()["data"]["logo"]["data"])
    messages = []

    async def capture(self, email):
        messages.append(self._build_message(email))
        return EmailResult(status=EmailStatus.SUCCESS, provider="smtp")

    monkeypatch.setattr(SMTPProvider, "send", capture)
    service = EmailService()
    legacy = "<html><body>Standalone</body></html>"
    for clinic, source in ((test_clinic, None), (other, None), (test_clinic, legacy)):
        await service.send_templated(
            "test@example.invalid",
            "appointment_reminder",
            {"clinic_name": "A & B", "checkin_url": "https://example.invalid"},
            None,
            locale="en",
            db=db_session,
            clinic_id=clinic.id,
            template_html=source,
            template_text="Example",
            wrap_custom_html=True,
        )
    branded, default, standalone = messages
    plain, related = branded.get_payload()
    assert plain.get_content_type() == "text/plain"
    assert related.get_content_type() == "multipart/related"
    content, image = related.get_payload()
    body = content.get_payload(decode=True).decode()
    assert f"cid:{image['Content-ID'][1:-1]}" in body and 'alt="A &amp; B"' in body
    assert image.get_content_disposition() == "inline" and image.get_payload(decode=True) == saved
    assert len(saved) <= 64 * 1024 < len(upload.getvalue())
    assert len(image.as_bytes()) < 90 * 1024
    with Image.open(io.BytesIO(saved)) as logo:
        assert logo.format == "PNG"
        assert logo.width <= 600 and logo.height <= 200
        assert abs(logo.width - 3 * logo.height) <= 1
    assert "data:image" not in body
    assert "background:#fff299;color:#000000 !important" in body
    assert [part.get_content_type() for part in default.get_payload()] == [
        "text/plain",
        "text/html",
    ]
    assert "#fff299" not in default.get_payload(1).get_payload(decode=True).decode()
    assert standalone.get_payload(1).get_payload(decode=True).decode() == legacy
