---
module: agenda
screen: list
route: /appointments
related_endpoints:
  - DELETE /api/v1/agenda/appointments/{appointment_id}
  - DELETE /api/v1/agenda/cabinets/{cabinet_id}
  - DELETE /api/v1/agenda/professional-visits/{visit_id}
  - GET /api/v1/agenda/appointments
  - GET /api/v1/agenda/professional-appointment-days
  - GET /api/v1/agenda/professional-visits
  - GET /api/v1/schedules/availability
  - GET /api/v1/agenda/appointments/{appointment_id}
  - GET /api/v1/agenda/appointments/{appointment_id}/cabinet-history
  - GET /api/v1/agenda/appointments/{appointment_id}/check-in-qr
  - GET /api/v1/agenda/appointments/{appointment_id}/transitions
  - GET /api/v1/agenda/cabinets
  - GET /api/v1/agenda/kanban/day
  - PATCH /api/v1/agenda/appointment-treatments/{appointment_treatment_id}
  - PATCH /api/v1/agenda/appointments/{appointment_id}/cabinet
  - POST /api/v1/agenda/appointments
  - POST /api/v1/agenda/appointments/{appointment_id}/check-in-token
  - POST /api/v1/agenda/appointments/{appointment_id}/transitions
  - POST /api/v1/agenda/cabinets
  - POST /api/v1/agenda/public/check-in/{token}
  - PUT /api/v1/agenda/appointments/{appointment_id}
  - PUT /api/v1/agenda/cabinets/{cabinet_id}
  - PUT /api/v1/agenda/professional-visits
related_permissions:
  - agenda.appointments.read
  - schedules.availability.read
  - agenda.appointments.write
  - agenda.cabinets.read
  - agenda.cabinets.write
related_paths:
  - backend/app/modules/agenda/frontend/components/home/UnconfirmedPanel.vue
  - backend/app/modules/agenda/frontend/components/clinical/AgendaDateJump.vue
  - backend/app/modules/agenda/frontend/pages/appointments/index.vue
  - backend/app/modules/agenda/frontend/pages/p/check-in/[token].vue
  - backend/app/modules/agenda/router.py
last_verified_commit: c3c9593e
---

# Appointments

The clinic's operational calendar. Browse the week or the day,
create appointments by dragging on free slots, move them between
professionals and rooms, and walk them through their workflow
(scheduled → confirmed → in-room → completed → billed).

When you open the patient file from an appointment, the performed-treatment confirmation can suggest the professional from that visit.

**Go to a date.** Click the date in the header (week, day, kanban, or the mobile date bar) to open a calendar with shortcuts — *In 2 weeks*, *In 1 month*, *In 3 months*, *In 6 months*, counted from today — and a month grid starting on Monday. A dot marks days that already have appointments (for the professionals currently shown). Picking a day opens that date in the view you are in; the week view shows the week that contains it.

## At a glance

- **Four views** — weekly, daily, and kanban on desktop; a simplified
  one-day mobile view on small screens. The view selector lives in
  the header, except on mobile where only the daily view exists and
  the big page title is hidden so appointments appear higher. On
  phones, the sticky header stacks a single-line date bar with a
  visible **Today** button, a full-width 7-day strip (filled circle
  for the selected day, ring for today, small dot on days with
  appointments), and a compact resource picker button (**Professionals**
  and **Cabinets** in a bottom sheet) paired with **Find slot**
  (searches up to 60 days ahead for the next gap matching 15/30/45/60
  min and highlights it for one-tap booking). Appointment cards show
  patient name, treatment, and duration while hiding redundant
  professional/cabinet rows and default *scheduled* chips; tapping an
  appointment opens a quick-actions sheet (**Call**, status changes,
  **Move**, **Cancel** with confirmation, **Open**). With the Manual
  WhatsApp module active it also shows **Send by WhatsApp**, which
  queues a tray draft that only opens in WhatsApp when the patient's
  consent is recorded.
  Short gaps (< 30 min) render as thin tappable rows, today shows a
  live red current-time line with one-time auto-scroll, and horizontal
  swipes change day.
  Clicking any day header in the weekly view jumps straight to that
  day in the daily view.
- **15-minute scale, hover guide, and "now" line** — every 15-minute
  row is labelled in the time gutter (`10:00` prominent, `:15`/`:30`/`:45`
  muted) with distinct hour, half-hour, and quarter dividers. Hovering
  an empty row highlights it and shows its exact time in the gutter. A
  red current-time line tracks today's clinic time every minute.
