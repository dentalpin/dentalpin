"""Template fields drawn from the standard notification producers."""

from datetime import datetime
from typing import Literal

from app.core.utils.dates import clinic_zone

from .channels import Channel
from .models import NotificationType
from .service import appointment_when_context
from .template_rendering import with_address_line

# Online-booking templates are editable here but are not patient notification
# types: they answer the requester's own action (or alert staff), so they never
# become patient preferences, auto-send switches or manual sends.
BookingRequestKey = Literal["booking_received", "booking_confirmation", "booking_rejection"]
TemplateKey = NotificationType | Literal["booking_staff_alert"] | BookingRequestKey

# Email only: the requester is not a patient and has no WhatsApp opt-in.
EMAIL_ONLY_KEYS = {
    "booking_staff_alert",
    "booking_received",
    "booking_confirmation",
    "booking_rejection",
}

_BOOKING_REQUEST = (
    "appointment_date",
    "appointment_time",
    "clinic_phone",
    "clinic_address",
)
_BOOKING_REQUEST_FIELDS = {
    "booking_received": _BOOKING_REQUEST,
    "booking_confirmation": (*_BOOKING_REQUEST, "confirm_url", "expires_minutes", "expires_hours"),
    "booking_rejection": (*_BOOKING_REQUEST, "rejection_message"),
}

_APPOINTMENT = (
    "appointment_date",
    "appointment_time",
    "professional_name",
    "cabinet_name",
    "treatment_type",
    "notes",
)
_CONTACT = ("clinic_phone", "clinic_address")
# Signed patient links, built at delivery by the online_booking module (#1727).
_MANAGE = ("appointment_cancel_url", "appointment_change_url")

# These are send-time keys, independent of the legacy template row's variables
# metadata and of the internal fields used to identify or revalidate an event.
_EVENT_FIELDS: dict[NotificationType, tuple[str, ...]] = {
    "appointment_confirmation": (*_APPOINTMENT, *_CONTACT, "calendar_google_url", *_MANAGE),
    "appointment_reminder": (
        *_APPOINTMENT,
        *_CONTACT,
        "checkin_url",
        "calendar_google_url",
        *_MANAGE,
    ),
    "appointment_cancelled": (*_APPOINTMENT, "cancellation_reason", "clinic_phone"),
    "welcome": (*_CONTACT, "clinic_hours"),
    "budget_sent": (
        "budget_number",
        "budget_date",
        "treatments",
        "subtotal",
        "discount_amount",
        "total",
        "validity_days",
        "notes",
        "custom_message",
        "clinic_phone",
        "public_url",
    ),
    "budget_accepted": ("budget_number", "accepted_date", "total", "notes", "clinic_phone"),
    "budget_reminder": (
        "budget_number",
        "milestone_days",
        "total",
        "valid_until",
        "public_url",
        "clinic_phone",
    ),
    "invoice_sent": (
        "invoice_number",
        "invoice_date",
        "due_date",
        "items",
        "subtotal",
        "total_discount",
        "total_tax",
        "total",
        "balance_due",
        "billing_name",
        "custom_message",
        *_CONTACT,
    ),
    "recall_reminder": ("reason", "due_month", "clinic_phone"),
}

# Also treat fields absent on the generic staff-send path as optional. For
# example, that path supplies a check-in link only if caller context has one.
_OPTIONAL = {
    "calendar_google_url",
    "appointment_cancel_url",
    "appointment_change_url",
    "clinic_phone",
    "clinic_address",
    "professional_name",
    "cabinet_name",
    "treatment_type",
    "clinic_hours",
    "cancellation_reason",
    "checkin_url",
    "discount_amount",
    "validity_days",
    "due_date",
    "invoice_date",
    "total_discount",
    "total_tax",
    "notes",
    "custom_message",
    "public_url",
    "valid_until",
    "reason",
    "due_month",
    "billing_name",
    "milestone_days",
}
# staff/manual paths do not populate invoice or recall details automatically
_PATH_OPTIONAL = {
    "invoice_sent": set(_EVENT_FIELDS["invoice_sent"]) - set(_CONTACT),
    "recall_reminder": {"due_month", "reason"},
    "budget_reminder": {"budget_number", "total"},
    "budget_accepted": {"accepted_date"},
}

