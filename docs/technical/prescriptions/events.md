# prescriptions — events

| Event | When | Payload keys |
|---|---|---|
| `prescription.issued` | draft issued | `prescription_id`, `clinic_id`, `patient_id`, `user_id` |
| `prescription.cancelled` | issued/draft cancelled | `prescription_id`, `clinic_id`, `patient_id`, `user_id` |

`user_id` is the acting user: the issuer (the prescriber, `ctx.user_id`
on `POST …/issue`) or whoever cancelled (`ctx.user_id` on
`POST …/cancel`; `null` only for a service caller without a user).
activity_journal takes it as the actor and patient_timeline as the
entry's `created_by` (#1750).

Consumed by `patient_timeline` (added to its handler map) and
`activity_journal` (subscribed, transactional `db=db` publishers).
