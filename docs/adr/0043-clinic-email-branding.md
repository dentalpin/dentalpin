# 0043 — Keep clinic email branding independent of online booking

- **Status:** accepted
- **Date:** 2026-12-13
- **Deciders:** DentalPin maintainers
- **Tags:** email, modules, tenancy
- last_verified_commit: 0000000

## Context

The core mailer serves several modules. Online booking owns its public page
and depends on notifications. Reading booking tables from notifications
would bypass the lifecycle of a removable module. A clinic can also run
the staff application on a private network.

## Decision

Store the optional identity in core, keyed by clinic. Let the notifications
settings screen copy a snapshot through the active booking module's
read-only capability. Only an explicit save changes outgoing mail. Resolve
the design at render time and attach the PNG to the HTML MIME alternative
by Content-ID.

## Consequences

### Good

- Booking can be absent, private or removed without breaking mail.
- The logo stays out of the membership payload and queued event context.
- A clinic can keep different designs for its public page and mail.

### Bad / accepted trade-offs

- A later booking change requires another explicit copy. Each branded
  message carries the image, so the mailer scales it down before storage.
- Mail clients can block images or override colours. The clinic name
  remains available as alternative text.

## Alternatives considered

- **A public logo URL** would require a public host and an external request.
- **A live booking dependency** would introduce a cycle and make a public
  page edit change mail without a separate decision.
- **Generic clinic settings** would send the encoded logo to every member
  loading clinic metadata.

## How to verify the rule still holds

Run the branding tests with synthetic clinic settings. They cover inactive
booking, isolation, default rendering and the related MIME parts.

## References

- [Runtime activation](0020-install-state-gates-runtime.md)
- [Module lifecycle](../technical/creating-modules.md#what-is-live-at-runtime)
- `backend/tests/test_email_branding.py`
- Issue #1597
