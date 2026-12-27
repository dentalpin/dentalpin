"""RFC 5545 export of a single appointment (issue #129).

Hand-rolled on purpose: one ``VEVENT`` is ~25 lines of string building
and does not justify an ``icalendar`` dependency. The RFC details that
actually bite are handled here — CRLF line endings, 75-octet line
folding, escaping of ``, ; \\`` and newlines in text values, UTC
``...Z`` timestamps, and a stable ``UID``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, UUID, uuid5

if TYPE_CHECKING:
    from app.core.auth.models import Clinic

    from .models import Appointment

PRODID = "-//DentalPin//Agenda//EN"
UID_DOMAIN = "dentalpin.com"

# Appointment statuses that map to a cancelled VEVENT; everything else
# ships as CONFIRMED (calendar clients have no richer vocabulary).
_CANCELLED_STATUSES = {"cancelled", "no_show"}


def _escape(value: str) -> str:
    """Escape a TEXT value per RFC 5545 §3.3.11."""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def _param(value: str) -> str:
    """Quote a parameter value per RFC 5545 §3.2 (DQUOTE and controls are not allowed)."""
    cleaned = "".join(" " if ord(ch) < 32 or ch == "\x7f" else ch for ch in value)
    return '"' + " ".join(cleaned.replace('"', "'").split()) + '"'


def _fold(line: str) -> list[str]:
    """Fold a content line at 75 octets (continuation lines start with a space)."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return [line]
    out: list[str] = []
    rest = encoded
    first = True
    while rest:
        limit = 75 if first else 74  # continuation lines lose one octet to the space
        # If the first excluded byte is a continuation, back up to its lead byte.
        while limit < len(rest) and (rest[limit] & 0xC0) == 0x80:
            limit -= 1
        chunk = rest[:limit]
        out.append(("" if first else " ") + chunk.decode("utf-8"))
        rest = rest[len(chunk) :]
        first = False
    return out


def _utc(dt: datetime) -> str:
    """Render an aware datetime as an RFC 5545 UTC timestamp (``...Z``)."""
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def appointment_uid(appointment_id: UUID) -> str:
    """Stable RFC 5545 UID for an appointment, shared across calendar exports."""
    return f"{appointment_id}@{UID_DOMAIN}"


def clinic_location(clinic: Clinic) -> str:
    address = clinic.address or {}
    parts = [clinic.name]
    for key in ("street", "city", "postal_code"):
        value = address.get(key)
        if value:
            parts.append(str(value))
    return ", ".join(parts)


_location = clinic_location


def build_appointment_ics(
    appointment: Appointment,
    clinic: Clinic,
    *,
    now: datetime | None = None,
) -> str:
    """A complete single-``VEVENT`` iCalendar document, CRLF-terminated.

    ``SUMMARY``/``DESCRIPTION`` carry no clinical detail beyond what the
    appointment already shows: treatment type and the people involved.
    ``now`` is injectable for deterministic tests.
    """
    summary = appointment.treatment_type or "Dental appointment"

    description_parts: list[str] = []
    if appointment.patient is not None:
        description_parts.append(
            f"Patient: {appointment.patient.first_name} {appointment.patient.last_name}"
        )
    if appointment.professional is not None:
        description_parts.append(
            f"Professional: {appointment.professional.first_name} "
            f"{appointment.professional.last_name}"
        )

    status = "CANCELLED" if appointment.status in _CANCELLED_STATUSES else "CONFIRMED"

    return _serialize(appointment, clinic, summary, status, description_parts, now=now)


@dataclass(frozen=True)
class PatientCalendar:
    filename: str
    method: str
    content: str
    google_url: str | None


_LABELS = {
    "es": "Cita",
    "en": "Appointment",
    "ar": "موعد",
    "de": "Termin",
    "fr": "Rendez-vous",
    "hi": "अपॉइंटमेंट",
    "hu": "Időpont",
    "it": "Appuntamento",
    "pl": "Wizyta",
    "pt": "Consulta",
    "ta": "சந்திப்பு",
    "te": "అపాయింట్‌మెంట్",
}


