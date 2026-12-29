# sistema_ts — module conventions

- **Scope rule first.** Only invoices to natural persons (no partita IVA in
  `billing_tax_id`) become Sistema TS documents; B2B invoices are `sdi_it`'s.
  Never widen either side (art. 10-bis DL 119/2018, ADRs 0025/0026).
- **No columns in other modules.** Opposition lives in
  `sistema_ts_patient_opposition`, `tipoSpesa` per item in
  `sistema_ts_item_types`; `patients.national_id` is read as the codice
  fiscale, never written.
- **Trigger is payment, found by scanning**, not by event handlers: the
  billing events are published before the request commits, so a handler on
  its own session cannot see the invoice. `services/documents.sync_clinic`
  runs every tick and is idempotent (one `inserimento` per invoice).
- **One run per clinic** (#1972): `process_clinic` commits between documents,
  so it holds a session-level advisory lock on a separate connection
  (`_clinic_lock`). Claim documents one at a time, right before the send.
- **Each environment has its own queue** (#1792): filter
  `SistemaTsDocument.environment` by `settings.environment` in every read
  that decides what to send. A test acceptance is not a filing.
- **"Already present" is a filing**: S017 on an `inserimento` and S023 on a
  `rimborso` mean the same `idSpesa` is there, so the row is accepted;
  otherwise its void, refund and opposition would never be sent.
- **A rimborso's `importo` is positive** (#1048): billing stores credit-note
  lines negative, the spec wants positive values in a refund too.
- **Opposition is honoured, never a skip**: the document still goes, with
  `flagOpposizione=1` and no `cfCittadino` (spec table 5). `build_request`
  reads the current opposition; when an accepted document has another one,
  the sync queues a `variazione` (#1791).
- **Encryption**: `pincode`, `cfCittadino`, `cfProprietario` are RSA/PKCS1v15
  with the vendored `certs/SanitelCF.cer` (or the clinic's replacement).
  Keep the kit's SoapUI samples as the reference for element order.
- Request/response XML are stored verbatim on the document row: that is
  the proof (`protocollo`) for ten years.
