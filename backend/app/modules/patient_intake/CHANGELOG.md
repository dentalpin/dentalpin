# Patient intake changelog

## Unreleased

- Names typed in capitals on the form are shown and applied in name case at administrative review (`tidied_contact`), so they are not reported as a change against the stored, already tidied name. The signed answers are not modified.

- Preserve notification preferences until signed communication choices are applied at administrative review.

- Add immutable form versions, staging, scoped staff review and selective
  updates to patient and clinical records.
- Append verified consent changes with provenance and cancel affected pending
  messages transactionally.
- Configure retention and clean up unsigned and discarded staging records.
