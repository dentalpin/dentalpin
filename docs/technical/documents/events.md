---
module: documents
---

# documents — events

## Published

| Event | Payload | When |
|---|---|---|
| `document.consent_deleted` | `{clinic_id, document_id, patient_id, actor_id, occurred_at}` | `ConsentService.delete_consent` after invalidating links (transactional, `db=db`). `activity_journal` records the staff actor and UTC timestamp. |
| `document.generated` | `{document_id, clinic_id, patient_id, document_type, title, generated_by?, authored_by?}` | After successful PDF generation in `DocumentService.generate_pdf` or the original signature in `ConsentService.sign_consent` (transactional, `db=db`); revocation does not publish |

`activity_journal` picks up `document.generated` to create a
timeline entry documenting the document creation.

`generated_by` is the user who rendered the PDF (`ctx.user_id` on
`POST /documents/generate`, the supervising user for the copilot tool)
and is the journal's actor. `authored_by` is the document's author
(`created_by` on the row), which may be someone else; it is
deliberately not a journal actor key. A consent signed by the patient
on the public link carries no `generated_by`, so its journal row has no
actor (no staff user acted) (#1409). The payload carries no
`created_by`: the journal reads that key as the actor.

### Why publish

Even though the documents module owns the row, subscribers need to
react without importing documents models:

- **activity_journal** — adds a "Document generated" entry to the
  patient timeline with the document type and title.
- **notifications** (future) — could notify the patient that a
  prescription or certificate is ready.
- **billing** (future) — could link a generated prescription to a
  budget or invoice.

## Consumed

The module consumes **no events**. It does not subscribe to any
event bus topics.
