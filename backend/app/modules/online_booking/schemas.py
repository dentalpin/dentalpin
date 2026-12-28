"""Validated input for the online booking API."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from .logo import MAX_LOGO_BASE64
from .models import default_reasons


def https_origin(value: str, *, allow_local: bool = False) -> str | None:
    """Return the normalised ``https://host[:port]`` origin, or ``None`` if ``value`` is not one."""
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
        hostname = parsed.hostname
    except ValueError:
        return None
    if (
        (
            parsed.scheme != "https"
            and not (
                allow_local and parsed.scheme == "http" and hostname in {"localhost", "127.0.0.1"}
            )
        )
        or not hostname
        or not all(c.isascii() and (c.isalnum() or c in ".-") for c in hostname)
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or "@" in parsed.netloc
    ):
        return None
    return f"{parsed.scheme}://{hostname.lower()}" + (f":{port}" if port else "")


def e164_phone(value: str) -> str:
    """Validate a phone number (Spanish when no country code) and return it as E.164."""
    import phonenumbers

    try:
        number = phonenumbers.parse(value, "ES")
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Invalid phone number") from exc
    if not phonenumbers.is_valid_number(number) or number.extension:
        raise ValueError("Invalid phone number")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


class ReasonInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=30, pattern=r"^[a-z0-9_]+$")
    name_es: str = Field(min_length=1, max_length=80)
    name_en: str = Field(min_length=1, max_length=80)
    duration_minutes: int = Field(ge=5, le=480)
    active: bool = True
    buffer_before: int = Field(default=0, ge=0, le=480)
    buffer_after: int = Field(default=0, ge=0, le=480)
    daily_limit: int | None = Field(default=None, ge=1, le=10000)
    weekly_limit: int | None = Field(default=None, ge=1, le=10000)


