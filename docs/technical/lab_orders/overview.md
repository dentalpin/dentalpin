---
module: lab_orders
last_verified_commit: c84c3c08
---

# lab_orders — overview

`lab_orders` records work sent to an external dental laboratory for a patient and tracks it through `sent`, `in_progress`, `ready`, `received`, or `cancelled`.

## Data model

`lab_orders` stores the clinic, patient, laboratory contact, work type, optional prosthodontic details, status, dates, notes, and creator.

## Dates

- `sent_date` is set on create and is not patchable.
- `expected_date` and `received_date` cannot be earlier than `sent_date` (422). Create checks `expected_date` in the schema; `PATCH` checks the dates it carries against the stored `sent_date`.
- `received_date` is stamped with the clinic's calendar date on the transition into `received` (unless the payload sets it) and cleared on any transition out of `received` (unless the payload sets it) — #1398.
- Any status can still move to any other, including out of `received` / `cancelled`; whether those are final is an open product decision.

## Dependencies

`manifest.depends = ["patients", "contacts"]`. Both cross-module foreign keys are declared in the migration graph as `depends_on` entries for the corresponding migration tips.

## Tenancy

Every read, create/update validation, enrichment query, and agent tool is scoped by the caller's `clinic_id`. Orders are never hard-deleted — cancellation is a status change.

## Frontend

The module provides two pages:

- `/lab-orders/new` — form for creating a lab work order.
- `/lab-orders` — status-tracking list with inline status changes. Each row has a **Details** button that opens a read-only modal with every stored field (#1428); there is no edit form and no printable lab sheet.
