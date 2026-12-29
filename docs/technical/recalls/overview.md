---
module: recalls
last_verified_commit: 0000000
---

# Recalls — technical overview

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Auto-discovered facts about the `recalls` module. See the module's
own notes at `backend/app/modules/recalls/CLAUDE.md` for context
the scaffold could not infer.

## API surface

- `DELETE /api/v1/recalls/{recall_id}`
- `GET /api/v1/recalls`
- `GET /api/v1/recalls/export.csv`
- `GET /api/v1/recalls/patients/{patient_id}`
- `GET /api/v1/recalls/settings`
- `GET /api/v1/recalls/stats/dashboard`
- `GET /api/v1/recalls/suggestions/next`
- `GET /api/v1/recalls/{recall_id}`
- `GET /api/v1/recalls/{recall_id}/attempts`
- `PATCH /api/v1/recalls/{recall_id}`
- `POST /api/v1/recalls`
- `POST /api/v1/recalls/{recall_id}/attempts`
- `POST /api/v1/recalls/{recall_id}/cancel`
- `POST /api/v1/recalls/{recall_id}/done`
- `POST /api/v1/recalls/{recall_id}/link-appointment`
- `POST /api/v1/recalls/{recall_id}/snooze`
- `PUT /api/v1/recalls/settings`

The list and CSV accept `status=to_call` for pending, unanswered and overdue
unlinked scheduled recalls. `overdue=true` ignores the month filter. The exact
date must have passed, or the target month must have ended for month-only rows.
Overdue unlinked bookings count as contacts without conversion.
The list returns the latest attempt timestamp and outcome with each row.

The dashboard counts contacts due in the clinic week using exact dates only.
`RecallService._conditions` builds the clinic/patient/status/date predicates for
the list, export and four card counters (`due_this_week`, `due_this_month`,
`overdue`, additive `due_next_month`). `due_from` and `due_to` are inclusive
exact-date bounds; either bound ignores `month` and excludes month-only rows.
`exclude_closed=false` is backward compatible; true hides done/cancelled only
when no specific status is supplied. Patient links select all months and states,
`closed=1`, and scope the archived/do-not-contact opt-ins to that patient. Its optional `month` selects the conversion
cohort. Scheduled and completed recalls are divided by contacted recalls.
Completed rows need an attempt or a linked appointment. An empty denominator
returns `null`.

## Frontend

- `backend/app/modules/recalls/frontend/pages/recalls/index.vue` → `/recalls`

## Permissions

`read`, `write`, `delete`

See [`./permissions.md`](./permissions.md) for the full role mapping.

## Events

- **Emits:** _(none)_
- **Subscribes:** `appointment.cancelled`, `appointment.completed`, `appointment.no_show`, `appointment.scheduled`, `patient.archived`, `patient.restored`, `treatment_plan.treatment_completed`

See [`./events.md`](./events.md) for the per-event detail (when the
module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/recalls/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)
