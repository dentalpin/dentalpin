---
module: agenda
last_verified_commit: 2fff8fb8
---

# Agenda — technical overview

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Auto-discovered facts about the `agenda` module. See the module's
own notes at `backend/app/modules/agenda/CLAUDE.md` for context
the scaffold could not infer.

## API surface

- `DELETE /api/v1/agenda/appointments/{appointment_id}`
- `DELETE /api/v1/agenda/cabinets/{cabinet_id}`
- `DELETE /api/v1/agenda/professional-visits/{visit_id}`
- `GET /api/v1/agenda/appointments`
- `GET /api/v1/agenda/appointments/{appointment_id}`
- `GET /api/v1/agenda/appointments/{appointment_id}/cabinet-history`
- `GET /api/v1/agenda/appointments/{appointment_id}/transitions`
- `GET /api/v1/agenda/cabinets`
- `GET /api/v1/agenda/kanban/day`
- `GET /api/v1/agenda/professional-visits`
- `GET /api/v1/agenda/professional-appointment-days`
- `PATCH /api/v1/agenda/appointment-treatments/{appointment_treatment_id}`
- `PATCH /api/v1/agenda/appointments/{appointment_id}/cabinet`
- `POST /api/v1/agenda/appointments`
- `POST /api/v1/agenda/appointments/{appointment_id}/transitions`
- `POST /api/v1/agenda/cabinets`
- `PUT /api/v1/agenda/appointments/{appointment_id}`
- `PUT /api/v1/agenda/cabinets/{cabinet_id}`
- `PUT /api/v1/agenda/professional-visits`

## Inactive cabinets

`Cabinet.is_active = false` keeps the row (and its appointment history)
but closes it to new work (#1237): creating an appointment into it,
moving one into it through `PUT /appointments/{id}` or assigning it via
`PATCH /appointments/{id}/cabinet` answers 400. An appointment already in
the cabinet keeps it on unrelated edits (`_resolve_cabinet` lets the
current cabinet through). The frontend hides inactive cabinets from the
appointment picker and the agenda resources, except while a loaded
appointment still sits in one (`frontend/utils/activeCabinets.ts`).
Deleting a cabinet with appointments answers 409; Settings → Cabinets
then tells the user to deactivate it instead.

## Concurrent writes

Appointment creation, updates and cabinet assignment take a PostgreSQL
transaction-scoped advisory lock per clinic. Other scheduling modules can
import `app.modules.agenda.locks.lock_clinic` and acquire it on the same
session before inspecting availability or writing. The lock serializes
cooperating writers and the existing overlap rules still apply.

## Frontend

- `backend/app/modules/agenda/frontend/pages/appointments/index.vue` → `/appointments`
- Slot `appointment.mobile.quick_actions` (ctx `{ appointment, patient }`)
  in the mobile quick-actions sheet. Agenda only renders the call link; it
  cannot read channel consent, so messaging actions such as manual
  WhatsApp are contributed by the modules that own that check.

The appointment editor keeps the stored elapsed duration, including values
outside the standard presets. Its partial update omits start and end times
when the schedule is untouched. Changing just the duration sends a new end time.

## Permissions

`appointments.read`, `appointments.write`, `cabinets.read`, `cabinets.write`

See [`./permissions.md`](./permissions.md) for the full role mapping.

## Events

- **Emits:** _(none)_
- **Subscribes:** _(none)_

module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/agenda/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)


## Weekly availability

The agenda frontend queries the optional schedules availability API once per
professional for the visible week. It reuses the result for the weekly header
and, when one professional is filtered, for the blocked overlay. The mobile
day summary uses the same weekly ranges. The clinic-only overlay remains in
the multi-professional week view. The optional HTTP integration returns no
availability on 403 or 404 without displaying an error.

## Patient calendar export (#1724)

`ics.build_patient_calendar` builds an email attachment and optional Google Calendar URL from the same title, clinic location and UTC interval. Only the authenticated staff export may read treatment, patient or professional details. Both use the same appointment UID and UTF-8 content-line writer.

PUBLISH and CANCEL share an opaque per-clinic organizer URI. The event has no invitees. Its `DESCRIPTION` contains only the clinic name, address and phone number. The revision is derived from the time between creation and the last update, in milliseconds for the first day and seconds thereafter, plus one for cancellation. Two edits within the same tick can share a revision. The staff endpoint retains its existing fields.

## Professional visit days

Informative specialist visit-day marks are stored in `agenda_professional_visits` (`(clinic_id, user_id, visit_date)` unique, optional `start_time`/`end_time`, optional `note` up to 200 chars). They are managed in batch from the agenda toolbar (`PUT /api/v1/agenda/professional-visits`) and rendered as high-contrast solid pills in week, day, and mobile views without depending on `schedules` or altering slot availability.

The monthly picker also loads `GET /api/v1/agenda/professional-appointment-days?start=YYYY-MM-DD&end=YYYY-MM-DD[&professional_id=…]` in parallel with the visit marks. The endpoint requires `agenda.appointments.read`. The inclusive range accepts up to 62 dates and returns HTTP 400 for a longer or reversed range. PostgreSQL groups non-cancelled appointments by professional and start date in the active clinic's time zone. Each row contains only `professional_id`, `date` and `count`.

The same endpoint feeds the dots of the agenda's "go to a date" panel (`AgendaDateJumpPanel.vue`): one request per displayed month grid (42 days, under the 62-date cap), filtered client-side to the professionals shown in the agenda; if it fails the panel simply shows no dots.

A filled dot denotes a marked visit and a bar denotes appointments. The cell shows up to four marks and a count of the remaining marks. Its tooltip includes all marks and appointment counts. If the appointment request fails, the picker shows a notice and the visit editor stays available.
