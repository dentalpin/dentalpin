# payment_gateways — CHANGELOG

## Unreleased

- fix(#2013): Restore budget UUIDs on confirmation and record captured funds even if the quote has since closed.

- fix(#1781): `PaymentRequestService.cancel()` now invokes `GatewayAdapter.cancel_payment()` (skipping on provider-originated cancellation webhooks) so open links/QRs are closed at the provider instead of remaining payable. Late captures arriving after a non-succeeded terminal state are logged, exposed on `PaymentRequestResponse.late_confirmation`, and queryable via `GET /requests?needs_reconciliation=true` (without creating a `Payment`, per ADR 0029).

- fix(#1824): a GDPR erasure now blanks the patient's email and phone in the stored checkout payload of their payment requests (Razorpay `prefill`), and the erasure coverage lists a `payment_gateways` row. They used to stay and `GET /requests/{id}` returned them.

- fix(#1005): a `payment_failed` webhook event flagged `attempt_retryable` (new `GatewayWebhookEvent` field) records the attempt's error and keeps the request open instead of marking it `failed`, so the capture of a successful retry on the same provider reference is booked.

- fix(#1132): `GatewayRefundService.complete()` on a request already `failed` raises `GatewayError` and leaves it `failed` (with a warning log), instead of an uncaught `RefundTransitionError` that provider webhooks answered with 500.

- fix(#989): payment request and gateway refund amounts accept at most two decimals (422 otherwise). A sub-cent request was stored rounded while its allocations kept the raw value, so the captured payment could never be recorded.

- fix(#768): every `SELECT … FOR UPDATE` in this module now re-reads the locked row (`populate_existing`). A locking select on a row already in the session returned the cached instance with its pre-lock values. A guard test now enforces this across the tree.

- feat(#439/#445): `POST /payments/gateway-info/batch` — the same
  `get_for_payment` lookup as `GET /payments/{id}/gateway-info`, batched
  for a page of the payments list (up to 100 ids per call) instead of
  one round trip per gateway-collected row.
- fix(#470 review): `PaymentRequestService.confirm()` now books
  `payment_date` on the clinic's own calendar date — converting
  `confirmation.captured_at` into the clinic's timezone before calling
  `.date()`, instead of the capture instant's raw UTC date (a capture
  just after midnight local time was landing on the previous day).
- Initial implementation (#263, PR 1 of #365): provider-neutral gateway
  adapter contract (`GatewayAdapter` Protocol + typed request/result
  dataclasses) and process-wide registry, mirroring
  `notifications`/ADR 0016. `PaymentRequest` (pre-payment async
  lifecycle) and `GatewayRefundRequest` (async refund lifecycle) with
  explicit, validated state machines — every transition (including
  no-ops on already-terminal states) goes through
  `constants.validate_payment_request_transition`/
  `validate_refund_transition`.
- `PaymentRequestService.confirm()` atomically creates the core
  `payments.Payment` (via `payments.workflow.record_payment`) and
  marks the request `succeeded`, in one DB transaction. Idempotent:
  duplicate webhook delivery is a no-op, backed by a unique index on
  `(provider_key, provider_payment_reference)` as a defense-in-depth
  backstop against the service-layer check being bypassed.
- `GatewayRefundService` mirrors this for refunds — a core
  `payments.Refund` is created only from `complete()`, never inline,
  even when a provider resolves a refund synchronously.
- Endpoints under `/api/v1/payment_gateways/` reuse `payments.record.*`
  permissions rather than declaring new ones (see router.py).
- Migrations: `pg_0001` (own Alembic branch, chained off `pay_0004`).
- Tests: registry (register/unregister/idempotent re-register,
  razorpay's `on_activate()`), `PaymentRequest` create/confirm/
  fail/expire/cancel (incl. idempotency, amount-mismatch rejection,
  adapter-failure persistence, illegal-transition rejection),
  `GatewayRefundRequest` request/complete (incl. duplicate-completion
  idempotency, synchronous-provider fast path, cap enforcement,
  permission gating) — all against a `FakeAdapter`, no network.
