---
module: odontogram
last_verified_commit: 02474f65
---

# Odontogram — technical overview

> _Scaffolded stub — replace with proper documentation when this module is next touched._

Auto-discovered facts about the `odontogram` module. See the module's
own notes at `backend/app/modules/odontogram/CLAUDE.md` for context
the scaffold could not infer.

## Diagnosis and treatment plans

The edit modal sends a status only when it changes. After an explicit
change to `planned` succeeds in Diagnosis, the chart shows a translated
hint once per Nuxt app session. It makes no plan lookup. Recording a
walk-in visit and editing notes alone do not trigger this hint.

## API surface

- `DELETE /api/v1/odontogram/treatments/{treatment_id}`
- `GET /api/v1/odontogram/patients/{patient_id}/history`
- `GET /api/v1/odontogram/patients/{patient_id}/odontogram`
- `GET /api/v1/odontogram/patients/{patient_id}/odontogram/at`
- `GET /api/v1/odontogram/patients/{patient_id}/odontogram/timeline`
- `GET /api/v1/odontogram/patients/{patient_id}/teeth/{tooth_number}`
- `GET /api/v1/odontogram/patients/{patient_id}/teeth/{tooth_number}/full`
- `GET /api/v1/odontogram/patients/{patient_id}/teeth/{tooth_number}/history`
- `GET /api/v1/odontogram/patients/{patient_id}/treatments`
- `GET /api/v1/odontogram/treatments/{treatment_id}`
- `PATCH /api/v1/odontogram/patients/{patient_id}/teeth/bulk`
- `PATCH /api/v1/odontogram/patients/{patient_id}/teeth/{tooth_number}`
- `PATCH /api/v1/odontogram/treatments/{treatment_id}/perform`
- `POST /api/v1/odontogram/patients/{patient_id}/treatments`
- `PUT /api/v1/odontogram/patients/{patient_id}/teeth/{tooth_number}`
- `PUT /api/v1/odontogram/treatments/{treatment_id}`

## Frontend

_This module ships no Nuxt pages._

## Permissions

`read`, `write`, `treatments.read`, `treatments.write`

See [`./permissions.md`](./permissions.md) for the full role mapping.

## Events

- **Emits:** _(none)_
- **Subscribes:** _(none)_

module participates in the event bus).

## See also

- Module CLAUDE notes: `backend/app/modules/odontogram/CLAUDE.md`
- [Documentation portal contract](../../technical/documentation-portal.md)

## Whole-mouth and arch treatments

The strip passes the displayed label to the chart for delete confirmation.
Planning mode delegates removal to the plan list so the plan item and its
treatment are removed together. Deleting a performed treatment removes its
direct charge and preserves charges booked per plan session.
