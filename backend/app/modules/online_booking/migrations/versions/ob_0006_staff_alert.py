"""Opt-in email alerts for staff on confirmation."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "ob_0006"
down_revision = "ob_0005"
branch_labels = None
depends_on = None

_MARKER = "Seeded by online_booking ob_0006"
_INSERT = sa.text("""
    INSERT INTO notification_templates
        (id, clinic_id, channel, template_key, locale, subject, body_html,
         body_text, is_system, is_active, description, created_at, updated_at)
    SELECT gen_random_uuid(), NULL, 'email', 'booking_staff_alert', CAST(:locale AS VARCHAR(5)),
           :subject, :html, :body, TRUE, TRUE, :marker, now(), now()
    WHERE NOT EXISTS (
        SELECT 1 FROM notification_templates WHERE clinic_id IS NULL
        AND channel = 'email' AND template_key = 'booking_staff_alert' AND locale = CAST(:locale AS VARCHAR(5))
    )
""")


def upgrade() -> None:
    op.add_column(
        "online_booking_settings",
        sa.Column("staff_emails", JSONB(), nullable=False, server_default="[]"),
    )
    for locale in ("es", "en", "ar", "de", "fr", "hi", "hu", "it", "pl", "pt", "ta", "te"):
        if locale == "es":
            subject = "Nueva solicitud online confirmada"
            action = "Revisar solicitudes"
            when = "{{ appointment_date }} a las {{ appointment_time }}"
            details = "Motivo: {{ reason }} · Profesional: {{ professional_name }}"
        else:
            subject = "New online booking request confirmed"
            action = "Review requests"
            when = "{{ appointment_date }} at {{ appointment_time }}"
            details = "Reason: {{ reason }} · Professional: {{ professional_name }}"
        op.get_bind().execute(
            _INSERT,
            {
                "marker": _MARKER,
                "locale": locale,
                "subject": subject,
                "html": f"<h2>{subject}</h2><p>{when}</p><p>{details}</p>"
                + '<a href="{{ inbox_url }}">'
                + action
                + "</a>",
                "body": f"{when}\n{details}\n{action}: " + "{{ inbox_url }}",
            },
        )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("""
            DELETE FROM notification_templates WHERE clinic_id IS NULL AND is_system
            AND channel = 'email' AND template_key = 'booking_staff_alert' AND description = :marker
        """),
        {"marker": _MARKER},
    )
    op.drop_column("online_booking_settings", "staff_emails")
