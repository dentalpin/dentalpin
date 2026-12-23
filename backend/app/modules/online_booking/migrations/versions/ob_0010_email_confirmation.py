"""Per-clinic email confirmation and readable system email windows (#1593)."""

import sqlalchemy as sa

from alembic import op

revision = "ob_0010"
down_revision = "ob_0009"
branch_labels = None
depends_on = None

_TABLE = "online_booking_settings"
_MARKER = "Seeded by online_booking ob_0010"
_INSERT = sa.text("""
    INSERT INTO notification_templates
        (id, clinic_id, channel, template_key, locale, subject, body_html,
         body_text, is_system, is_active, description, created_at, updated_at)
    SELECT gen_random_uuid(), NULL, 'email', 'booking_received', CAST(:locale AS VARCHAR(5)),
           :subject, :html, :body, TRUE, TRUE, :marker, now(), now()
    WHERE NOT EXISTS (
        SELECT 1 FROM notification_templates WHERE clinic_id IS NULL
        AND channel = 'email' AND template_key = 'booking_received' AND locale = CAST(:locale AS VARCHAR(5))
    )
""")


def _receipts():
    # Match the other booking templates' English fallback for untranslated locales.
    for locale in ("es", "en", "ar", "de", "fr", "hi", "hu", "it", "pl", "pt", "ta", "te"):
        if locale == "es":
            subject = "Solicitud recibida en {{ clinic_name }}"
            received = "Hemos recibido tu solicitud para el {{ appointment_date }} a las {{ appointment_time }}."
            pending = "Aún no es una cita confirmada."
            review = (
                "La clínica revisará la agenda y te escribirá por correo electrónico "
                "para confirmarla o proponerte otra hora."
            )
            contact = "Si tienes cualquier duda, llámanos al {{ clinic_phone }}."
        else:
            subject = "Request received by {{ clinic_name }}"
            received = (
                "We received your request for {{ appointment_date }} at {{ appointment_time }}."
            )
            pending = "Your appointment is not yet confirmed."
            review = (
                "The clinic will check the schedule and email you to confirm your appointment "
                "or suggest another time."
            )
            contact = "If you have any questions, call us at {{ clinic_phone }}."
        yield {
            "marker": _MARKER,
            "locale": locale,
            "subject": subject,
            "html": (
                f"<p>{received}</p><p><strong>{pending}</strong> {review}</p>"
                "{% if clinic_phone %}<p>" + contact + "</p>{% endif %}"
            ),
            "body": (
                f"{received}\n\n{pending} {review}"
                "{% if clinic_phone %}\n\n" + contact + "{% endif %}"
            ),
        }


# Keep the existing numeric context, including for messages already in the outbox.
_WINDOWS = (
    (
        "en los próximos {{ expires_minutes }} minutos",
        "en un plazo de {% if expires_hours | default(none) == 1 %}1 hora"
        "{% elif expires_hours | default(none) %}{{ expires_hours }} horas"
        "{% else %}{{ expires_minutes }} minutos{% endif %}",
    ),
    (
        "within the next {{ expires_minutes }} minutes",
        "within {% if expires_hours | default(none) == 1 %}1 hour"
        "{% elif expires_hours | default(none) %}{{ expires_hours }} hours"
        "{% else %}{{ expires_minutes }} minutes{% endif %}",
    ),
)


def _update_windows(*, reverse: bool = False) -> None:
    for old, new in _WINDOWS:
        op.get_bind().execute(
            sa.text(
                """
                UPDATE notification_templates
                   SET body_html = replace(body_html, :old, :new),
                       body_text = replace(body_text, :old, :new)
                 WHERE clinic_id IS NULL AND is_system AND channel = 'email'
                   AND template_key = 'booking_confirmation'
                   AND description = 'Seeded by online_booking ob_0003 (system booking email templates)'
                """
            ),
            {"old": new if reverse else old, "new": old if reverse else new},
        )


def upgrade() -> None:
    op.add_column(
        _TABLE,
        sa.Column(
            "require_email_confirmation", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
    )
    op.add_column(
        _TABLE, sa.Column("confirmation_minutes", sa.Integer(), nullable=False, server_default="10")
    )
    op.create_check_constraint(
        "ck_ob_confirmation_minutes", _TABLE, "confirmation_minutes BETWEEN 10 AND 1440"
    )
    for row in _receipts():
        op.get_bind().execute(_INSERT, row)
    _update_windows()


def downgrade() -> None:
    _update_windows(reverse=True)
    op.get_bind().execute(
        sa.text("""
            DELETE FROM notification_templates WHERE clinic_id IS NULL AND is_system
            AND channel = 'email' AND template_key = 'booking_received' AND description = :marker
        """),
        {"marker": _MARKER},
    )
    op.drop_constraint("ck_ob_confirmation_minutes", _TABLE, type_="check")
    op.drop_column(_TABLE, "confirmation_minutes")
    op.drop_column(_TABLE, "require_email_confirmation")
