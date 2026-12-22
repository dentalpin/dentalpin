---
module: whatsapp_evolution
last_verified_commit: 0000000
---

# whatsapp_evolution — overview

WhatsApp delivery for the notifications gateway through a **self-hosted
Evolution API server** (v2). Community module, installable/removable. The
clinic scans a QR code to link its own WhatsApp number; messages then go out
from that number and replies come back into the patient conversation.

> **Warning — WhatsApp Web, not the official API.** This connects your
> number through WhatsApp Web, not the official WhatsApp Business API.
> WhatsApp may restrict numbers used this way, and messages pass through the
> Evolution server your installation runs. Use a number you can afford to lose
> access to. The same warning is shown on the settings page, above the
> connect button.

Because there is no 24h window, the gateway still enforces the patient's
WhatsApp opt-out for free-form (`session`) replies: a patient with
`whatsapp_enabled = False` never receives one, even with `force_send`.

## What it is

The wire under the channel-adapter architecture (ADR 0016), registered from
`on_activate` (ADR 0020):

- **`EvolutionWhatsappAdapter`** delivers the `whatsapp` channel by calling
  Evolution's `sendText` for the clinic's instance. It needs no
  Meta-approved template and has no 24h session window
  (`session_window_free = True`). Unregisters on uninstall.
- **Settings page** (Settings → Integrations): connect (QR code with polling
  and refresh), connection status with the linked number, disconnect, test
  message.
- **Public webhook** `POST /api/v1/whatsapp_evolution/webhook/{token}`:
  inbound patient messages, delivery/read receipts and connection changes.

## Operator vs clinic

The Evolution server is chosen by the operator with `EVOLUTION_API_URL`,
`EVOLUTION_API_KEY` and (for the callback URL) `EVOLUTION_WEBHOOK_BASE` or
`PUBLIC_URL`. The database only holds, per clinic, the instance name
(`dentalpin-<8 chars of clinic id>`), a random webhook token, the connection
flag and the last delivery/error.

## Coexistence

Can be installed alongside `whatsapp_kapso`, `whatsapp_webhook` and
`whatsapp_manual`; the gateway uses the adapter whose `supports()` says the
clinic configured it.

## Text

No templates are seeded. Automated messages are rendered from the clinic's
WhatsApp templates (as in `whatsapp_manual`); free-form conversation replies
are sent as typed.