_PRIVATE_ON_WHATSAPP = {
    "calendar_google_url",
    "appointment_cancel_url",
    "appointment_change_url",
    "items",
    "treatments",
    "notes",
    "custom_message",
    "reason",
    "cancellation_reason",
    "billing_name",
    "balance_due",
    "subtotal",
    "discount_amount",
    "total_discount",
    "total_tax",
    "total",
}


def available_fields(key: TemplateKey, channel: Channel) -> tuple[str, ...]:
    if key == "booking_staff_alert":
        return (
            ("appointment_date", "appointment_time", "professional_name", "reason", "inbox_url")
            if channel == Channel.EMAIL
            else ()
        )
    if key in _BOOKING_REQUEST_FIELDS:
        return (
            ("patient_name", "clinic_name", "locale", *_BOOKING_REQUEST_FIELDS[key])
            if channel == Channel.EMAIL
            else ()
        )
    if channel not in (Channel.EMAIL, Channel.WHATSAPP):
        return ()
    fields = ("patient_name", "clinic_name", "locale", *_EVENT_FIELDS[key])
    return tuple(
        field for field in fields if channel == Channel.EMAIL or field not in _PRIVATE_ON_WHATSAPP
    )


def example_context(key: TemplateKey, locale: str, clinic, *, minimal: bool = False) -> dict:
    context = {
        "patient_name": "Alex Example",
        "clinic_name": "Clínica Ejemplo" if locale == "es" else "Example Dental",
        "locale": locale,
        "clinic_phone": "+34 900 000 000",
        "clinic_address": {
            "street": "Example Street",
            "postal_code": "00000",
            "city": "Example City",
        },
        "professional_name": "Sam Example",
        "cabinet_name": "Room 1",
        "treatment_type": "Check-up",
        "clinic_hours": "09:00–17:00",
        **appointment_when_context(
            # 10:30 on the clinic's own clock, not 10:30 UTC.
            datetime(2027, 3, 8, 10, 30, tzinfo=clinic_zone(clinic.timezone if clinic else None)),
            clinic,
            locale,
        ),
        "cancellation_reason": "Schedule change",
        "inbox_url": "https://example.org/online-booking",
        "confirm_url": "https://example.invalid/p/booking/clinic#token=example",
        "expires_minutes": 120,
        "expires_hours": 2,
        "rejection_message": "Example message from the clinic",
        "appointment_cancel_url": "https://example.invalid/p/booking/manage/clinic#t=example&i=cancel",
        "appointment_change_url": "https://example.invalid/p/booking/manage/clinic#t=example&i=change",
        "calendar_google_url": "https://calendar.google.com/calendar/render?action=TEMPLATE&text=Appointment&dates=20270308T093000Z/20270308T100000Z",
        "checkin_url": "https://example.invalid/check-in",
        "public_url": "https://example.invalid/estimate",
        "budget_number": "QUOTE-001",
        "budget_date": "01/03/2027",
        "treatments": [{"name": "Example item", "tooth": None, "price": 100.0}],
        "subtotal": 100.0,
        "total": 90.0,
        "discount_amount": 10.0,
        "validity_days": 30,
        "notes": "Example note",
        "custom_message": "Example message",
        "accepted_date": "02/03/2027",
        "milestone_days": 7,
        "valid_until": "31/03/2027",
        "invoice_number": "INV-001",
        "invoice_date": "02/03/2027",
        "due_date": "31/03/2027",
        "items": [
            {"description": "Example item", "quantity": 1, "unit_price": 100.0, "line_total": 100.0}
        ],
        "total_discount": 10.0,
        "total_tax": 0.0,
        "balance_due": 45.0,
        "billing_name": "Alex Example",
        "reason": "Routine check-up",
        "due_month": "03/2027",
    }
    context = with_address_line(context)
    optional = optional_fields(key) if minimal else set()
    return {
        field: context[field]
        for field in available_fields(key, Channel.EMAIL)
        if field not in optional
    }


def optional_fields(key: TemplateKey) -> set[str]:
    if key == "booking_staff_alert":
        return set()
    if key in _BOOKING_REQUEST_FIELDS:
        return {"clinic_phone", "clinic_address"} | (
            {"rejection_message", "expires_hours"} & set(_BOOKING_REQUEST_FIELDS[key])
        )
    return _OPTIONAL | _PATH_OPTIONAL.get(key, set())
