---
module: recalls
screen: list
route: /recalls
related_endpoints:
  - DELETE /api/v1/recalls/{recall_id}
  - GET /api/v1/recalls
  - GET /api/v1/recalls/export.csv
  - GET /api/v1/recalls/patients/{patient_id}
  - GET /api/v1/recalls/settings
  - GET /api/v1/recalls/stats/dashboard
  - GET /api/v1/recalls/suggestions/next
  - GET /api/v1/recalls/{recall_id}
  - GET /api/v1/recalls/{recall_id}/attempts
  - PATCH /api/v1/recalls/{recall_id}
  - POST /api/v1/recalls
  - POST /api/v1/recalls/{recall_id}/attempts
  - POST /api/v1/recalls/{recall_id}/cancel
  - POST /api/v1/recalls/{recall_id}/done
  - POST /api/v1/recalls/{recall_id}/link-appointment
  - POST /api/v1/recalls/{recall_id}/snooze
  - PUT /api/v1/recalls/settings
related_permissions:
  - recalls.read
  - recalls.write
  - recalls.delete
related_paths:
  - backend/app/modules/recalls/frontend/pages/recalls/index.vue
  - backend/app/modules/recalls/router.py
last_verified_commit: f2621ecd
---

# Call list

Monthly queue of patients to contact. Each row is a recall — who to
call, why, when it's due, and what state it's in. Designed for the
front desk to work top-down: press **Call**, log the attempt, and
move the recall to its next state.

## At a glance

- **To call** is the default view. It includes *Pending* and *No answer*.
  A scheduled recall returns here when its deadline passes without a
  linked appointment. Select *Declined* under **Status** to review refusals. Select *All*
  to see every status.
- **Month** defaults to the current month. Choose **All months** to
  clear the filter. **Show overdue** ignores the selected month and
  displays **All months** and lists overdue calls. Turn it off
  to restore the previous month selection.
- **Due this week** counts calls due Monday through Sunday in the
  clinic’s time zone. With no exact date, a recall counts in the week
  containing day 1 of its target month, even if Monday falls in the
  previous month.
- **Overdue** counts calls still due from earlier months and exact dates already past in the current month. With
  **Show overdue** on, it shows the total for the filtered list.
- **Scheduled this month** counts scheduled recalls for the current
  month. Overdue bookings without a link return to **To call** and
  count as contacts without conversion. **Conversion** divides scheduled or completed recalls by
  contacted recalls in the selected month. With all months or overdue
  selected, it uses the current month. Each recall counts once.
  A manual closure counts if there was an attempt or a linked appointment.
- Use **Reason**, **Status** and **Priority** to narrow the list.
  The URL stores the filters for sharing.
- **Automatic exclusions:** archived patients or patients with
  `do_not_contact = true` are kept out of the active queue; their
  recalls land in the **Needs review** bucket.
- **CSV export** — header button. Exports the rows the list shows:
  the same filters, including the patient when the list was opened
  from a patient's file. The *professional* column holds the
  assigned professional's name; reason, priority and status are in
  your interface language, as on screen. The file opens in Excel with
  accents intact.
- **Pages of 50** — under the list, *Showing X–Y of N* gives the
  filtered total and a pager moves between pages. Changing a filter or
  the month goes back to page 1; acting on a row re-reads the page you
  are on, so a recall that left the filter does not hide the next one.

## Work a recall

> Requires `recalls.write`.

1. Click **Call** to open the device's phone app. Use **No answer** to
   log that outcome in one click.
2. In **Log attempt**, choose the channel and outcome. You can record
   **Scheduled** before or after creating the appointment. The row
   shows the date and outcome of the last attempt.
3. Click **Book appointment** to open the agenda with the patient and
   recall selected. Saving displays **Appointment linked**. If you already logged the
   booking, use the *Scheduled* filter to find it.
4. When you book directly in the agenda, automatic linking requires
   exactly one eligible unlinked recall, including a scheduled one.
   The appointment may have a different reason. Completing it marks
   the recall *Done*. Cancelling it returns
   it to *Pending* in **To call**.

## Read past attempts

> Requires `recalls.read`.

Once a recall has attempts, the row shows **Attempts (N)**. Click it
to open the log under the row: newest first, each with the date and
time (clinic time), who logged it, the channel, the outcome and the
note. Logging a new attempt from the row refreshes the open log.

## Snooze or close

> Requires `recalls.write`.

1. Use the **⋮** row menu for ad-hoc actions:
   - **Snooze N months** — pushes `due_month` and keeps the recall
     pending. Publishes `recall.snoozed`. A snooze note is added under
     the row as `<clinic's date> (<your name>): snoozed +Nmo · <note>`.
   - **Done** — marks the recall as completed. Publishes
     `recall.completed`.
   - **Cancel** — drops the recall from the active queue. Publishes
     `recall.cancelled`.

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View list, counters, CSV | `recalls.read` |
| Call, snooze, complete, link an appointment | `recalls.write` |
| Edit settings (reason intervals, category map) | `recalls.write` |
| Delete a recall | `recalls.delete` (admin only by default) |

## Troubleshooting

- **Saving the recall settings fails with an interval error.** Each
  interval must be a whole number of months from 0 to 60; 0 means no
  recall is suggested for that reason.
- **A patient with an already-booked appointment is still pending.**
  Auto-link only fires when **exactly one** active recall matches. If
  two or more match, select the recall before creating the appointment.
- **A patient is missing from the queue.** Check whether the patient
  is archived or flagged *Do not contact* on their record — in either
  case the recall has moved to **Needs review** (status filter).
  Restoring an archived patient brings those recalls back to the queue.
- **Conversion shows “–”.** There are no contacted recalls in that
  month. Attempts without bookings or completions give **0%**.
