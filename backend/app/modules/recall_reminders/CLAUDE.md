# recall_reminders module

The module connects recalls to notifications. It has no models, routes or UI.
The clinic chooses the timing in the notifications settings.

## What it does

`settings.recall_reminder.recall_mode` defaults to `created`. The
`recall.created` handler calls `NotificationGateway.enqueue` on the
publisher's session in a savepoint (ADR 0019). A rollback also rolls
back the message. The key is `recall_reminder:{recall_id}`.

In `before_due` mode the handler returns early. The hourly
`send_recall_reminders` job processes each clinic during its local
09:00 hour, with a separate transaction for each clinic. It checks
`enabled` and `auto_send`, then locks eligible recalls and enqueues
through the same gateway. The gateway handles patient preferences,
consent, channel choice and delivery. The job publishes no recall
event. Any recent edit, including postponement, reopens the seven-day
catch-up window; the monthly key prevents a repeated send. See the [timing rules](../../../../docs/technical/recall_reminders/overview.md).

## Template

Ships `backend/templates/email/{locale}/recall_reminder.html` for
en/es/fr/pt/ta — no setup step required. The `notification_templates`
DB table is a per-clinic *override* (create one there only if a clinic
wants custom wording); the shipped file is the system default,
resolved automatically by `EmailService._render_template`'s
file-fallback when no DB row exists.

Available template variables (resolved by the shared enqueue helper): `patient_name`, `clinic_name`, `clinic_phone`,
`clinic_address` (the clinic row's JSONB dict; the email send path flattens
it to one line; both feed the `tel:` button and the footer, #1154), `reason`,
`due_month` (humanized in the message's locale, e.g. `"September 2026"`
/ `"septiembre de 2026"`, not the raw `"2026-09-01"` from the payload;
the locale is the patient's `preferred_locale`, else the clinic's
communication language, the same order the gateway renders the template
in, #975; `pt-BR` is passed to babel as `pt_BR`, #1135). `reason` is the
label of the stored code in that same locale (`ortho_review` → "Ortho
review" / "Revisión ortodoncia", #1135), from `reason_labels.py`: a
backend copy of the recalls UI's `recalls.reasons` strings, kept equal by
a test. `pt-BR` uses the `pt` labels, an unknown locale the `en` ones,
and an unknown code gives `None` so the template's `{% if reason %}`
leaves it out. The creation path uses the event code. Scheduled reminders set `reason` to
an empty string and omit clinical notes. Put any booking URL in the editable template.

## Dependencies

`manifest.depends = ["recalls", "notifications", "patients"]` — imports
`NotificationGateway` directly from `notifications.gateway` (a
synchronous call, not just a read of another module's table), reads
`Patient` (clinic-scoped) for the template context, and listens for
`recalls`' event. Legal under ADR 0002 / 0003 because all three are
declared.

## Lifecycle

- `installable=True`, `auto_install=False`, `removable=True`.
- No tables of its own, but carries a single no-op Alembic revision
  (`rr_0001`, own branch, empty upgrade/downgrade) purely so
  `removable=True` has a self-contained branch to validate against —
  see `app/core/plugins/manifest_validator.py`'s
  `module_branch_is_isolated` check.
- The loader registers the handler and the hourly job for installed modules.

## CHANGELOG

See `./CHANGELOG.md`.
