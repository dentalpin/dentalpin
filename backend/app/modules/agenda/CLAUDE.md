# Agenda module

Appointments, scheduling, cabinets. Owns the `Appointment` entity and
its state machine.

## Patient calendar export (#1724)

`ics.build_patient_calendar` builds an email attachment and optional Google Calendar URL from the same title, clinic location and UTC interval. Only the authenticated staff export may read treatment, patient or professional details. Both use the same appointment UID and UTF-8 content-line writer.

## Home reminders (#1587)

Home queries seven clinic dates through useScheduleAvailability and falls back to tomorrow. Both the "today" list and the reminder day are the clinic's calendar day (`clinicNow`), sent as naive wall-clock bounds the API reads in the clinic zone (#1893). The optional notifications preview returns channel flags for the whole panel. A missing endpoint or send permission leaves confirmation independent. Bulk confirmation reuses the appointment transition per row for its authorization, audit trail and individual errors.

## Public API

Routes mounted at `/api/v1/agenda/`. See `router.py` for the full
surface (appointments CRUD, transitions, cabinet assignments, kanban).

**QR check-in.** Staff mints a signed 15-minute token per appointment
(`POST /appointments/{id}/check-in-token`, returns the token plus the
patient-facing URL built server-side from `ALLOWED_ORIGINS`); tokens are
signed with `AGENDA_PUBLIC_SECRET_KEY`, hard-required in production
(`SECRET_KEY` fallback is dev-only, #538);
`GET .../check-in-qr` renders the same URL as PNG. Patients consume it
unauthenticated at the agenda-owned `/p/check-in/<token>` page via
`POST /public/check-in/{token}` (per-IP + per-token limits,
`note="kiosk-checkin"`), through the canonical status machine.
The token carries a `source` claim (ADR 0037): `counter` (staff mint
default) auto-submits on scan; `reminder` (mailed links, minted by the
notification sweep with a clinic-day TTL) requires a press, so
mail-scanner pre-fetches check nobody in; missing/unknown fails safe
to `reminder`. Check-in is accepted only inside the start_time window
(two hours before start until one hour after end).

## Clinic write lock

Agenda write services take `agenda.locks.lock_clinic(db, clinic_id)`
before creating, updating or assigning a cabinet. Online booking may acquire
the same lock before its scheduling checks. PostgreSQL releases it when the
caller commits or rolls back.

## Dependencies

`manifest.depends = ["patients", "catalog", "odontogram"]`.

**Planned-work contract (#309/#337).** Booking against treatment-plan
items is a two-way product dependency, but ``treatment_plan`` already
declares ``agenda`` and the manifest graph must stay acyclic — so this
module NEVER imports treatment_plan. It owns the
``PlannedWorkProvider`` protocol + registry in ``planned_work.py``;
``treatment_plan`` registers its implementation from ``on_activate``
(``agenda_provider.py``). Since #337 the ``appointment_treatments``
table and its ``AppointmentTreatment`` model are treatment_plan-owned
too (the planned-item FK is NOT NULL — it was always the plan's visit
bridge): the provider installs ``Appointment.treatments`` via backref,
serves the full eager-load options, creates the link rows at booking,
and hands agenda the clinic-scoped row for the visit-note editor.
Agenda touches the rows only duck-typed. The FK allowlist in
``tests/test_module_fk_isolation.py`` is empty.

## Permissions

`agenda.appointments.{read,write}`, `agenda.cabinets.{read,write}`.

## Tools exposed

Agent tools in `tools.py` (wrap `AppointmentService`, no logic duplicated).
Write tools use `ctx.supervisor_id` (the human in the loop) for audit columns.
Appointment times in tool results are in the clinic timezone (`get_clinic_tz`), the same as the REST API (#161, #1104).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `get_day_overview` | READ | `AppointmentService.list_appointments` | `agenda.appointments.read` |
| `get_appointment` | READ | `AppointmentService.get_appointment` | `agenda.appointments.read` |
| `list_cabinets` | READ | `CabinetService.list_cabinets` | `agenda.cabinets.read` |
| `list_professionals` | READ | `kanban_service._fetch_professionals` | `agenda.appointments.read` |
| `book_appointment` | WRITE | `AppointmentService.create_appointment` | `agenda.appointments.write` |
| `reschedule_appointment` | WRITE | `AppointmentService.update_appointment` | `agenda.appointments.write` |
| `update_appointment_status` | WRITE | `AppointmentService.transition` | `agenda.appointments.write` |
| `cancel_appointment` | DESTRUCTIVE | `AppointmentService.cancel_appointment` | `agenda.appointments.write` |

`update_appointment_status` excludes `cancelled` (that's `cancel_appointment`,
DESTRUCTIVE). Invalid transitions return the allowed next states from
`VALID_TRANSITIONS` so the agent can self-correct instead of retry-looping.

`find_free_slots` is intentionally **not** here — free-slot computation belongs to
`schedules`, which will register its own tool. Agenda does not cross that boundary.

## Appointment editor

Keep the saved duration as a selectable option when it falls outside the
presets. Editing other fields omits both timestamps from the update. A
duration-only edit uses the saved start instant to compute the new end.

## Frontend slots exposed

- `appointment.completed.followup` — rendered by `AppointmentQuickActions.vue`
  after a successful transition to `completed`. Sibling modules
  (e.g. `recalls`) register components that prompt the receptionist
  for a follow-up action. Modal stays hidden when no registrations
  exist. Slot ctx: `{ appointment }`.

## Events emitted

- `appointment.scheduled` — new appointment; `created_by` is the user who booked it (or accepted the online request, or ran the import). Optional `recall_id` is forwarded only on creation for subscribers to validate.
  `send_patient_notification=false` opts out of patient confirmation without suppressing the event
- `appointment.updated` — generic update
- `appointment.status_changed` — published alongside specific status events; payload carries `from_status`/`to_status`/`changed_at`/`changed_by`
- `appointment.cabinet_changed` — cabinet (re)assignment, payload includes `from_cabinet_id`/`to_cabinet_id` (nullable)
- `agenda.visit_note_updated` — visit-level note (reuses `AppointmentTreatment.notes`)
- `agenda.day_sheet_printed` — a daily sheet PDF was generated; payload `clinic_id`, `user_id`, `date`, `professional_ids`, `fields`, `appointment_count` (no patient data). Optional sheet blocks come from `day_sheet_registry` providers registered in other modules' `on_activate` (agenda cannot import them).

## Events consumed

None.

## Lifecycle

- `removable=False`. Most modules depend on appointments.

## Gotchas

- **An appointment ends strictly after it starts** (#1242).
  `create_appointment` / `update_appointment` raise `InvalidTimeRangeError`
  (a `ValueError`, so the router answers 400) when `end_time <= start_time`.
  An update that sends one time is checked against the stored other one;
  an update that sends neither skips the check, so rows stored before it
  can still be edited. `book_appointment` / `reschedule_appointment` return
  `{"error": "invalid_time_range"}`. There is no DB CHECK constraint.

- **Saving syncs the treatment links, never re-creates them** (#1017): a
  link row holds the visit note and completed flag. Only newly added items
  go through booking validation, unless the patient changed.

- **Datetime semantics (issue #161).** Naive `start_time`/`end_time`
  entering the module (payloads, filters) are **clinic-local wall-clock**
  (`clinics.timezone`); aware values are instants. Storage is UTC; API
  responses serialize both fields **with the clinic offset** via
  `router._localize` (audit timestamps stay UTC). Helpers in `tz.py` —
  don't hand-roll conversions, and never compare naive vs stored values.
  **Frontend:** anything that shows an hour or buckets by day reads the
  clinic wall-clock via `parseWallClock()` / `clinicNow()` from
  `~~/app/utils/wallClock` (or slices the ISO string) — never
  `new Date(iso).getHours()`/`toLocaleTimeString()`, which re-render the
  instant in the *device's* timezone (mobile showed 13:00 for a 12:00
  appointment on a phone one hour ahead of the clinic). Instant math
  (sorting, overlap, "starts in N min", timers) keeps using `new Date`.
  The same goes the other way: a day window sent as a filter is the
  clinic day, as naive bounds (`toWallClockIso()` in `utils/date.ts`),
  and "today" is `clinicNow()`, not `new Date()` (#1899).

- **Schedules must NOT be a dependency.** The `schedules` module depends
  on agenda; the data flow is one-way. Never declare
  `depends: ["schedules"]` here. See `schedules/CLAUDE.md`.
- **Status transitions go through `AppointmentService.transition`** —
  it publishes both the specific status event and the generic
  `appointment.status_changed`.
- **Cabinet assignment uses `assign_cabinet`** — it publishes
  `appointment.cabinet_changed` with both old and new ids.
- **Inactive cabinets take no new appointments** (#1237). Create, update
  and `assign_cabinet` answer 400 for an inactive target; an appointment
  already in one keeps it on unrelated edits (the modal resends the
  cabinet). Frontend pickers go through `frontend/utils/activeCabinets.ts`.
  The only bypass is `create_appointment(..., historical_import=True)`,
  used by `migration_import` to replay history; live paths never pass it.
- **The service validates patient and professional.** `create_appointment`
  and `update_appointment` raise `PatientNotFoundError` (other clinic or
  archived) and `InvalidProfessionalError`; callers only map them. The same
  `historical_import=True` skips it.
- **Mobile free-slot computation is client-side** (#61). The composable
  `frontend/composables/useFreeSlots.ts` derives gaps from already-loaded
  appointments + the optional `schedules` availability payload. Do not
  add a backend free-slot endpoint without ADR — the data flow stays
  client-side and the schedules dependency stays optional.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`

## CHANGELOG

See `./CHANGELOG.md`.


### Week availability

The week header and mobile day summary show open schedules ranges for visible
professionals. Week requests are shared per professional while navigating the
same week; the single-professional week filter also uses those ranges for the
blocked overlay. Keep `schedules` optional: the agenda-owned HTTP composable
silently treats unavailable and forbidden responses as absent.
## Last visit

The latest completed appointment or non-deleted performed treatment with a non-null, non-future performed timestamp counts as a visit. Planned treatments, other appointment statuses, and clinical or administrative notes do not count. The patients service owns the shared event query; agenda uses it for the summary endpoint. Both sources are clinic-scoped.

## Professional visit days

Informative specialist visit-day marks live in `agenda_professional_visits` (`ag_0007`), managed by `ProfessionalVisitService` (`visit_service.py`) and exposed at `/api/v1/agenda/professional-visits` (`GET ?start&end[&professional_id]`, idempotent batch `PUT`, `DELETE /{id}`). Reuses `agenda.appointments.read` and `agenda.appointments.write` so reception/assistants can maintain them without touching `schedules`. Completely independent of `schedules` and availability; the frontend composable (`useProfessionalVisits.ts`) fails silent on `GET` errors so the calendar remains usable.
