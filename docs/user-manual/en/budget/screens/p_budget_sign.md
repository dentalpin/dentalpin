---
module: budget
screen: tablet_sign
route: /p/budget-sign
related_endpoints:
  - GET /api/v1/budget/public/tablet-sign/current
  - POST /api/v1/budget/public/tablet-sign/current/sign
related_permissions:
  - budget.accept_in_clinic
related_paths:
  - backend/app/modules/budget/frontend/pages/p/budget-sign/index.vue
  - backend/app/modules/budget/frontend/components/budget/BudgetTabletSignModal.vue
  - backend/app/modules/budget/public_router.py
  - backend/app/modules/budget/tablet_sign.py
last_verified_commit: 1eaf1b86
---

# Tablet quote signing

Public screen for a patient (or a legal guardian / representative for minors) to review and sign a quote with their finger on the reception tablet. **No staff session is used**: authentication relies on a single-use, 30-minute bearer token carried in the URL fragment (`#token`) and sent via the `Authorization: Bearer` header.

## What the patient sees

- Clinic name or letterhead logo, quote number, and validity date.
- Patient name and the signer's name and relationship (patient, legal guardian, or representative).
- Included treatments, tooth number (when set), installment breakdown for recurring items, discounts, and total.
- Acceptance statement and touch signature box (`SignatureCanvas`) with **Clear** and **Accept and sign** actions (disabled until a stroke is drawn).

No phone numbers, emails, internal notes, other quotes, or links back to the clinic app are shown.

## States

- **Loading**: fetches the quote payload using the fragment token.
- **Submission error**: on a transient error, displays an alert while preserving the drawn signature so the patient can retry.
- **Thank you**: confirms the quote is signed and asks the patient to return the tablet to reception.
- **Expired or used link**: informs the patient that the link is no longer available and to request a new one at reception.

> Note: this captures a simple electronic signature (drawn PNG, signer identity, timestamp, IP, user agent, and SHA-256 hash of the signed PDF); it does not provide qualified timestamping.
