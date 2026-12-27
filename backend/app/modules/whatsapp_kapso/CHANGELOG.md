# Changelog — whatsapp_kapso module

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1680): a template mapped on the settings page is stored under the language of the template itself (`en_US` serves English patients, `pt_BR` Brazilian Portuguese, `zh_CN` Simplified Chinese) instead of always Spanish, and the message and the test send go out with the template's own Meta language code. It used to be saved as Spanish and "pending" while the page said mapped, so non-Spanish patients got no WhatsApp. `POST /templates/map` now answers the stored locale and status, and refuses a template that was not synced (404).
- fix(#1506): emptying the WhatsApp business account ID or the display number on the settings page clears it; it used to report "saved" and keep the old value (template sync kept using the old account). Omitted keys and the write-only secrets are left alone.
- fix(#965): an inbound reply from a number several patients share is recorded without a patient instead of failing with a 500 (so Kapso retried and the reply was lost) or being attached, with its 24h window, to an arbitrary family member.
- fix(#972): a `phone_number_id` another clinic already uses is refused with 409, and the webhook picks, among the clinics carrying the id, the one whose secret verifies the signature. A second clinic saving the same id used to make every webhook for it raise `MultipleResultsFound` (500), so the first clinic stopped receiving replies and receipts.

- fix: `POST /templates/map` types `notification_type` as the
  notifications `NotificationType`, so a template mapped to a type that is
  never sent answers 422 instead of being stored unused. The settings
  page's type list is kept equal to it by a backend test.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- fix: getting-started rule links to `/settings/integrations/whatsapp-kapso` (was a 404).

- fix(#326): the connect-WhatsApp onboarding rule carries `permission: 'whatsapp_kapso.settings.read'`.

- fix(#126): de/it/pl locale parity with en (onboarding + message-type labels).

- feat(#334): Hungarian (hu) locale for the module's frontend layer.

- feat(i18n): Arabic (ar) locale for the module's frontend layer.

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- feat(#287): NOTIFICATION_TYPES gains invoice_sent/budget_reminder/recall_reminder (i18n labels); new getting-started rule warns when the clinic prefers WhatsApp but Kapso isn't connected.


- feat(#131): German (de) locale for the module's frontend layer.

- feat(#144, #132): Polish (pl) and Italian (it) locales for the module's frontend layer.
- fix(#91): `KapsoAdapter` is registered in the channel registry from `on_activate()` — on every boot the module is installed — instead of at import time, so an uninstalled module no longer serves WhatsApp (and no longer queries `whatsapp_kapso_settings` once its tables are gone).
- i18n: add Tamil locale (`ta.json`) with full UI coverage.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(ui): surface the API error instead of a generic toast in the settings page (save, sync, map, test).
  `catch {}` discarded the server's message, so any failure read as
  "Error" with no way to tell what went wrong. Now via
  `errorMessage()` / `errorDetail()`.

- i18n: add Portuguese locale (`pt.json`) with full UI coverage.

- i18n: add French locale (`fr.json`) with full UI coverage.

- feat: initial release. WhatsApp delivery for the notifications gateway via
  Kapso (Meta Cloud API). Community, installable/removable (issue #63).
- `KapsoAdapter` (template + free-form session sends) registered into the
  notifications channel registry at import time; unregistered on uninstall.
- Public signed `/webhook` (HMAC-SHA256 per clinic, resolved by
  `phone_number_id`): inbound → `record_inbound_reply`, status →
  `record_delivery_status`. Idempotent on the Kapso message id.
- Per-clinic credentials (`WhatsappKapsoSettings`) + template cache
  (`WhatsappKapsoTemplate`); secrets Fernet-encrypted. Alembic branch
  `wak_0001`.
- Template auto-sync from Kapso + type→template mapping written into
  `notification_templates` via the gateway's public seam.
- Frontend connect/settings layer (credentials, webhook URL, template sync +
  mapping, test send). i18n ES/EN.