def _sequence(appointment: Appointment) -> int:
    """Version from the stored revision, never the send time.

    Use milliseconds for rapid edits around booking, then seconds so the
    signed 32-bit iCalendar integer covers appointments decades ahead.
    """
    age = max(appointment.updated_at - appointment.created_at, timedelta(0))
    day = timedelta(days=1)
    return min(age, day) // timedelta(milliseconds=1) + max(age - day, timedelta(0)) // timedelta(
        seconds=1
    )


def _clinic_details(clinic: Clinic) -> list[str]:
    """Clinic contact block for the patient's event: name, address and phone only."""
    address = clinic.address or {}
    town = " ".join(str(address[k]) for k in ("postal_code", "city") if address.get(k))
    lines = [clinic.name, str(address.get("street") or ""), town, getattr(clinic, "phone", None)]
    return [line for line in lines if line]


def build_patient_calendar(
    appointment: Appointment, clinic: Clinic, locale: str, *, now: datetime | None = None
) -> PatientCalendar:
    """Build both patient artifacts from the same allowlist, without reading relationships."""
    label = _LABELS.get(locale.split("-")[0], _LABELS["en"])
    summary = f"{label} · {clinic.name}"
    cancelled = appointment.status in _CANCELLED_STATUSES
    method = "CANCEL" if cancelled else "PUBLISH"
    status = "CANCELLED" if cancelled else "CONFIRMED"
    details = _clinic_details(clinic)
    content = _serialize(
        appointment,
        clinic,
        summary,
        status,
        details,
        now=now,
        method=method,
        sequence=_sequence(appointment) + int(cancelled),
    )
    url = None
    if not cancelled:
        params = urlencode(
            {
                "action": "TEMPLATE",
                "text": summary,
                "dates": f"{_utc(appointment.start_time)}/{_utc(appointment.end_time)}",
                "location": clinic_location(clinic),
                "details": "\n".join(details),
            },
            safe="/",
        )
        url = f"https://calendar.google.com/calendar/render?{params}"
    return PatientCalendar("appointment.ics", method, content, url)


def _serialize(
    appointment: Appointment,
    clinic: Clinic,
    summary: str,
    status: str,
    description_parts: list[str],
    *,
    now: datetime | None,
    method: str = "PUBLISH",
    sequence: int | None = None,
) -> str:
    stamp = _utc(now if now is not None else datetime.now(UTC))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        f"METHOD:{method}",
        "BEGIN:VEVENT",
        f"UID:{appointment_uid(appointment.id)}",
        f"DTSTAMP:{stamp}",
        f"DTSTART:{_utc(appointment.start_time)}",
        f"DTEND:{_utc(appointment.end_time)}",
        f"SUMMARY:{_escape(summary)}",
    ]
    if sequence is not None:
        # iTIP requires the same organizer on PUBLISH and CANCEL. Use an
        # opaque URI, with no mailbox, staff identity or invitation to reply.
        # CN gives calendar apps the clinic name to show instead of the URI;
        # matching a later CANCEL still relies on the URI alone.
        organizer = uuid5(NAMESPACE_URL, f"urn:dentalpin:clinic:{clinic.id}")
        lines.extend(
            [
                f"ORGANIZER;CN={_param(clinic.name)}:{organizer.urn}",
                f"SEQUENCE:{sequence}",
            ]
        )
    if description_parts:
        lines.append(f"DESCRIPTION:{_escape(chr(10).join(description_parts))}")
    lines.append(f"LOCATION:{_escape(clinic_location(clinic))}")
    lines.append(f"STATUS:{status}")
    lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")

    folded: list[str] = []
    for line in lines:
        folded.extend(_fold(line))
    return "\r\n".join(folded) + "\r\n"
