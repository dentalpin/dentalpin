# razorpay — CHANGELOG

## Unreleased

- fix(#1781): `RazorpayAdapter.cancel_payment()` now cancels open payment links (`client.cancel_payment_link`) and closes open QR codes (`client.close_qr_code`) at Razorpay when a payment request is cancelled. A late capture webhook on an already-cancelled/expired/failed request is now also recorded in Razorpay webhook health (`last_webhook_error`) alongside `payment_gateways`'s reconciliation surface.
- feat(i18n): Persian (`fa`) locale for the module's frontend layer.
- fix(#1909): the UPI QR / Checkout / payment-link chips in "Record payment" were disabled with an "Access denied" toast for every role but admin, because they read the admin-only settings. They now read `GET /razorpay/availability` (`payments.record.write`, answers only `available`).
- fix(#1005): a failed first attempt on a UPI or card order no longer marks the request failed. Checkout lets the customer retry on the same order, and that retry's payment is now booked instead of being left for manual reconciliation.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1132): a `refund.processed` webhook for a refund already marked failed answers 200 and is recorded in the webhook error health fields, instead of a 500 that Razorpay retried forever. The refund stays failed.

- fix(#608): the transaction modal and the payments-list badge showed the checkout rail the receptionist picked (always "Card" for Razorpay checkout) instead of the method the customer actually paid with. They now read the stored payment's method, so a NetBanking payment shows "Net banking".
- feat(i18n): Hindi (`hi`) locale for the module's frontend layer.

- feat(i18n): Telugu (`te`) locale for the module's frontend layer.
- fix(#482): the test/live mode is derived from the key prefix instead of
  being a separate field that could disagree with it. The selector is now a
  read-only badge, the API ignores a posted `mode`, and the settings response
  derives it too, so a row stored before the check existed stops claiming
  "live" next to a test key.

- fix(#474 review): `useGatewayInfoBatch` keeps the batching but drops
  its session-lifetime result cache — it served stale gateway info
  (e.g. a refund stuck on "processing") after in-app navigation. The
  `checkout.razorpay.com` CSP entries added to the core middleware are
  reverted: the list was incomplete (Checkout.js also frames
  `api.razorpay.com` and loads `cdn.razorpay.com`), so the gap is
  documented in `docs/technical/security-csp.md` instead.
- feat(#439/#445): India follow-ups — `useGatewayInfoBatch` batches
  the payments list's per-row gateway-info lookups into one call
  (chunked at 100 ids to match the endpoint's cap), `RazorpayPaymentBadge`/
  `RazorpayCollectPanel` consume it, and Arabic (`ar.json`) joins the
  module's locales (ten host locales total).
- fix(#470 review): `PUT /settings` validates the key prefix against
  the selected mode (`rzp_live_`/`rzp_test_`) on the merged effective
  settings, so a mode/key mismatch is rejected before it ever reaches
  the provider; the settings page repeats the same check client-side
  and disables Save while it fails.
- fix(#470 review): a webhook failure that hits after `confirm()` has
  already flushed a `Payment`/allocations now rolls back that partial
  confirmation before recording the error, instead of committing both
  together — a retry now always lands on clean state. The invalid-
  signature `401` path is unchanged.
- fix(#470 review): the `GatewayAdapter` Protocol no longer declares
  `verify_webhook_signature` — `RazorpayAdapter` never implemented it
  (the webhook route verifies via `RazorpaySettingsService.verify_signature`
  directly), so the unused contract method was dead weight on every
  future adapter.
- Initial implementation (#263, PR 1 of #365): `RazorpayAdapter`
  implementing `payment_gateways.adapters.GatewayAdapter`. UPI intent/
  checkout and cards via the Orders API (`payment_capture=1`), dynamic
  QR via the QR Codes API, and Payment Links — all through a thin
  `httpx` REST client (`client.py`, no SDK dependency, HTTP Basic Auth
  `key_id:key_secret`, same pattern as `whatsapp_kapso`/verifactu).
- Per-clinic settings (`GET`/`PUT /api/v1/razorpay/settings`): test/live
  mode, write-only `key_id`/`key_secret`/`webhook_secret` (Fernet-
  encrypted at rest, never echoed back — only `has_key_secret`/
  `has_webhook_secret`), active flag, and webhook health (last
  received/processed timestamp, last event type, last error).
- Signed public webhook (`POST /webhook/{clinic_id}`) — HMAC-SHA256
  verification against the clinic's own secret, payload parsing into
  neutral `payment_succeeded`/`payment_failed`/`payment_authorized`/
  `payment_expired`/`payment_cancelled`/`refund_completed`/
  `refund_failed`/unrecognized events, dispatched onto a row-locked
  `PaymentRequest`/`GatewayRefundRequest` in `payment_gateways`.
  Unknown clinics and unrecognized events are accept-and-ignore (200);
  a data-problem `GatewayError` is logged to webhook health and still
  answers 200; a transport/programmer error answers 500 so Razorpay
  retries.
- Frontend: `RazorpayMethodChips` registers three rails (UPI QR, Razorpay
  checkout, payment link) into the core modal's `payments.create.methods`
  slot (India-clinic-gated); on submit the modal hands its validated form
  to `RazorpayCollectPanel`, which opens the `PaymentRequest`, shows the
  QR / Checkout.js / link, polls, and emits `created` only once
  `payment_gateways` reports `succeeded`. Manual methods (incl. the
  IN-gated UPI/netbanking chips from #370) stay the core modal's own.
- Migrations: `rzp_0001` (own Alembic branch).
- Tests: amount/method mapping (pure), webhook signature verification
  and payload parsing (pure, all event types), settings isolation/
  secret-masking/permission gating, end-to-end webhook confirmation
  (exactly one `Payment` with `method="upi"`, duplicate-delivery
  idempotency, failed-path never creates a `Payment`, refund
  completion idempotency) — all against mocked/fixture data, no live
  Razorpay credentials or network access.

### Prerequisite changes landed alongside this module

- `payments.PAYMENT_METHODS`/`PaymentMethod` gained `upi`/`netbanking`
  (see `payments/CHANGELOG.md`).
- `payments` gained one new slot consumed by this module:
  `payments.create.methods` (gateway chips inside the modal opened by
  "New payment"/"Cobrar" on `/payments` and the patient Pagos tab, with a
  hand-off panel contract for the wait). The badge rides the
  `payments.list.row.meta` slot that PR #370 already added (small badge
  on gateway-collected payment rows). Neither slot renders anything
  when no provider module is installed, or for a non-India clinic. `BudgetPaymentsCard`'s own
  "Cobrar" (which opens the unrelated `BudgetCollectModal`) is
  untouched and out of scope for this PR.
