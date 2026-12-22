# Changelog — whatsapp_evolution module

## Unreleased

- feat: initial release — WhatsApp channel adapter that sends from the
  clinic's own number through a self-hosted Evolution API server (QR
  pairing from Settings → Integrations, test message, disconnect), with an
  inbound webhook that records patient replies and delivery/read receipts in
  the patient conversation. Server URL and key come from
  `EVOLUTION_API_URL` / `EVOLUTION_API_KEY`. Own Alembic branch
  `whatsapp_evolution`. Locales: en, es, fr, pt, de, it.
- feat(notifications): adapters may declare `session_window_free = True`
  (no 24h window), used here.