- **Zoom control** — use the **− / +** buttons in the calendar toolbar
  (or `Ctrl`/`Cmd` + mouse wheel over the grid) to switch between four
  slot heights (`18`, `28`, `40`, `56` px). The preference is saved per
  browser.
- **Readable overlaps & adaptive card density** — overlapping
  appointments keep a minimum width; when more overlap than fit in a
  column, the extra ones collapse into a **+K** pill whose popover lists
  and opens each hidden visit. Short or narrow cards show start time and
  surname; taller/wider cards show full details.
- **Appointment hover preview** — hovering an appointment card for
  ~300 ms in the weekly or daily view opens a read-only floating card
  with patient name and phone, time range and duration, professional,
  cabinet, status, linked treatments or reason, and a truncated preview
  of any appointment notes (loaded lazily on hover when permitted). The
  preview hides while dragging, resizing, or scrolling, and is disabled
  on touch devices so tapping opens the appointment directly.
- **Cabinet and professional filters** — chips above the calendar.
  Appointments with no room assigned are **always** visible so the
  front desk can drag them onto the right room. In the daily view,
  deselecting a professional hides their column too; clearing every
  selection shows all columns again.
- **Specialist visit days** — click **Visit days** in the agenda toolbar
  (requires `agenda.appointments.write`, granted to reception and assistants)
  to pick a professional and tap multiple days on the monthly mini-calendar
  in one go, with optional hours and note. A filled dot shows a marked visit.
  A short bar under the date shows that a professional has appointments that
  day. Both use the professional's color, including for the selected
  professional. A `+N` means more marks are available. Hover over the date to
  see the professionals and their appointment counts. Marked days stand out as solid
  colored pills in the weekly day headers, the daily column headers, and the
  mobile week strip and day summary. Visit days are purely informative and
  do not block or open booking slots.
- **Professional availability** — week headers and the mobile day summary
  show the available professionals and their working intervals. When the week
  is filtered to one professional, unavailable times are shaded. This needs
  schedules and the `schedules.availability.read` permission.
- **Calendar hours** — the weekly and daily views show the clinic's
  opening hours. An appointment booked outside them adds rows, so the
  calendar starts at its hour or ends after it; with schedules, those
  extra hours are shaded as closed.
- **Inactive rooms** — a room deactivated in Settings → Cabinets is
  not offered in the appointment form and gets no filter chip, unless
  an appointment in the loaded range still sits in it. Booking into,
  or moving an appointment into, an inactive room is refused; an
  appointment already in it can still be opened, edited and moved out.
- **Drag, resize, and across-day moves** — drag a card to a different
  hour or professional to move it; drag the lower edge to change its
  duration. If it overlaps with another appointment for the same
  professional or room a warning toast appears, but the operation is
  still saved.
- **Backend conflicts** — if the server rejects a placement (HTTP 409)
  the calendar refreshes and shows an error toast; the appointment
  snaps back to its previous slot.
- **Daily kanban** — appointments group by status (scheduled,
  confirmed, in-room…). Lets the clinical team see at a glance what
  is coming next.

![Synthetic example of weekly availability](../../../../screenshots/agenda/availability-week.png)

## Create an appointment

When you open the agenda with **Book appointment** from the Patients to contact,
saving for the same patient links the appointment to the selected recall.

> Requires `agenda.appointments.write`.

1. On the weekly or daily view, click or drag on a free slot. On
   kanban or mobile, tap **New appointment** or the floating button.
2. Pick the patient, reason, and duration. The professional and the
   room are pre-selected based on the slot you opened the modal from.
3. **Save**. The `appointment.scheduled` event is published so
   sibling modules (like notifications) can send the confirmation.

### Linking treatments from a plan

Once a patient is selected, the modal offers the pending treatments
from their treatment plans, so the visit is booked against real
planned work instead of a free-text reason.

- Plans in **draft**, **awaiting acceptance** and **accepted** all
  offer their treatments. A treatment already done, or one from a
  completed or closed plan, is not offered.
- Picking treatments sets the duration to the sum of their catalog
  durations (rounded to the nearest option). You can still change it.
