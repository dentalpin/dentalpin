"""Apply clinic colours to the shared layout after Jinja has escaped its inputs."""

import base64
import io
import re
from dataclasses import dataclass
from email.utils import make_msgid

from lxml import html
from PIL import Image

from app.core.auth.models import ClinicBranding

HEX_COLOR = r"^#[0-9a-fA-F]{6}$"
MAX_INLINE_LOGO_BYTES = 64 * 1024


def compact_logo(png: bytes) -> bytes:
    """Keep the original aspect ratio and alpha, including for noisy images."""
    with Image.open(io.BytesIO(png), formats=["PNG"]) as source:
        # Retry from the original to avoid accumulating resampling artefacts.
        # The final box fits even an incompressible RGBA image in the budget.
        for bounds in ((600, 200), (450, 150), (300, 100), (200, 72)):
            image = source.copy()
            image.thumbnail(bounds, Image.Resampling.LANCZOS)
            if image.mode == "RGBA" and image.getextrema()[3] == (255, 255):
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="PNG", optimize=True)
            if output.tell() <= MAX_INLINE_LOGO_BYTES:
                return output.getvalue()
    raise ValueError("Logo exceeds inline size limit")


def _luminance(color: str) -> float:
    def linear(channel: int) -> float:
        value = channel / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    r, g, b = bytes.fromhex(color[1:])
    return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)


def foreground(color: str) -> str:
    """Choose the higher WCAG contrast ratio against the accent."""
    level = _luminance(color) + 0.05
    return "#000000" if level / 0.05 >= 1.05 / level else "#ffffff"


def _link_color(color: str) -> str:
    # Preserve the hue but keep links readable on both the card and grey footer.
    while (_luminance("#f4f4f5") + 0.05) / (_luminance(color) + 0.05) < 4.5:
        color = "#" + bytes(int(c * 0.9) for c in bytes.fromhex(color[1:])).hex()
    return color


@dataclass(frozen=True)
class BrandedEmail:
    html: str
    logo: bytes | None = None
    content_id: str | None = None


def apply_branding(
    body: str, brand: ClinicBranding | None, *, preview: bool = False
) -> BrandedEmail:
    """Style only the shared layout. Leave unconfigured and standalone HTML intact."""
    if (
        not brand
        or not (brand.logo_data or brand.accent_color)
        or 'class="email-header"' not in body
    ):
        return BrandedEmail(body)
    doc = html.document_fromstring(body)
    headers = doc.xpath(
        '/html/body/div[@class="email-container"]/div[@class="email-card"]/div[@class="email-header"]'
    )
    if not headers:
        return BrandedEmail(body)
    header = headers[0]
    logo = header.find('span[@class="logo"]')
    accent = brand.accent_color
    if not accent or not re.fullmatch(HEX_COLOR, accent):
        accent = "#2563eb"
    ink = foreground(accent)
    link = _link_color(accent)
    header.set("style", f"background:{accent};color:{ink};padding:24px 32px;text-align:center")
    cid = None
    if logo is not None:
        logo.set("style", f"color:{ink};font-size:28px;font-weight:700")
        if brand.logo_data:
            if preview:
                src = "data:image/png;base64," + base64.b64encode(brand.logo_data).decode("ascii")
            else:
                cid = make_msgid(domain="dentalpin.invalid")
                src = f"cid:{cid[1:-1]}"
            with Image.open(io.BytesIO(brand.logo_data)) as image:
                width = min(200, image.width, max(1, round(72 * image.width / image.height)))
            logo.tag = "img"
            logo.set("alt", logo.text or "DentalPin")
            logo.text = None
            logo.set("src", src)
            logo.set("width", str(width))
            logo.set(
                "style", f"max-width:100%;height:auto;vertical-align:middle;border:0;color:{ink}"
            )
    doc.body.set(
        "style",
        "margin:0;background-color:#f4f4f5;color:#18181b;font-family:Arial,sans-serif;line-height:1.5",
    )
    doc.find_class("email-container")[0].set("style", "max-width:600px;margin:0 auto;padding:16px")
    for section in doc.find_class("button-container"):
        section.set("style", "text-align:center;margin:24px 0")
    for section in doc.find_class("email-footer"):
        section.set(
            "style", "padding:20px;text-align:center;background-color:#ffffff;color:#52525b"
        )
    header.getparent().set(
        "style", "background-color:#ffffff;color:#18181b;border-radius:8px;overflow:hidden"
    )
    for section in doc.find_class("email-body"):
        section.set("style", "padding:24px;background-color:#ffffff;color:#18181b")
    # Override the blue callout border on both LTR and RTL layouts. Keep
    # warning, error and success colours independent of the clinic identity.
    for callout in doc.find_class("alert-info"):
        callout.set(
            "style",
            f"background:{accent};color:{ink};border:0;border-radius:6px;"
            "padding:16px 20px;margin:20px 0",
        )
        for paragraph in callout.iter("p"):
            paragraph.set("style", f"color:{ink}")
    for anchor in doc.iter("a"):
        if "button" in anchor.classes:
            style = (
                f"background:{accent};color:{ink} !important;display:inline-block;"
                "padding:12px 24px;border-radius:6px;font-weight:600;text-decoration:none"
            )
        else:
            in_callout = any("alert-info" in parent.classes for parent in anchor.iterancestors())
            style = f"color:{ink if in_callout else link} !important;text-decoration:underline"
        previous = anchor.get("style")
        anchor.set("style", f"{previous};{style}" if previous else style)
    return BrandedEmail(
        html.tostring(doc, encoding="unicode", doctype="<!DOCTYPE html>"),
        brand.logo_data if cid else None,
        cid,
    )
