---
module: reports
screen: budgets
route: /reports/budgets
related_endpoints:
  - GET /api/v1/reports/budgets/by-professional
  - GET /api/v1/reports/budgets/by-status
  - GET /api/v1/reports/budgets/by-treatment
  - GET /api/v1/reports/budgets/summary
related_permissions:
  - reports.budgets.read
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/budgets.vue
  - backend/app/modules/reports/router.py
last_verified_commit: 5103972fc
---

# Budget reports

Budget dashboard. Measures **conversion** from draft to accepted,
average time in each state, and closure reasons. It is the
management view to spot bottlenecks in patient acceptance and to
understand which treatments convert best.

## At a glance

- **Summary** — totals per state in the range (`draft`, `sent`,
  `accepted`, `rejected`, `expired`, `cancelled`), monetary
  totals, and the acceptance rate: accepted / (accepted + rejected).
  Drafts and quotes still open, completed, expired or cancelled do not
  count; with no accepted or rejected quote the rate is 0%.
- **By status** — distribution across statuses for the selected
  range.
- **By professional** — acceptance rate (same formula as the summary
  card) and monetary volume per professional. Useful for internal benchmarking and
  coaching. A quote counts for the professional assigned to it (the
  same field the budget list's professional filter uses), not for
  whoever created it; quotes with no assigned professional share one
  *Unassigned* row.
- **By treatment** — which catalog items appear most often and
  which have the worst conversion. The total of each treatment is what
  the quotes charge for it, after the line discount and its share of
  the quote's global discount, so it adds up to the quotes' totals.

## Drill-downs

- Opened from a dashboard tile, the page starts on the dashboard's
  period (the range menu shows *Custom range*).
- Every bar or row links to the budget list
  ([/budgets](../../budget/screens/budgets.md)) filtered by status,
  professional, or closure reason.
- To audit a specific budget from here, open the drill-down and
  enter the detail.

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View the dashboard and breakdowns | `reports.budgets.read` |
| Open the budget list (drill-down) | `budget.read` |

## Troubleshooting

- **0% conversion.** No budgets in `accepted` for the range. Widen
  the range or check the acceptance pipeline.
- **Everything under *Unassigned* in *By professional*.** The
  quotes have no assigned professional. It is optional; assign a
  professional when creating/editing a budget to see them under
  that professional.
- **A card opens an empty list.** The drill-down combines range +
  status/professional, and that combination has no budgets. Drop a
  filter.
