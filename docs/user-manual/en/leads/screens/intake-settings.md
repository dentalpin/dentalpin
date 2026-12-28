---
module: leads
screen: intake-settings
route: /settings/integrations/leads
related_endpoints:
  - GET /api/v1/leads/settings
  - PATCH /api/v1/leads/settings
  - POST /api/v1/leads/settings/intake-key/rotate
  - PATCH /api/v1/leads/settings/intake-key
related_permissions:
  - leads.settings.read
  - leads.settings.write
related_paths:
  - backend/app/modules/leads/router.py
  - backend/app/modules/leads/frontend/components/settings/LeadsIntakeSettingsPage.vue
last_verified_commit: 5e89d9b3
screenshots:
  - leads/leads-intake-settings.png
---

# Web form settings

![Web form settings](../../../../screenshots/leads/leads-intake-settings.png)

Page at **Settings → Integrations → Website form** (*Formulario web*) — administrators only.
Everything the clinic website form needs lives here: how many enquiries are
accepted per day and the key that authorises the form.

## Daily limit

The **daily limit** is the maximum number of enquiries accepted in one day for
this clinic.

- **`0` means no limit** — the form always accepts.
- The value must be between `0` and `5000`. Saving an out-of-range number is
  rejected by the server.
- **Lowering the limit below the number already received today blocks the form
  immediately.** That is the emergency lever when the form is being flooded:
  set it to the current count and no further enquiry gets through. It deletes
  nothing and it does not reset anything.
- The limit is per clinic and it is stored with your clinic data, not in a
  server configuration file — you can change it in the middle of a campaign
  without anyone restarting anything.

## Today volume

Next to the limit you see the gauge: **"37 of 200 today"**. It counts every
enquiry that reached the intake endpoint today, including the ones that turned
into a contact in Patients to contact and the ones blocked by the limit itself — so after
a flood the number keeps growing even though the form is answering *too many
requests*. When the limit is reached a warning replaces it: intake is paused
until tomorrow.

With the limit at `0` the count is shown on its own, with no denominator.

The counter is reset by **the date changing**, and by nothing else: saving the
limit, rotating the key or disabling it deliberately leave today count alone.

## Intake key

The intake key is the password the website form sends on every enquiry. It is
what makes the endpoint refuse everyone else.

- The full key is shown **once**, when you generate or rotate it. Copy it then —
  afterwards you only ever see its prefix (for example `lk_AbC12xYz`), whether
  it is active, and when it was last used.
- **Generate / rotate** mints a new key (or replaces the current one). The old
  key stops working the instant you rotate.
- **Disable** (the active toggle) is the kill switch: the key stays in the
  system but every enquiry is refused until you enable it again.
- With no key configured, intake is closed — the form is refused.

### Rotate or disable?

- **Rotate** when the key has leaked or been shared: legitimate enquiries keep
  working with the new key, and the leaked one is dead.
- **Disable** when you want intake to stop completely for a while.

> **Paste the new key into your website before you close this page.** The form
> fails until the site sends the new key — that is why rotation is an
> administrator action and not something the front desk can do by accident.

## Phone assistants, chats and other senders

The key is not tied to the website. A phone assistant, a chat or a call centre
you trust can use the same intake URL and the same key to leave an enquiry —
typically a caller who wants to be called back. It follows the same rule as the
form: somebody new becomes a card in **Leads**, an existing patient becomes a
call-back in **Patients to contact**.

Three optional fields exist for them:

- `email` can be left out. A caller is not asked for one.
- `source` says where the enquiry came from: `web`, `phone`, `chat` or `other`.
  The card shows it as a label (**Phone**, **Chat**, **Other channel**) and the
  call-back note opens with it instead of "Web form".
- `external_ref` is the sender's own reference for the enquiry (up to 64
  letters, digits and `. _ : -`). If the sender has to send the same enquiry
  again, the same reference makes sure no second card is created. The answer is
  the same either way. Use a different, non-guessable reference for each
  enquiry, and never a name, a phone number or other personal data.

