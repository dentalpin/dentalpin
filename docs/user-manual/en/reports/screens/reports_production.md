---
module: reports
screen: production_by_professional
route: /reports/payments/production-by-professional
related_endpoints:
  - GET /api/v1/reports/payments/production-by-professional
related_permissions:
  - reports.production.read
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/payments/production-by-professional.vue
last_verified_commit: eb40d31b
---

# Production by professional

Open **Reports → Payments → Production by professional**. The report is
available to users with the production read permission, granted to administrators by default.

![Production report with synthetic data](../../../../screenshots/reports/production-by-professional-en.png)

1. Pick **From** and **To**, then select **Run report**. Both dates are
   included in the clinic's time zone.
2. Select a professional, **All professionals**, or **Unassigned**.
3. Use **Sort by** to choose Date, Patient, or Amount, and the arrow to change
   the direction. Select **Run report** to apply and save the choice in the URL.
   CSV and print follow this order within each professional. The printout also
   shows the sort field and direction.
4. Review the entries, the subtotal for each professional, the treatment
   subtotals and the displayed period total. Each row represents a performed
   treatment or a completed session. Negative amounts are shown and included
   in the total.
5. Select **Export CSV** to download the filtered entries with the internal
   chart reference. The screen and print view display patient names.
   **Print** opens the browser dialog, which also lets you save a PDF.

The **Invoice** column shows the status of invoices linked to the treatment.
A dash indicates that no invoice link could be confirmed. Production uses the
amount booked for the work, including any discounts already applied. Refunds
and credit notes leave the production total unchanged.
