# Patients module

Patient searches use `fold_contains` with `search_fold(text)` from `pat_0005`. Escape LIKE characters after folding. See [search behavior](../../../../docs/technical/patients/overview.md#text-search).

Secondary phone numbers are optional labelled demographic values; they are not emergency contacts. The list search matches them on digits like `phone` (`secondary_phone_match` in `service.py`). Telephony falls back to them when no main phone matches the caller; WhatsApp / SMS replies match `phone` only, because they are filed on the record unattended and a secondary number may be a relative's or a workplace.

Patient identity: name, contact, demographics, status. Foundational
module — most other modules depend on it. Soft-deleted via `status`,
never hard-deleted.

Both demographics selects fill the form grid column, including when national_id_type is unset. The change leaves the field values and update payload unchanged.

## Public API

Routes mounted at `/api/v1/patients/`.

- `GET    /patients`        — list (paginated); `patients.read`
- `POST   /patients/search` — same list filters and pagination, IDs in the request body; `patients.read`
- `GET    /patients/{id}`   — detail; `patients.read`
- `POST   /patients`        — create; `patients.write`
- `POST   /patients/import.csv` — CSV import (dry-run default, `dry_run=false`
  commits; validation reuses `PatientCreate`; creates with
  `send_welcome=False`, so no welcome is queued); `patients.write`
- `POST   /patients/{id}/restore` — restore a soft-archived patient (no-op
  when active); `patients.write`
- `PUT    /patients/{id}`   — update; `patients.write`
- `DELETE /patients/{id}`   — soft-archive (status → archived); `patients.write`

## Dependencies

`manifest.depends = []`. Foundational. **Other modules may declare
`depends: ["patients"]`** — keeping this module stable matters for the
whole system.

## Permissions

`patients.read`, `patients.write` (declared relative; registry
namespaces them).

## Tools exposed

Agent tools in `tools.py` (wrap `PatientService`, no logic duplicated).

| Tool | Category | Wraps | Permission |
|---|---|---|---|
| `search_patients` | READ | `PatientService.list_patients` | `patients.read` |
| `get_patient` | READ | `PatientService.get_patient` | `patients.read` |
| `create_patient` | WRITE | `PatientService.create_patient` | `patients.write` |
| `update_patient` | WRITE | `PatientService.update_patient` | `patients.write` |

`update_patient` covers contact data only (phone, email) — identity
fields stay manual. CSV import is HTTP-only (no agent tool — the LLM
must never emit 1,000 PII rows as an argument).

## Events emitted

| Event | When | Payload keys |
|---|---|---|
| `patient.created` | `PatientService.create` succeeds | `patient_id`, `clinic_id`, `created_by` (acting user, null from imports and patient-driven paths), `send_welcome` (optional boolean) |
| `patient.updated` | `PatientService.update_patient` flushes a change inside the update transaction | `patient_id`, `clinic_id`, `changes` |
| `patient.archived` | `PatientService.archive` (soft-delete) | `patient_id`, `clinic_id`, `user_id` (acting user, nullable) |
| `patient.restored` | `PatientService.restore` (status → active) | `patient_id`, `clinic_id` |

See `service.py:113`, `service.py:131`, `service.py:142`.

## Events consumed

None.

## Lifecycle

- `installable=True`, `auto_install=True`, `removable=False` —
  removing patients would orphan most of the system.

## Gotchas

- **Soft delete only.** `DELETE /patients/{id}` flips `status` to
  archived; the row stays. Do not add a hard-delete endpoint.
- **Multi-tenancy.** Every query MUST filter `Patient.clinic_id`.
  This includes future agent tools.
- **No cross-module FKs into patients without `depends: ["patients"]`**
  in the consuming module's manifest.
- **`do_not_contact` flag** — operational opt-out used by recalls and
  any future outreach module. Sibling modules MUST filter
  `Patient.do_not_contact == False` in addition to the
  `Patient.status != "archived"` filter when building call/outreach
  lists. Exception: the treatment plan pipeline, also an internal work
  list, keeps them with a badge and no contact actions.
- **Patient-detail slots** — three stable contracts exposed by this
  module so siblings can plug into the patient file without imports:
  - `patient.summary.cards` — entries in the Resumen grid. Ctx
    `{ patient }`. Order convention: 10 plan, 20 next appointment,
    30 balance, 40 diagnoses, 50 medical history, 60 quick actions.
  - `patient.header.alerts` — clinical chips inside
    ``PatientStickyHeader``. Ctx `{ patient }`. Owner: ``patients_clinical``.
  - `patient.summary.actions` — module-contributed action buttons
    (recalls "Set recall", etc.). Rendered in both the sticky header
    and the Quick-Actions card. Ctx `{ patient }`. Kept under its
    legacy name so existing registrations keep working.
  - `patient.detail.administracion.payments` — owned by ``payments``,
    drives the Cobros sub-mode in the Administración tab.
  - `patient.detail.sidebar` — deprecated, kept registered for
    community modules. Renders as a section at the bottom of Resumen.
  - `patient.diagnosis.view` — optional replacement view for the
    *Diagnosis* mode of `ClinicalTab`. Ctx `{ patientId, readonly? }`.
    When an entry resolves, `ClinicalTab` renders it instead of
    `DiagnosisModeContainer` and passes `:patient-id` and `:readonly`.
    With zero matching entries `ClinicalTab` renders the classic
    `DiagnosisModeContainer` unchanged.
  - `patient.diagnosis.subtabs` — optional sub-tabs rendered inside
    the *Diagnosis* mode of `ClinicalTab`, alongside the implicit
    "Odontograma" tab. Ctx `{ patientId, readonly? }`. Order
    convention: 10 odontogram (implicit), 20 periodontogram. With
    zero registered entries `DiagnosisModeContainer.vue` falls back
    to the bare `<DiagnosisMode>` render — uninstalling every
    optional consumer restores the pre-slot UI verbatim.

## Related ADRs

- `docs/adr/0001-modular-plugin-architecture.md`
- `docs/adr/0003-event-bus-over-direct-imports.md`
- `docs/adr/0005-relative-permissions.md`

## CHANGELOG

See `./CHANGELOG.md`.

For optional patient-detail tabs, register a `patient.detail.tabs` entry
with a `labelKey` and permission. The host passes `{ patientId }` to the
registered component.

## Last visit

The latest completed appointment or non-deleted performed treatment with a non-null, non-future performed timestamp counts as a visit. Planned treatments, other appointment statuses, and clinical or administrative notes do not count. The patients service owns the shared event query; agenda uses it for the summary endpoint. Both sources are clinic-scoped.

## Draft billing data (#1627)

Billing address overrides replace the entire patient address. Use the same `addressPayload` rule for saving and for hiding patient address placeholders, including the default country exception. Name, tax ID and email still fall back independently.
