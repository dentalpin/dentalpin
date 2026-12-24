---
module: telephony
last_verified_commit: 0000000
---

# telephony — overview

CTI gateway (issue #64, phase 1). A public HMAC-verified webhook accepts
normalized call events from any source (PBX call-flow, Zapier / Make),
numbers are normalized to E.164, callers are matched against non-archived patients (main phone first, then secondary phones),
every call lands in a persistent log, and `call.*` events go on the bus.
The screen-pop is a polling toast for users with `telephony.calls.read`;
`/calls` is the log + live view. Community module,
installable/removable.

Vendor adapters (aircall / 3cx / twilio_voice) arrive later as their own
community modules posting into this same gateway. The ingest payload is
documented in the module `CLAUDE.md` and is a public contract.

## GDPR erasure

A `phone` erasure (`gdpr` module) reaches the call log through the
`telephony` erasure contributor (`erasure.py`, registered by
`get_erasure_contributors`). On every call matched to the erased patient,
the patient's end of the call is replaced by `[erased]`: `from_number` on an
inbound call, `to_number` on an outbound one (the clinic's own line stays).
The rows are anonymised, not deleted: the log is the record that the call
took place, and nothing in this repository's docs requires keeping the
caller's number. Status, timestamps, duration and the staff note stay.
An email- or identity-only run reports `not_applicable`.
