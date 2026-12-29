# Changelog — telephony module

## Unreleased

- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1668): `ingest_event` is forward-only (ringing → answered → ended/missed). A repeated or out-of-order event on a call already past it changes nothing and is not published again (a retried `call.ringing` used to reopen an ended call into `/calls/active` and the pop). A late `call.answered` on a finished call without `answered_at` records it, turns `missed` into `ended` and publishes `call.answered`. A `call.ended` after an explicit `call.missed` is no longer published.
- fix(#1670): "Search patient" for an unknown or ambiguous caller (calls page banner and call pop) links to `/patients?q=<number>`, so the patient list opens searched for the number. It linked `?phone=`, which the list does not read, and opened unfiltered.
- feat: a call whose number is no patient's main phone is matched against `secondary_phones` (same full-number check, exactly one patient). Imported landlines sit there.
- fix(#1559): the calls list goes back to page 1 when the status filter changes; it kept the current page, so filtering from page 3 showed an empty list with no pager to get back.
- fix(#1571): a GDPR `phone` erasure now replaces the patient's number on their call log rows with `[erased]` (rows are kept), and the erasure coverage lists a `telephony` row. The call log used to keep the number.
- fix(#1525): the caller match skips archived patients. An archived duplicate sharing the live patient's number used to make the call unmatched (no screen pop), and a number held only by an archived patient popped the archived file.
- fix(#964): an outbound call is matched on the number dialled (`to_number`), not on the clinic's own line. It used to link nobody (or whichever patient record held the clinic's number), publish `call.unknown_caller` and pop up as an incoming call. `call.unknown_caller` and the call pop are now inbound-only.
- fix(#973): the caller match is confirmed on the whole normalized number, as the module contract says, not on the last nine digits again. A foreign number or a six-digit extension sharing a patient's tail used to link that patient.
- fix(#986): an inbound call that ends unanswered (stored as `missed`) is published as `call.missed`, as `docs/technical/telephony/events.md` documents; it used to go out as `call.ended`. A `call.ended` after an explicit `call.missed` stays `call.ended`.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.
- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- feat(i18n): Arabic (`ar`) locale for the module's frontend layer.
- fix(#64): the three post-merge review follow-ups from #349 — the first-event unique-constraint race adopts the winner's row via a savepoint instead of failing; the `callPop` poll is gated on a new cheap `GET /status` probe (10-min re-check) so unconfigured clinics don't pay the 15s cadence; the plugin's seen-ids set is capped at 200.

- feat(#64): initial release — phase 1 of the CTI design: HMAC-verified
  inbound event webhook (any PBX / Zapier), E.164 normalization,
  caller→patient matching, persistent call log with live view and
  polling screen-pop toast, `call.*` bus events, settings page with
  show-once signing secret.