class _SettingsFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reasons: list[ReasonInput] = Field(
        default_factory=default_reasons, min_length=1, max_length=30, validate_default=True
    )
    enabled: bool = False
    require_email_confirmation: bool = True
    confirmation_minutes: int = Field(default=10, ge=10, le=1440)
    professional_id: UUID | None = None
    public_url: str | None = Field(default=None, max_length=500)
    accent_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    title_es: str | None = Field(default=None, max_length=120)
    intro_es: str | None = Field(default=None, max_length=300)
    title_en: str | None = Field(default=None, max_length=120)
    intro_en: str | None = Field(default=None, max_length=300)
    slot_minutes: int = Field(default=30, ge=5, le=480)
    first_visit_minutes: int | None = Field(default=None, ge=5, le=480)
    checkup_minutes: int | None = Field(default=None, ge=5, le=480)
    window_days: int = Field(default=30, ge=1, le=365)
    min_notice_minutes: int = Field(default=60, ge=0, le=525600)
    daily_limit: int | None = Field(default=None, ge=1, le=10000)
    weekly_limit: int | None = Field(default=None, ge=1, le=10000)
    active_patient_limit: int | None = Field(default=None, ge=1, le=100)
    redirect_url: str | None = Field(default=None, max_length=500)
    privacy_url: str | None = Field(default=None, max_length=500)
    embed_origins: list[str] = Field(default_factory=list, max_length=10)
    ask_existing_patient: bool = False
    allow_comment: bool = False
    manage_links_enabled: bool = False
    manage_min_notice_hours: int = Field(default=24, ge=0, le=720)

    staff_emails: list[EmailStr] = Field(default_factory=list, max_length=10)

    @field_validator("staff_emails")
    @classmethod
    def unique_staff_emails(cls, value: list[EmailStr]) -> list[str]:
        return list(dict.fromkeys(address.lower() for address in value))

    @field_validator("embed_origins")
    @classmethod
    def valid_origins(cls, value: list[str]) -> list[str]:
        """HTTPS origins only (no path, query, fragment or credentials), deduplicated."""
        from app.config import settings

        origins: list[str] = []
        for item in value:
            origin = https_origin(item, allow_local=settings.ENVIRONMENT == "development")
            if origin is None:
                raise ValueError("Expected an HTTPS origin such as https://www.example.com")
            if origin not in origins:
                origins.append(origin)
        return origins

    @field_validator("reasons")
    @classmethod
    def unique_reasons(cls, value: list[ReasonInput]) -> list[ReasonInput]:
        if len({reason.id for reason in value}) != len(value):
            raise ValueError("Reason IDs must be unique")
        if not any(reason.active for reason in value):
            raise ValueError("At least one reason must be active")
        return value

    @field_validator("public_url", "redirect_url", "privacy_url")
    @classmethod
    def valid_url(cls, value: str | None, info) -> str | None:
        from urllib.parse import urlsplit

        from app.config import settings

        if value is not None:
            parsed = urlsplit(value)
            if (
                (
                    parsed.scheme != "https"
                    and not (
                        settings.ENVIRONMENT == "development"
                        and info.field_name in {"public_url", "privacy_url"}
                        and parsed.scheme == "http"
                        and parsed.hostname in {"localhost", "127.0.0.1"}
                    )
                )
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Expected HTTPS URL without credentials, query or fragment")
        return value


class SettingsInput(_SettingsFields):
    # Read-only server status echoed by GET /settings; tolerated on PUT so
    # GET -> PUT roundtrips stay valid, and excluded from model_dump().
    manage_links_signing_configured: bool | None = Field(default=None, exclude=True)


class SettingsOut(_SettingsFields):
    """Settings returned to staff, plus server-only readiness booleans."""

    manage_links_signing_configured: bool = False


class LogoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    data: str = Field(min_length=1, max_length=MAX_LOGO_BASE64)


class LogoState(BaseModel):
    uploaded: bool


class RequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    start_time: datetime
    contact_name: str = Field(min_length=1, max_length=120)
    contact_first_name: str | None = Field(default=None, min_length=1, max_length=60)
    contact_last_name: str | None = Field(default=None, min_length=1, max_length=59)
    existing_patient: bool | None = None
    comment: str | None = Field(default=None, max_length=500)
    contact_email: EmailStr
    contact_phone: str = Field(min_length=1, max_length=30, pattern=r"^\+?[0-9 ()-]+$")
    language: Literal["es", "en"] = "es"
    reason: str = Field(min_length=1, max_length=30, pattern=r"^[a-z0-9_]+$")
    website: str = Field(default="", max_length=200)
    altcha: str = Field(min_length=1, max_length=4096)

    @model_validator(mode="after")
    def consistent_name(self):
        if bool(self.contact_first_name) != bool(self.contact_last_name):
            raise ValueError("First and last name must be supplied together")
        if self.contact_first_name and self.contact_last_name:
            self.contact_name = f"{self.contact_first_name} {self.contact_last_name}"
        return self

    @field_validator("contact_phone")
    @classmethod
    def valid_phone(cls, value: str) -> str:
        return e164_phone(value)

    @field_validator("start_time")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("Timezone required")
        return value


class IntegrationRequestInput(BaseModel):
    """A request sent by a trusted integration (phone assistant, chat, call centre).

    Contact and scheduling data only: unknown fields are rejected, and there is
    no comment or other free text. The email is optional because it is rarely
    collected on the phone.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    start_time: AwareDatetime
    reason: str = Field(min_length=1, max_length=30, pattern=r"^[a-z0-9_]+$")
    contact_name: str = Field(min_length=1, max_length=120)
    contact_phone: str = Field(min_length=1, max_length=30, pattern=r"^\+?[0-9 ()-]+$")
    contact_email: EmailStr | None = None
    language: Literal["es", "en"] | None = None
    # ``web`` is reserved for the public form.
    source: Literal["phone", "chat", "other"]
    external_ref: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")

    @field_validator("contact_phone")
    @classmethod
    def valid_phone(cls, value: str) -> str:
        return e164_phone(value)


class IntegrationRequestOut(BaseModel):
    id: UUID
    status: str


class IntegrationState(BaseModel):
    """Integration entry of the clinic. ``secret`` is present only in the
    response to the call that generated it."""

    has_secret: bool
    endpoint_path: str
    secret: str | None = None


class ConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=30, max_length=200)


class ManageTokenInput(BaseModel):
    """Signed per-appointment link token (#1727); sent in the body, never in the URL."""

    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=30, max_length=1000)


class ManageMetaInput(ManageTokenInput):
    language: str | None = Field(
        default=None, max_length=10, pattern=r"^[a-zA-Z]{2,3}(-[a-zA-Z]{2})?$"
    )


class ManageChangeInput(ManageTokenInput):
    start_time: datetime
    language: str | None = Field(default=None, max_length=10)


class ManageCalendar(BaseModel):
    content: str
    google_url: str | None


class ManageMeta(BaseModel):
    """Only what the patient already knows: when, and which clinic. Nothing clinical."""

    clinic_name: str
    clinic_phone: str | None
    start_time: datetime
    end_time: datetime
    timezone: str
    status: str  # "open" | "late"
    can_cancel: bool
    can_change: bool
    reason: str | None = None
    slot_minutes: int | None = None
    calendar: ManageCalendar | None = None


class AcceptInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    patient_id: UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20, pattern=r"^[+0-9 ()-]*$")
    professional_id: UUID
    cabinet_id: UUID | None = None
    duration_minutes: int = Field(ge=5, le=480)
    # Another time agreed with the patient (#1614). Omitted: the requested slot.
    start_time: AwareDatetime | None = None


class RejectInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=500)


class PublicBranding(BaseModel):
    logo_url: str | None = None
    logo_includes_name: bool = False
    accent_color: str | None = None
    title_es: str | None = None
    intro_es: str | None = None
    title_en: str | None = None
    intro_en: str | None = None


class PublicConfig(BaseModel):
    clinic_name: str
    slot_minutes: int
    window_days: int
    ask_existing_patient: bool
    allow_comment: bool
    redirect_url: str | None
    privacy_url: str | None
    embed_origins: list[str]
    branding: PublicBranding
    timezone: str
    reasons: list[ReasonInput]


class DayAvailability(BaseModel):
    date: str
    starts: list[str]


class Availability(BaseModel):
    """One day (``starts``) or a range (``days``); the unused one is omitted."""

    starts: list[str] | None = None
    days: list[DayAvailability] | None = None
    slot_minutes: int


class ConfirmOut(BaseModel):
    status: str
    start_time: str
    timezone: str


class RequestCreated(BaseModel):
    message: str
    status: Literal["pending_confirmation", "confirmed"]
    clinic_phone: str | None = None
    confirmation_minutes: int | None = None
    confirmation_hours: int | None = None


class StatusOut(BaseModel):
    status: str


class AcceptOut(BaseModel):
    status: str
    appointment_id: UUID


class StaffSlots(BaseModel):
    """Free start times for the accept calendar (UTC instants, clinic-day grouping in the UI)."""

    slots: list[datetime]


class BookingRequestOut(BaseModel):
    id: UUID
    status: str
    start_time: datetime
    end_time: datetime
    contact_name: str | None
    contact_first_name: str | None
    contact_last_name: str | None
    professional_id: UUID
    existing_patient: bool | None
    comment: str | None
    contact_email: str | None
    contact_phone: str | None
    reason: str
    reason_name_es: str
    reason_name_en: str
    default_duration_minutes: int
    source: Literal["web", "phone", "chat", "other"] = "web"
    # Decision data, filled only by the handled-history filters (#1615).
    decided_at: datetime | None = None
    decided_by_name: str | None = None
    rejection_message: str | None = None
    appointment_id: UUID | None = None
    appointment_start_time: datetime | None = None
    # Change-of-appointment request (#1727): the visit it will replace.
    replaces_appointment_id: UUID | None = None
    replaces_start_time: datetime | None = None
    patient_id: UUID | None = None


class PatientSuggestion(BaseModel):
    match_reason: Literal["email", "phone", "name"] | None = None
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    first_name: str
    last_name: str
    phone: str | None
    email: str | None
    date_of_birth: date | None