Before you hand the key to a provider:

- **It is the same key as the website's.** Rotating it stops both until each has
  the new one. Give it only to providers you have a data-processing agreement
  with, and over a secure channel. The provider must call the intake over HTTPS
  only and keep the key as a secret, out of its logs. Rotate it if it leaks and
  when you stop working with the provider.
- The clinic remains responsible for telling the caller who collects their data
  and why. The provider does it on your behalf before sending anything;
  DentalPin shows no notice of its own on this path.
- **Leads are never deleted on their own**, discarded ones included. Agree who
  reviews them and how long they are kept.
- Every enquiry counts towards the daily limit above, whoever sends it. The
  server also accepts at most 5 enquiries per minute per key and 30 per hour
  from one network address, which a provider serving several clinics on the
  same installation shares.
- If the clinic uses automatic recall reminders, a call from an existing
  patient creates a contact like any other, and that can send the patient the
  automatic reminder message. Review or switch off those reminders before you
  start; a phone number shared by a family can match several patients.

## Intake URL and example

The page shows the full intake URL. It is built from **the API address of your
installation** (the same one the app itself talks to), not from the app URL:
when the API is served on its own host or port — as in a local development
setup (`http://localhost:8000`) — that is the host your website must call.
Posting to the app URL instead answers with a login redirect, not with
`{"received": true}`. In a deployment where one web server (Caddy) fronts both
the app and the API, the two are the same origin and the URL is simply
`https://your-clinic.example.com/api/v1/leads/public/intake`.

**Copy** next to the URL copies it straight to the clipboard, and **Copy** above
the example below copies the whole request — paste it into a terminal (or hand
it to your web developer) and replace the placeholder key with the real one:

```bash
curl -X POST https://your-clinic.example.com/api/v1/leads/public/intake \
  -H "Content-Type: application/json" \
  -H "X-Lead-Key: lk_xxxxxxxxxxxxxxxx" \
  -d '{
        "full_name": "Marta Ruiz",
        "phone": "+34 600 111 222",
        "email": "marta@example.com",
        "motive": "Presupuesto de ortodoncia",
        "description": "Viene de Instagram.",
        "availability_days": ["tue", "thu"],
        "availability_slot": "afternoon"
      }'
```

A correct submission always answers the same thing:

```json
{ "data": { "received": true }, "message": null }
```

Notes for whoever builds the form:

- The response never says whether the person was already a patient. It is the
  same answer for everyone, on purpose.
- `description` and `email` are optional; the other fields are required.
- Availability is optional and **structured**: send the days you offer in
  `availability_days` using the codes `mon tue wed thu fri sat sun`, and
  optionally `availability_slot` as `morning`, `afternoon` or `evening`. The
  front desk sees them as a week strip. Any order is fine — the server stores
  them Monday-first and drops duplicates — but this is the one field that is not
  free text: a sentence typed here is rejected.
- Keep the hidden `website` field in the form and leave it empty: it is a trap
  for bots, and a filled one is accepted silently and thrown away.
- The recommended integration is a **server-side** POST from your website or
  hosting platform. A browser `fetch()` straight from the clinic site also
  needs that site origin allowed in the server CORS configuration. Be aware of
  what a browser-side form means for the key: it sits in the page source, so
  anyone can read it and post to your intake as if they were your form. Nothing
  breaks — requests still arrive — but the key is no longer a secret, and the
  rate limits plus the daily limit become your only protection. Prefer
  server-side, and set the daily limit to a number you would be happy to see
  arrive in a day.
- Remember the routing rule when you write the confirmation message on your
  site: an enquiry whose phone or email already belongs to a patient does not
  create a lead, it adds a contact in **Patients to contact**. Do not promise "we created
  your enquiry" to someone who is already a patient.