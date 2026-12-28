"""Notifications module Pydantic schemas."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import NotificationType, default_type_preferences
from .open_days import CalendarStatus

# ============================================================================
# Email Template Schemas
# ============================================================================


class EmailTemplateBase(BaseModel):
    """Base schema for email templates."""

    template_key: str = Field(..., max_length=100)
    channel: str = Field(default="email", max_length=20)
    locale: str = Field(default="es", max_length=5)
    subject: str | None = Field(default=None, max_length=255)
    body_html: str | None = None
    body_text: str | None = None
    provider_template_name: str | None = Field(default=None, max_length=200)
    variables: dict | None = None
    description: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class EmailTemplateCreate(EmailTemplateBase):
    """Schema for creating an email template."""

    pass


class EmailTemplateUpdate(BaseModel):
    """Schema for updating an email template."""

    subject: str | None = Field(default=None, max_length=255)
    body_html: str | None = None
    body_text: str | None = None
    variables: dict | None = None
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class EmailTemplateResponse(EmailTemplateBase):
    """Schema for email template response."""

    id: UUID
    clinic_id: UUID | None
    is_system: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ============================================================================
# Notification Preference Schemas
# ============================================================================


class NotificationPreferenceBase(BaseModel):
    """Base schema for notification preferences."""

    email_enabled: bool = True
    whatsapp_enabled: bool = True
    sms_enabled: bool = True
    push_enabled: bool = True
    preferences: dict = Field(default_factory=default_type_preferences)
    preferred_locale: str = Field(default="es", max_length=5)


class NotificationPreferenceCreate(NotificationPreferenceBase):
    """Schema for creating notification preferences."""

    patient_id: UUID | None = None
    user_id: UUID | None = None


class NotificationPreferenceUpdate(BaseModel):
    """Schema for updating notification preferences."""

    email_enabled: bool | None = None
    whatsapp_enabled: bool | None = None
    whatsapp_consent: bool | None = None
    sms_enabled: bool | None = None
    push_enabled: bool | None = None
    # Keyed by the closed vocabulary, so a misspelt type is a 422 rather
    # than a stored opt-out nothing ever reads (#683). Merged into the
    # stored dict: sending one type leaves the others as recorded.
    preferences: dict[NotificationType, bool] | None = None
    preferred_locale: str | None = Field(default=None, max_length=5)


class NotificationPreferenceResponse(NotificationPreferenceBase):
    """Schema for notification preference response."""

    id: UUID
    clinic_id: UUID
    patient_id: UUID | None
    user_id: UUID | None
    whatsapp_opt_in_at: datetime | None = None
    whatsapp_consent_required: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ============================================================================
# Clinic Notification Settings Schemas
# ============================================================================


class NotificationTypeSettings(BaseModel):
    """Settings for a specific notification type.

    Answers *which events fire*; the channel they use is the clinic-wide
    ``preferred_channel`` / ``manual_channels`` configuration.
    """

    auto_send: bool = True
    enabled: bool = True
    hours_before: int | None = None  # For reminders


# Bounds of the appointment reminder lead time, in hours (one week max).
REMINDER_HOURS_MIN = 1
REMINDER_HOURS_MAX = 168


class NotificationTypeSettingsUpdate(BaseModel):
    """One notification type's entry in a settings PUT (#1243).

    Partial: a key left out keeps its stored value (the service merges).
    A key that is sent must be valid, so the reminder job never reads a
    lead time it can't use. Keys this schema doesn't know pass through
    unchanged, so a client that sends back the whole stored dict still saves.
    """

    model_config = ConfigDict(extra="allow")

    enabled: bool = Field(default=True, strict=True)
    auto_send: bool = Field(default=True, strict=True)
    recall_mode: Literal["created", "before_due"] = "created"
    days_before: int = Field(default=14, strict=True, ge=1, le=60)
    reminder_mode: Literal["hours", "open_days"] = "hours"
    open_days_before: int = Field(default=1, strict=True, ge=1, le=30)
    send_at: str = Field(default="10:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    # Not ``Optional``: an explicit ``null`` is rejected, like a string or 0.
    hours_before: int = Field(default=24, strict=True, ge=REMINDER_HOURS_MIN, le=REMINDER_HOURS_MAX)


class OpenDaysReminderConfig(BaseModel):
    """The three calendar keys the reminder sweep reads, and nothing else.

    The sweep must not validate the whole stored reminder dict: rows saved
    before #1243 can hold a legacy ``hours_before`` (``12.5``, ``"24"``,
    ``200``) that ``_reminder_hours_before`` deliberately keeps working.
    """

    model_config = ConfigDict(extra="ignore")

    open_days_before: int = Field(default=1, strict=True, ge=1, le=30)
    send_at: str = Field(default="10:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def _validate_manual_channels(value: list[str] | None) -> list[str] | None:
    if value is None:
        return value
    if not value:
        raise ValueError("channel list must not be empty")
    if len(set(value)) != len(value):
        raise ValueError("channel list must not contain duplicates")
    return value


class ClinicNotificationSettingsBase(BaseModel):
    """Base schema for clinic notification settings."""

    preferred_channel: str = "email"
    fallback_enabled: bool = True
    sms_daily_limit: int = 100
    manual_channels: list[str] = Field(default_factory=lambda: ["email"])
    care_without_consent: bool = False
    settings: dict = Field(
        default_factory=lambda: {
            "appointment_confirmation": {"auto_send": True, "enabled": True},
            "appointment_cancelled": {"auto_send": True, "enabled": True},
            "appointment_reminder": {"auto_send": True, "enabled": True, "hours_before": 24},
            "budget_sent": {"auto_send": False, "enabled": True},
            "budget_accepted": {"auto_send": True, "enabled": True},
            "welcome": {"auto_send": False, "enabled": True},
            "invoice_sent": {"auto_send": False, "enabled": True},
            "budget_reminder": {"auto_send": True, "enabled": True},
            "recall_reminder": {"auto_send": True, "enabled": True},
        }
    )


class ClinicNotificationSettingsUpdate(BaseModel):
    """Schema for updating clinic notification settings."""

    settings: dict[str, NotificationTypeSettingsUpdate] | None = None
    preferred_channel: str | None = Field(default=None, pattern="^(email|whatsapp|sms)$")
    fallback_enabled: bool | None = None
    sms_daily_limit: int | None = Field(default=None, ge=0)
    manual_channels: list[str] | None = None
    care_without_consent: bool | None = None

    _check_manual_channels = field_validator("manual_channels")(_validate_manual_channels)


class ClinicNotificationSettingsResponse(ClinicNotificationSettingsBase):
    """Schema for clinic notification settings response.

    ``available_channels`` is computed per request from the channel registry
    (each adapter's ``supports``), never stored.
    """

    id: UUID
    clinic_id: UUID
    available_channels: list[str] = Field(default_factory=list)
    open_days_status: CalendarStatus
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ============================================================================
# Email Log Schemas
# ============================================================================


class EmailLogResponse(BaseModel):
    """Schema for a communication-message (outbox + audit) response."""

    id: UUID
    clinic_id: UUID
    channel: str
    direction: str = "outbound"
    to_address: str
    patient_id: UUID | None
    patient_name: str | None = None
    template_key: str
    subject: str | None
    status: str
    status_reason: str | None = None
    skip_category: str | None = None
    attempts: int
    max_attempts: int = 5
    next_attempt_at: datetime | None = None
    provider: str | None
    provider_message_id: str | None
    error_message: str | None
    sent_manually: bool = False
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None = None
    triggered_by_event: str | None
    triggered_by_user_id: UUID | None = None

    model_config = {"from_attributes": True}


class MessageLogsSummaryResponse(BaseModel):
    """Summary counters for outbound/inbound communication messages."""

    days: int
    # Clinic-local first day of the ``days`` window; the list's ``date_from``.
    since: date
    failed: int
    failed_last_7_days: int
    pending: int
    skipped_consent: int
    total: int
    by_status: dict[str, int] = Field(default_factory=dict)


class ChannelConsentStatus(BaseModel):
    """Effective communication permission state for a single patient channel."""

    channel: Literal["email", "whatsapp", "sms"]
    status: Literal["allowed", "blocked_by_patient", "unverified_consent", "missing_contact"]
    enabled: bool
    has_contact: bool
    opt_in_at: datetime | None = None
    verified: bool | None = None
    channel_configured: bool = False


class PatientConsentStatusResponse(BaseModel):
    """Read-only per-channel communication consent summary for a patient."""

    patient_id: UUID
    do_not_contact: bool
    has_verified_consents: bool
    channels: list[ChannelConsentStatus] = Field(default_factory=list)
    blocked_types: list[str] = Field(default_factory=list)
    preferences: dict[str, bool] = Field(default_factory=dict)
    preferred_locale: str | None = None


class MessageContent(BaseModel):
    """What a message said. ``rerendered`` marks content rebuilt from the template."""

    kind: Literal["email", "text"]
    html: str | None = None
    text: str | None = None
    rerendered: bool


class MessageDetailResponse(BaseModel):
    """One communication message with its delivery state and content (#1611)."""

    id: UUID
    channel: str
    direction: str
    message_kind: str
    recipient: str
    patient_id: UUID | None
    template_key: str
    subject: str | None
    status: str
    # A skip's machine code (e.g. ``appointment_inactive``); failures use ``error_message``.
    status_reason: str | None
    error_message: str | None
    attempts: int
    max_attempts: int
    next_attempt_at: datetime | None
    provider: str | None
    provider_message_id: str | None = None
    sent_manually: bool
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None
    triggered_by_event: str | None
    triggered_by_user_name: str | None
    content: MessageContent | None
    # Set when ``content`` is null: context_unavailable | template_not_found | render_failed.
    content_unavailable_reason: str | None


# ============================================================================
# Conversation Schemas
# ============================================================================


class ChannelAvailabilityResponse(BaseModel):
    """Channels a clinic can actually converse on right now.

    ``available`` = the adapter is registered AND configured/active for
    this clinic (``ChannelAdapter.supports``). The patient-summary
    conversation card gates on this instead of rendering a reply box
    that can only ever 409.
    """

    available: list[str]
    whatsapp_session_available: bool = False


class ConversationMessageResponse(BaseModel):
    """One message in a patient conversation thread (inbound or outbound)."""

    id: UUID
    channel: str
    direction: str  # outbound | inbound
    message_kind: str  # template | session
    status: str
    sent_manually: bool = False
    subject: str | None
    body_text: str | None
    template_key: str
    error_message: str | None
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None

    model_config = {"from_attributes": True}


class ConversationReplyRequest(BaseModel):
    """Free-form reply to a patient within the channel's session window."""

    channel: str = Field(default="whatsapp", max_length=20)
    body: str = Field(..., min_length=1, max_length=4096)


# ============================================================================
# Manual Send Schemas
# ============================================================================


class ManualSendRequest(BaseModel):
    """Schema for a manual notification send request."""

    notification_type: NotificationType = Field(..., description="Type of notification to send")
    patient_id: UUID | None = Field(
        default=None, description="Patient to send to (required for most types)"
    )
    appointment_id: UUID | None = Field(
        default=None, description="Appointment ID (for appointment notifications)"
    )
    budget_id: UUID | None = Field(default=None, description="Budget ID (for budget notifications)")
    custom_context: dict | None = Field(default=None, description="Additional context variables")
    channels: list[str] | None = Field(
        default=None,
        description=(
            "Ordered channels to try, e.g. ['whatsapp']. Omitted = legacy "
            "email behaviour (clinic channel order, email recipient required)."
        ),
    )

    _check_channels = field_validator("channels")(_validate_manual_channels)


class ManualSendResponse(BaseModel):
    """Schema for manual send response."""

    success: bool
    message: str
    log_id: UUID | None = None


# ============================================================================
# Test Email Schema
# ============================================================================


class TestEmailRequest(BaseModel):
    """Schema for testing email configuration."""

    to_email: str = Field(..., description="Email address to send test to")


class TestEmailResponse(BaseModel):
    """Schema for test email response."""

    success: bool
    message: str
    provider: str


# ============================================================================
# SMTP Settings Schemas
# ============================================================================


class SmtpSettingsResponse(BaseModel):
    """Schema for SMTP settings response.

    Note: Never includes the actual password, only has_password boolean.
    """

    provider: str
    host: str | None
    port: int | None
    username: str | None
    has_password: bool
    use_tls: bool
    use_ssl: bool
    from_email: str | None
    from_name: str | None
    is_active: bool
    is_verified: bool
    last_verified_at: datetime | None

    model_config = {"from_attributes": True}


class SmtpSettingsUpdate(BaseModel):
    """Schema for updating SMTP settings."""

    provider: str = Field(default="smtp", pattern="^(smtp|console|disabled)$")
    host: str | None = Field(default=None, max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None)  # Only for updates, never returned
    use_tls: bool = True
    use_ssl: bool = False
    from_email: str | None = Field(default=None, max_length=255)
    from_name: str | None = Field(default=None, max_length=255)


class SmtpTestRequest(BaseModel):
    """Schema for testing SMTP connection with specific settings."""

    host: str = Field(..., max_length=255)
    port: int = Field(default=587, ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None)
    use_tls: bool = True
    use_ssl: bool = False
    from_email: str = Field(..., max_length=255)
    to_email: str = Field(..., max_length=255)


class PushSubscriptionKeys(BaseModel):
    """Browser-generated WebPush keys (p256dh + auth)."""

    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


def _https_endpoint(value: str) -> str:
    # The worker POSTs wherever it is pointed — refuse non-HTTPS so a
    # staff typo (or worse) cannot turn the dispatcher into an
    # intranet HTTP client. Mirrors the service-layer check.
    if not value.startswith("https://"):
        raise ValueError("subscription endpoint must be an https:// URL")
    return value


class PushSubscriptionCreate(BaseModel):
    """Register (or refresh) a patient's browser subscription."""

    patient_id: UUID
    endpoint: str = Field(max_length=500)

    @field_validator("endpoint")
    @classmethod
    def _endpoint_https(cls, value: str) -> str:
        return _https_endpoint(value)

    keys: PushSubscriptionKeys
    user_agent: str | None = Field(default=None, max_length=500)


class PushSubscriptionResponse(BaseModel):
    """A registered subscription (keys never leave the server)."""

    id: UUID
    clinic_id: UUID
    patient_id: UUID
    endpoint: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PushSubscribeTokenCreate(BaseModel):
    """Staff mints a single-use subscribe token for a patient."""

    patient_id: UUID


class PushSubscribeTokenResponse(BaseModel):
    """The token (shown once) — the patient redeems it with a browser."""

    token: UUID
    patient_id: UUID
    expires_at: datetime

    model_config = {"from_attributes": True}


class PushSubscribeTokenValidate(BaseModel):
    """Token validity + consent-screen data (public, no auth)."""

    valid: bool
    clinic_name: str
    expires_at: datetime
    public_key: str


class PushPatientRedeem(BaseModel):
    """Browser redeems a path token with its subscription (no auth)."""

    endpoint: str = Field(max_length=500)

    @field_validator("endpoint")
    @classmethod
    def _endpoint_https(cls, value: str) -> str:
        return _https_endpoint(value)

    keys: PushSubscriptionKeys
    user_agent: str | None = Field(default=None, max_length=500)


class PushSubscribed(BaseModel):
    """Minimal redeem receipt — no ids leak to the token holder."""

    subscribed: bool = True
