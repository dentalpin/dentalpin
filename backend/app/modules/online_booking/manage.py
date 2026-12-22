"""Signed links that let a patient cancel or change one appointment (#1727).

The token is stateless: HS256 over the clinic, the appointment, a *version*
derived from the appointment's start time and an expiry equal to the start of
the visit. The minimum-notice rule is checked on every use against the clinic's
*current* setting. Moving the appointment changes the version, and confirming it
keeps the link valid while ``MANAGEABLE`` rejects cancelled, no-show and
completed visits. It travels in the URL fragment, never in the path or the query
string, and is only ever posted in a request body.
"""

import hashlib
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit
from uuid import UUID

from jose import JWTError, jwt

from app.config import settings

AUDIENCE = "appointment-manage"
ALGORITHM = "HS256"
NOTE_PATIENT_CANCEL = "patient_link"
NOTE_REPLACED = "online_booking_replaced"

MANAGEABLE = ("scheduled", "confirmed")


class ManageLinkError(Exception):
    """Token missing, malformed, expired, tampered with or stale."""


def _secret() -> str | None:
    key = (settings.APPOINTMENT_LINK_SECRET_KEY or "").strip()
    if key:
        return key
    if settings.ENVIRONMENT == "production":
        return None
    # Outside production, reuse SECRET_KEY; the session decoder rejects the manage-link aud.
    return settings.SECRET_KEY or None


def can_sign() -> bool:
    """Whether this server currently has a signing key for manage links."""
    return _secret() is not None


def appointment_version(start_time: datetime) -> str:
    raw = start_time.astimezone(UTC).isoformat()
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def mint(
    clinic_id: UUID,
    appointment_id: UUID,
    start_time: datetime,
) -> str | None:
    """Return a token, or None when it cannot be signed or is already expired."""
    key = _secret()
    expires = start_time.astimezone(UTC)
    if key is None or expires <= datetime.now(UTC):
        return None
    claims = {
        "aud": AUDIENCE,
        "c": str(clinic_id),
        "a": str(appointment_id),
        "v": appointment_version(start_time),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(claims, key, algorithm=ALGORITHM)


def verify(token: str, clinic_id: UUID) -> tuple[UUID, str]:
    """Return ``(appointment_id, version)`` or raise :class:`ManageLinkError`."""
    key = _secret()
    if key is None:
        raise ManageLinkError("Link signing is not configured")
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            options={"require_aud": True},
        )
        if UUID(claims["c"]) != clinic_id:
            raise ManageLinkError("Wrong clinic")
        return UUID(claims["a"]), str(claims["v"])
    except (JWTError, KeyError, ValueError) as exc:
        raise ManageLinkError("Invalid link") from exc


def build_url(public_url: str, clinic_id: UUID, token: str, intent: str) -> str:
    """Manage page on the origin of the public booking page; token in the fragment."""
    parts = urlsplit(public_url)
    return (
        f"{parts.scheme}://{parts.netloc}/p/booking/manage/{clinic_id}"
        f"#t={quote(token, safe='')}&i={intent}"
    )
