# Changelog — sistema_ts

## Unreleased — phase 2

- fix(#1972): "send now" during the scheduled job no longer sends the same invoice twice. Only one run per clinic works at a time (advisory lock on its own connection), and each document is claimed right before it is sent instead of twenty at once. The service refused the second copy, and that answer could overwrite the acceptance.
- fix(#1792): test and production no longer share a queue. The sync, the send, the opposition `variazione` and the year counts look only at documents of the environment in use, so a paid invoice accepted by the test service is filed again after the switch to production. Documents sent to the test service are marked in the submissions list and on the invoice, and retrying a document of the other environment answers 409; its Retry button is hidden (`can_retry`).
- fix(#1792): when the service refuses an `inserimento` only with S017, or a `rimborso` only with S023 (already present), the document counts as filed (`accepted_with_warnings`, message kept) instead of `rejected`. It happens when an earlier answer was lost, or for invoices filed in production with a `test` label by earlier versions. For an `inserimento` of an opposed patient a `variazione` follows, because the filed copy may carry the codice fiscale. An accepted document no longer shows the error of an earlier attempt. The submissions list and the invoice panel now show the messages of documents accepted with warnings.
- fix(#1792): a document left in `sending` by a restart goes back to the queue after ten minutes.
- fix(#1791): the request is built with the patient's current opposition, not the one copied when the document was queued. A document that was pending, rejected or failed when the patient opposed was sent with the codice fiscale. The sync also queues a `variazione` when the last accepted document of an invoice has another opposition than the patient has now, so documents already filed that way are corrected.

- fix(#1048): a rimborso carries its expense lines with positive amounts; the negative credit-note lines were filtered out and it went out empty.

- fix(#779): the settings year counts and the opposition date use the clinic's day, not the server's UTC day.
- fix(#768): every `SELECT … FOR UPDATE` in this module now re-reads the locked row (`populate_existing`). A locking select on a row already in the session returned the cached instance with its pre-lock values. A guard test now enforces this across the tree.

- fix(#743): emptying the username, owner's codice fiscale, regione/ASL/SSA codes or the sync-from date in the settings now clears it. The page sent `null`, and the router skipped every `null` as "not sent", so the old value came back. A save that would leave an enabled clinic without complete credentials now answers 400. Before, that was checked only when enabling.

- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).
- Nuxt layer: Settings → Billing pages "Sistema Tessera Sanitaria"
  (credentials, certificate upload, identity, year overview with the
  31 January deadline, `tipoSpesa` per catalog item) and "Sistema TS
  submissions" (states, protocollo, retry, send now); opposition card in
  the patient summary; submission panel on the invoice page; ten locales.
- Layer polish: dates through `fmtDate` (deadline, issue date, opposed
  since), opposition card gated by `useClinicCountry`, filter change
  resets the submissions list to page 1.

## 0.1.0 (2026-09-09) — phase 1

- Opposition and item-type endpoints answer 404 for a patient or catalog
  item of another clinic (ownership check before the write).
- `SISTEMA_TS_CA_BUNDLE` for the test service's private Sogei CA; a clear
  `TLS:` error instead of the raw SSL trace.

- Per-clinic Sistema TS credentials (basic auth + RSA-encrypted pincode
  with the SanitelCF certificate), test/prod environments.
- Worker: paid patient invoices → `inserimento`, credit notes →
  `rimborso`, voids → `cancellazione`, opposition changes → `variazione`;
  synchronous SOAP service, backoff, `protocollo` stored with the XML.
- Per-patient opposition table and API; `tipoSpesa` per catalog item.
- Year overview (deadline 31 January, unsent/accepted/rejected counts).