- Treatments coming from a plan whose quote the patient has not
  accepted yet carry a **Quote awaiting acceptance** badge (hourglass
  icon), in both the picker and the selected list. Booking them is
  allowed on purpose — clinics routinely schedule the first visit
  while the patient is still deciding — the badge is there so
  reception knows it is booking ahead of the acceptance.
- The treatment can only be marked as **performed** once the quote is
  accepted and the plan is active; that is where the money is booked.
- If the patient has no plan with pending treatments, the selector
  explains so instead of showing an empty picker.
- A treatment paid in several instalments or sessions (for example a
  monthly fee with 12 instalments) shows the amount of its **next pending
  instalment** with the label *Next instalment: 3 of 12*, and the total
  of the treatment in small print. Treatments done in stages with
  different amounts read *Next session: 2 of 3* and the stage name. The
  label is the next pending one at the moment you mark the work as
  performed: marking completes a single instalment, and two future
  visits for the same treatment do not reserve one instalment each. The
  prompt shown when you finish the visit names the instalment it will
  mark.
- Picking a different patient clears the treatments chosen for the
  previous one, since they belong to that patient. Removing the
  patient and picking the same one again keeps them.

## Edit an appointment

Open the appointment from the calendar. When its saved duration falls
outside the presets, it appears as an option such as **75 min (current)**.
Changing the patient preserves the scheduled times. Choose a different
duration to change the end time.

## Move or resize

> Requires `agenda.appointments.write`.

1. Drag the card to a different time, day, or professional to move it.
   The start snaps to the 15-minute grid; the appointment keeps its
   length (a 20-minute visit stays 20 minutes).
2. Drag the lower edge to change the duration.
3. If the new position overlaps another appointment with the same
   professional or room you'll see a yellow warning, but the change is
   saved. If the backend rejects it (HTTP 409 for a stricter
   collision), the view refreshes and the card returns to its
   original slot.

## Advance the status

> Requires `agenda.appointments.write`.

1. Open the appointment by clicking on it.
2. In the **Quick actions** panel pick the next available transition:
   *Confirm*, *In-room*, *Complete*, *Cancel*.
3. When transitioning to **completed** a follow-up modal appears with
   actions contributed by sibling modules (e.g. *Schedule recall*).
   The modal stays hidden when no module contributes to it.

## QR check-in

> Requires `agenda.appointments.write` to mint; scanning needs no account.

1. On a scheduled or confirmed appointment, open **Quick actions** and
   choose **Check-in QR**. A dialog shows the code (valid 15 minutes)
   plus a copyable check-in link.
2. The patient scans it with their phone camera and lands on a public
   page that checks them in — no login. Re-scanning the same code
   simply confirms the current status.
3. The transition flows through the normal status machine, so the
   calendar, timeline, and reminders all update as usual.

## Permissions

| What you see / can do | Permission |
|-----------------------|------------|
| View the calendar, open appointments, see room history | `agenda.appointments.read` |
| Create, move, resize, cancel, transition | `agenda.appointments.write` |
| See clinic rooms (filter chips) | `agenda.cabinets.read` |
| Edit a visit's clinical note | `clinical_notes.notes.write` |

## Troubleshooting

- **"New appointment" button is missing.** Your role lacks
  `agenda.appointments.write`.
- **No professionals show up in the filter.** No clinic members with
  an active clinical role exist yet. Create or activate professionals
  under *Settings → Users*.
- **A moved appointment snaps back.** The backend rejected the change
  with HTTP 409 (typically because the professional or room already
  has another appointment in that slot). Check the error toast and
  try a different time.
- **The calendar only runs 08:00–21:00.** The `schedules` module is
  not installed or has no schedule configured; the agenda falls back
  to its default window.

## Confirm appointments from Home

Home looks up to seven days ahead for the next clinic opening. If the schedule is unavailable or no opening is found, the panel shows tomorrow. The icons indicate a phone number, usable email and manual WhatsApp with consent.

Select rows or **Select all**, choose an action and click **Apply**. Email enters immediate delivery. WhatsApp prepares drafts for manual sending. The patient channel uses the same priority and fallback as automatic reminders. Options depend on permissions and connected channels. **Mark as confirmed** changes appointment status without sending a message. **Confirm** still works on a single row.

The notice counts prepared or confirmed visits and lists reasons for skipping others. Skipped visits stay selected. A prepared message does not guarantee delivery. Repeating the action for the same appointment time will not create a second reminder.
