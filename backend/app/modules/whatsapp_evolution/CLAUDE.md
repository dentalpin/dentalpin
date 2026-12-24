# whatsapp_evolution module

WhatsApp delivery for the notifications gateway through a **self-hosted
Evolution API server** (v2, a WhatsApp Web gateway). The clinic connects its
own WhatsApp number by scanning a QR code in Settings → Integrations; from
then on reminders, budgets, invoices and free-form replies go out from that
number, and patient replies plus delivery receipts come back into the
patient conversation thread. Community, installable/removable. All comms
logic (routing, consent, outbox, retries) lives in `notifications`; this
module is the wire.

ADR 0016 (channel adapters), ADR 0017 (inbound/conversation), ADR 0020
(registration from `on_activate`).

## Public API

Routes at `/api/v1/whatsapp_evolution/`:

| Method | Path | Auth |
|---|---|---|
| GET | `/settings` | `whatsapp_evolution.settings.read` (also refreshes the live state) |
| POST | `/connect` | `whatsapp_evolution.settings.write` (creates the instance if needed, returns a QR data-URI) |
| POST | `/disconnect` | `whatsapp_evolution.settings.write` (logs the instance out) |
| POST | `/test` | `whatsapp_evolution.settings.write` |
| POST | `/webhook/{token}` | **PUBLIC** — per-clinic random token in the path |

## Operator configuration

The Evolution server is chosen by whoever runs the deployment, never by the
clinic and never stored in the database:

| Env var | Purpose |
|---|---|
| `EVOLUTION_API_URL` | Base URL of the Evolution server |
| `EVOLUTION_API_KEY` | Its global API key (sent as the `apikey` header) |
| `EVOLUTION_WEBHOOK_BASE` | Public base URL Evolution uses to reach DentalPin (falls back to `PUBLIC_URL`) |

Without the first two the adapter reports `supports() == False` and the
settings page shows a "server not configured" notice.

## Dependencies

`manifest.depends = ["notifications"]`. The only cross-module imports are
`app.modules.notifications.channels` (adapter contract) and
`NotificationGateway` (inbound replies, delivery receipts, patient match),
all through `depends`.

## Channel adapter

`EvolutionWhatsappAdapter` (`adapter.py`) registers into
`notifications.channels.channel_registry` from `on_activate` (ADR 0020);
`uninstall()` unregisters it. `supports()` = server configured **and** the
clinic's instance is connected (`is_active`). `send()` renders the text the
gateway hands over (Jinja, like `whatsapp_manual`), posts it to
`/message/sendText/{instance}` and returns Evolution's `key.id` as
`provider_message_id` so receipts can be matched later.

Capabilities declared on the adapter:

- `requires_provider_template = False` — free text from the clinic number, no
  Meta-approved template.
- `requires_whatsapp_opt_in = False`.
- `session_window_free = True` — a linked WhatsApp Web session has no 24h
  patient-initiated window, so the gateway lets staff send a free-form reply
  even if the patient never wrote first (see the adapter protocol docstring in
  `notifications/channels/base.py`).

`normalize_recipient` resolves local numbers against the clinic's
`settings.country`; with no country only `+CC` numbers parse (same fallback as
`whatsapp_manual`).

## Webhook (trust boundary)

`POST /webhook/{token}` is public; the unguessable per-clinic
`webhook_token` is the authentication (unknown token → 404, rate limited).
Evolution is told the URL when the instance is configured. Events handled:

- `messages.upsert` — inbound text/media placeholder → resolve patient by phone
  → `NotificationGateway.record_inbound_reply`. Own messages (`fromMe`),
  groups and status broadcasts are ignored; `@lid` ids fall back to the
  alternate phone JID.
- `messages.update` — delivery/read/error status →
  `NotificationGateway.record_delivery_status`.
- `connection.update` — flips `is_active` when the phone connects/disconnects.

## Instances

One Evolution instance per clinic, named `dentalpin-<first 8 chars of the
clinic id>`, created on first `/connect`. The DB only stores that name, the
webhook token, the connection flag and last delivery/error — no credentials.

## Lifecycle

- `installable=True`, `auto_install=False`, `removable=True`.
- Own Alembic branch `whatsapp_evolution` (`wev_0001`). The round-trip
  uninstall test drops only `whatsapp_evolution_settings`.

## Gotchas

- **Text comes from clinic templates.** The module seeds no templates; as with
  `whatsapp_manual`, automated messages need a clinic WhatsApp template for
  their notification type, otherwise the send is skipped
  (`no_whatsapp_text`).
- **`last_delivery_at` / `last_error` are flushed, not committed** — the
  gateway's dispatcher owns the commit for the delivery attempt.
- **Brazilian mobiles** may appear in JIDs without the 9th digit; the webhook
  tries both variants when matching a patient by phone.
- **Unofficial channel.** Evolution drives WhatsApp Web, not the Cloud API;
  clinics should know the usual WhatsApp Web account risks. Use
  `whatsapp_kapso` for the official API.

## Related ADRs

- `docs/adr/0016-channel-adapter-architecture.md`
- `docs/adr/0020-install-state-gates-runtime.md`

## CHANGELOG

See `./CHANGELOG.md`.
