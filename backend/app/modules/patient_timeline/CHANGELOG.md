# Changelog — patient_timeline module

## Unreleased

- feat(#1818): record session performer corrections and the shared batch identifier for both correction events.

- feat(#1818): subscribe to `odontogram.treatment.performer_changed` (`on_treatment_performer_changed`) to log professional reassignments ("Profesional cambiado de X a Y por Z") inside the publisher's transaction savepoint, with i18n title reconstruction in `timelineTitle.ts`.

- fix(#1953): `appointment.scheduled`, `budget.sent` and `budget.rejected` entries are created by the payload's `created_by` / `sent_by` / `rejected_by` (were always empty).
- fix: write the performed-treatment entry in the treatment transaction so a failed registration leaves no history row.
- fix(#1750): the timeline entries for `prescription.issued` / `prescription.cancelled` are created by the payload's `user_id` (was always empty).
- fix(#1682): a retried email/WhatsApp gets one "failed" timeline entry instead of one per failed attempt (up to 5); a retry that goes through still adds its "sent" entry. The notification handlers skip an event already recorded for the same `(event_type, source_id)`.
- feat(#1606): the timeline entry for `odontogram.treatment.performed` is created by `recorded_by` (the user who logged it) instead of `performed_by`.
- feat(#1611): a timeline entry whose source has no page of its own (a sent or failed email/WhatsApp, a received reply) can be opened when a module registers a component for its `source_table` in the new `patient.timeline.entryDetail` slot (the notifications module does it for `communication_messages`, gated by `notifications.logs.read`). The entry is only clickable when that slot resolves for the user. No backend change: `source_table`/`source_id` already point at the message.

- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1174): timeline headings are rebuilt from event_type + event_data in the viewer's language instead of printing the stored Spanish title; handlers now also store the treatment/plan/item name, message subject and document title in event_data (stored title unchanged).
- fix(#1175): timeline dates and times use the UI language instead of English for every non-Spanish locale.
- fix(#1155): notes written on an appointment (`clinical_notes.appointment_clinical_created` / `appointment_administrative_created`) now land on the patient timeline; they had no subscriber. The stored `event_type` for clinical notes is now the real event name (plan notes were stored as the non-existent `clinical_notes.treatment_plan_created` instead of `clinical_notes.plan_created`; older rows keep the old value).

- fix(#948): the appointment-lifecycle and orthodontic handlers take `db` and record inside a savepoint of the publisher's transaction. A booking that created the patient and the appointment together lost its timeline entry to the `patient_timeline_patient_id_fkey` violation; a failed timeline insert still cannot roll back the booking.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- docs(#707): CLAUDE.md claimed the routes mount at
  `/api/v1/patient-timeline/`; the loader mounts every module under its
  Python name, so the real prefix is `/api/v1/patient_timeline/`.

- feat(#657): owns the `patient_timeline` GDPR erasure coverage scope
  (`get_erasure_contributors()`). The feed is retained as the clinic's
  record of events (Art. 17(3)(b)) and nothing is redacted; the row only
  replaces one `gdpr` used to hardcode, so uninstalling the module now
  removes the claim with it.

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- refactor(#309): the demo seed moved to the host seeds package (`app/seeds/patient_timeline_demo.py`) — the module deliberately declares only `patients`, and the seed's five cross-module imports had it on the isolation allowlist; all five entries drained.

- feat(#287): subscribes the generic notification.sent/notification.failed events (all channels) instead of the legacy email.* pair — WhatsApp outbound now shows on the timeline.

- i18n(#131/#275): demo-seed treatment names fall back to any non-empty
  catalog translation after `es→en→fr→pt→ta`.

- fix(#184): type-check clean — guard the IntersectionObserver entry before reading `isIntersecting`.
- docs(#183): handlers documented as own-session/payload-only — the timeline records what the payload carries and must never be able to fail the event it logs.
- i18n: add `pt` fallback to treatment name resolution in the demo
  timeline seed.

- feat(agents): expose `tools.py` — `get_patient_timeline` (READ)
  wrapping `TimelineService.get_timeline`. Returns structured event
  metadata only (type/category/title/timestamp); free-text description +
  event_data omitted so no un-redactable prose reaches the cloud LLM.
  Issue #81 P0 batch.

- perf(list): drop the ``select_from(query.subquery())`` count
  anti-pattern in ``TimelineService.get_timeline``; count now runs
  directly over the indexed ``(clinic_id, patient_id)`` filter.
- fix(isolation): ``PatientTimeline.patient`` no longer uses
  ``back_populates="timeline_entries"`` — that attribute was removed
  from the foundational ``patients`` module so it would stop pointing
  at this consumer. Relationship stays one-directional.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).

### Added (plan/budget workflow rework, 2026-04-29)

- Subscribed to 8 new cross-module events with snapshot payloads:
  `treatment_plan.{confirmed,closed,reactivated}` and
  `budget.{rejected,expired,renegotiated,viewed,reminder_sent}`. All
  rendered as Spanish-titled timeline entries; no upstream ORM imports.

## 0.1.0 — initial

- Unified activity log per patient.
- Subscribes to 22 events across the system.
- Append-only model with archive instead of delete.
