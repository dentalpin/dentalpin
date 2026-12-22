---
module: whatsapp_evolution
last_verified_commit: 0000000
---

# whatsapp_evolution — events

This module **does not register event handlers and emits no events of its
own**. Outbound messages are driven by the notifications gateway's outbox;
inbound replies and receipts are handed to `NotificationGateway`
(`record_inbound_reply`, `record_delivery_status`), which publishes
`notification.reply_received` / `notification.delivered`.
