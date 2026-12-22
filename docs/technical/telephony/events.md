---
module: telephony
last_verified_commit: 0000000
---

# telephony — events

## Published

| Event | When | Payload |
|-------|------|---------|
| `call.ringing` | inbound/outbound call starts ringing | clinic_id, call_log_id, call_id, event, direction, from_number, to_number, patient_id (null when unmatched) |
| `call.answered` | call answered | same |
| `call.ended` | call ended (answered earlier) | same |
| `call.missed` | explicit missed event, or ended-without-answer on inbound | same |
| `call.unknown_caller` | alongside an inbound `call.ringing` when no patient matched | same |

Each event is published once per call: status only moves forward
(ringing → answered → ended/missed), and a repeated or out-of-order
webhook behind the current status publishes nothing. The exception is a
`call.answered` that arrives after the call was already recorded as
`missed`: it is published, and the call becomes `ended` (answered), so
a `call.missed` subscriber may see a later `call.answered` for the same
`call_log_id`.

All published with `db=` (transactional, ADR 0019). No bundled
subscriber — `patient_timeline` / `integrations` may subscribe without
importing this module.

## Subscribed

_This module subscribes to no events._
