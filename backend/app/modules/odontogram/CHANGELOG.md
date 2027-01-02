# Changelog — odontogram module

## Unreleased

- fix(#1363): include the catalog pricing strategy in `odontogram.treatment.performed` so consumables can distinguish per-tooth crowns from a bridge.
- fix(#1840): `DELETE /treatments/{id}` (`TreatmentService.delete`) refuses treatments linked via `budget_item_id` (409) and wraps the soft-delete + transactional `odontogram.treatment.deleted` event in a savepoint so downstream plan, budget, invoice and session-earned guards roll back cleanly on 409. Adds `check_links` (default `True`) for internal plan-item cleanup.
- feat(#1818): include the optional batch identifier in the treatment correction event for calls from reports.

- feat(#1818): change the professional of a performed treatment via `PATCH /treatments/{id}/performer` and the edit modal. Only admin gets `odontogram.treatments.reassign_performer` by default. Dentist now has five explicit grants (`read`, `write`, `treatments.read`, `treatments.write`, `treatments.price_override`) instead of `odontogram.*`. The transactional event updates standalone production and patient history.

- fix(#1818): the "Change professional" panel in the treatment detail starts empty ("Select professional") when the recorded performer is not a professional, instead of showing a raw user id, and saving requires choosing one. When the recorded performer is a professional they stay pre-selected.

- fix(#1951): `PUT /treatments/{id}` publishes `odontogram.treatment.surfaces_changed` (transactional) when the surfaces of a planned treatment change, so treatment_plan can follow the new price or refuse the edit on a locked plan.
- feat(#1778): `PATCH /treatments/{id}/perform` (and `useTreatments.performTreatment`) accept an optional `price` override gated on `odontogram.treatments.price_override`, matching the #1813 standalone recording flow.
- feat(#1778): `OdontogramChart` gets a `unified` mode. It creates nothing: it emits `unifiedApply` (catalog item or type, tooth, surfaces) and `unifiedSelect` (pill clicked) and lets the parent decide. `odontogram` knows nothing about `treatment_plan`.
- fix(#1804): `PerformedTreatmentFields` now sends `status: 'planned'` to `/treatments/price-preview` instead of forwarding the UI-only `'existing'` status, preventing 422 errors when loading the price preview.
- feat(#1804): confirm the professional and total price after selecting a performed treatment’s teeth or scope. The catalog preview uses the same pricing as creation. The recording request is atomic and retries use the same treatment ID. Reception is never defaulted; today's active appointment is suggested when unambiguous; a manually chosen professional is remembered in memory for the same patient visit only; Enter confirms when valid and Esc cancels; amount override requires `odontogram.treatments.price_override`.

- feat: the treatment bar shows **Price per instalment** next to the number of instalments (full mouth, arch and tooth) for users with `odontogram.treatments.price_override`; it is prefilled with the catalog price and an invalid amount blocks adding the line.
- fix: bridge pillar defaults followed FDI number order, so a lower bridge
  33-43 offered 31 as pillar and 41/42 as pónticos. They now follow the arch
  order (`sortTeethByArch` / `arch_span_ends`). The tooth hover card is also
  kept closed while the bridge confirmation dialog is open.
- fix(#1707): occlusal mesial (M) and distal (D) surfaces were horizontally
  inverted across every quadrant. The Q1 base geometry in `ToothSVGPaths.ts`
  placed M on the left and D on the right, so right-quadrant teeth (11–18,
  41–48, 51–55, 81–85) showed M away from the midline and left-quadrant teeth
  mirrored it to the right. Swapped M/D in `buildOcclusalSurfaces` and the
  four occlusal `surfaceCenters` definitions (plus `SurfaceSelectorPopup`'s
  `labelAnchors` fallbacks and comment) so clickable sectors, surface labels,
  and rendered fills/dots all face the midline consistently in both
  `SurfaceSelectorPopup` and `ToothDualView`. Frontend only; no data
  migration required.
- fix(#1723): deterministic paint order for occlusal surface overlays in `ToothDualView` via pure helper `sortOcclusalOverlays` (`occlusalOverlayOrder.ts`). A planned restoration stays underneath an existing fill on the same surface, including an amalgam it will replace, with the P marker still visible. Existing/performed fills sort by clinical time (`performed_at || recorded_at`), preferring restorations over pathology at the same clinical time, then by `created_at` and `id`; `outline` (sealant) and `dot` (incipient caries, pigmentation) markers always render above solid fills. Prevents occlusal surface colors from flipping between creation (`push`) and reload (`recorded_at DESC`). Frontend only.
- fix(#1712): Diagnosis tab, "Registered conditions" card: whole-mouth and whole-arch conditions (no teeth) were counted in the header badge but never listed, so the expanded card looked empty. `ConditionsList` now renders them in its "General conditions" block (the arch is appended for arch-scoped ones). Frontend only.
- feat(#1698): `TreatmentBar` and `OdontogramChart` offer a "Number of instalments" (`2–120`) field when adding items to a treatment plan, only for catalog items flagged `is_recurring` ("Allows instalments") and prefilled to 12: in the plan banner for tooth-level items, and inside the confirmation picker (full mouth) or the arch picker for global items, so the field never appears twice. Frontend only.
- feat(#1626): whole-mouth / arch chips (`GlobalTreatmentsStrip`) are interactive buttons that open a popover showing the treatment name, status badge (Planned / Performed), date (`performed_at || recorded_at`), `performed_by_name` when present, and a destructive Delete button when the user has `odontogram.treatments.write` outside read-only, history and planning modes. Deleting reuses `OdontogramChart`'s confirmation modal and `deleteTreatment` flow, naming the treatment and distinguishing charges removed on deletion from retained plan session charges. Performed global chips now render a check icon and solid green style (light & dark mode) to distinguish them clearly from striped planned chips. Frontend only: no backend change.

- feat(#1629): show a compact **Performed by** selector (`PerformedBySelect`) next to the **Record as performed** switch in `TreatmentBar` while the switch is on, defaulting to the logged-in user when they are a clinical professional (otherwise empty) and resetting when switched off. `OdontogramChart` keeps the choice (`v-model:performed-by`) and forwards it through `createPerformedTreatment` and `createGlobalTreatment` to `PATCH …/perform`. Also fixes `OdontogramChart`'s hover preview reading `recordPerformed` instead of `isRecordingPerformed` in planning mode. Frontend only.

- feat(#1658): Show a one-time hint about quoting a treatment after changing its status to Planned in Diagnosis.

- feat(#1606): choose who performed a treatment ("Performed by"). `performed_by` (optional UUID) on `PATCH /treatments/{id}/perform`, `POST /patients/{id}/treatments` and `PUT /treatments/{id}`; it must be an active professional of the clinic, otherwise 422. Default: the current user. New nullable `treatments.performed_recorded_by` (migration `odo_0003`) keeps the recorder; responses add `recorded_by` / `recorded_by_name` (name only when different). `odontogram.treatment.performed` keeps `performed_by` as the chosen performer and adds `recorded_by`.

- feat(#1612): walk-in visits. The odontogram's `TreatmentBar` (diagnosis and full modes) has a **Registrar como realizado** switch, shown to users with `odontogram.treatments.write`, that records a tooth, multi-tooth or whole-mouth/arch treatment as performed today without a treatment plan. It creates the treatment `planned` and calls `PATCH …/perform`, so `odontogram.treatment.performed` carries the catalog price and payments books the pending charge (a create sent straight as `performed` is charted history and books nothing). While it is on, the bar offers the "Boca completa" tab. A toast confirms it and, with `payments.record.read` and the payments module active, offers "Ir a cobrar" (route to the patient's Administration > Payments tab; no payments import). Frontend only: no backend, event or permission change.
- fix(#1555): `TreatmentBar` refetches `/catalog/odontogram-treatments` on every mount. It fetched only while the session-wide `treatmentCatalog:initialized` flag was false, so catalog changes made in Settings > Catalog never reached it until a full reload.
- refactor(#1329): dates, times and amounts in the frontend pass the UI language through `intlLocale()`, so a language can pin its calendar and digits; no change for any shipped language.
- fix(#1233): the treatment edit modal resyncs status, surfaces and notes on every opening, so a cancelled edit no longer reappears when the same treatment is opened again.
- fix(#1162): the Diagnoses card on the patient summary shows each pending treatment's tooth numbers and surfaces. It read `tooth_number` / `surfaces` off the treatment, but the list endpoint returns them on each `teeth[]` member, so every row showed only the treatment name.
- fix(#1065): the History tab maps `performed` to `existing`, as the Diagnosis chart does.
- fix(#1034): `TreatmentService.restore_planned`, for treatment_plan's reactivation.
- fix(#1014): `treatment.performed` carries `price_snapshot` as `unit_price`. It was multiplied by the tooth count although the snapshot already covers every tooth, so a 3-crown treatment booked three times its price as earned.

- Audit authenticated views of odontograms and treatment history. (#903).

- fix(#910): the history timeline groups changes by the clinic's calendar day, and `GET …/odontogram/at` returns the chart as it stood at the end of that day on the clinic's clock. Both used the UTC day, so evening work in a UTC-6 clinic was listed under the next day and missing from its own day's chart.

- fix(#896): `odontogram.treatment.deleted` and `odontogram.treatment.status_changed` are published transactionally, so payments can un-book a treatment that is deleted or set back from performed. The deleted payload now carries `old_status`.
- fix(#897): `TreatmentService.perform` takes `refuse_if_performed` (default `True`). The #891 guard also blocked treatment_plan from finalizing an item whose treatment had already been marked performed.
- fix(#891): `PATCH /treatments/{id}/perform` returns 409 for a treatment that is already performed, and locks the row so two concurrent requests can't both perform it. A second perform published `performed` again: it booked the full price on top of the sessions that had already booked it, overwrote who performed it and when, and added a second timeline entry.
- fix: picking a date on the clinical History tab now redraws the chart as it was on that date. `HistoryMode` kept the selected date in its own state, and the chart below it loaded today's treatments, so every date showed the current chart, including treatments added later. `OdontogramChart` takes an `atDate` prop, and `HistoryMode` passes the selected date.
- fix: the "Continue plan" dropdown on the diagnosis banner rendered empty.
  `DiagnosisCTA` bound the Nuxt UI v3 `options` / `option-attribute` /
  `value-attribute` props, which v4 ignores, so with two or more drafts the
  select had no items and no plan could be continued. It now uses `items`
  with `value-key` / `label-key`, and a host test scans the odontogram layer
  for the ignored props.
- fix(#723): the paginated list query now ends its `order_by` on the primary key. Rows that tied on the sort column (same date, name or timestamp) were cut from different orderings on each page, so some appeared twice and others on no page.

- fix: date-only fields (`YYYY-MM-DD`) are parsed as local midnight
  (`parseDateOnly`, host `utils/wallClock.ts`) instead of `new Date(s)`, which
  is UTC midnight and rendered every such date one day early in zones behind
  UTC — all of the Americas.
- fix: the chart showed at most 50 treatments per patient. `fetchTreatments`
  sent no `page_size`, so the list endpoint's default (50, newest first)
  applied and a long-standing patient's oldest rows — the initial charting —
  dropped off the teeth. It now walks every page at the endpoint's cap (100).
- fix(#701): `ToothInput.role` (20) and `TreatmentCreate.clinical_type`
  / `source_module` (30) are capped at their column lengths instead of
  500-ing on the INSERT.
- fix(#697): the diagnosis notes FAB's aria-label
  (`clinical.diagnosis.openNotes`) existed in no locale file, so screen
  readers got the hardcoded Spanish "Notas" in every language. Added to
  all 12 host locales as the action it performs ("Open notes" /
  "Abrir notas").

- chore(#557): slot/settings permission gates now reference PERMISSIONS constants (no behavior change).

- fix(#522): `TimelineSlider` compared the last history date against the UTC
  day, so the "Now" position could fail to merge with today's entry. Now uses
  `toISODate`.

- fix(#459): the "Add to plan" dropdown in `TreatmentBar` was built from
  `UDropdownMenuItem`/`Group`/`Separator`, which Nuxt UI does not ship, so
  its body could only ever resolve to nothing. Rebuilt on the supported
  `:items` API. The block is unreachable today — nothing passes
  `treatmentPlans` to the bar — so this changes no shipped screen; it stops
  the markup from being a trap for whoever wires the selector up.

- i18n(ar): chart grid pinned `dir="ltr"` so FDI tooth numbering stays
  left-to-right under a right-to-left document (Arabic).

- feat(i18n): the frontend layer's directional spacing, borders, text alignment and inset positioning now resolve against the document direction (physical→logical CSS utilities, Arabic RTL support).

- feat(#48): realistic per-category occlusal outlines (incisor / canine / premolar / molar) with cusp-aware silhouettes; surface fills clipped to the outline; distal (D) sector is a full quad; molar fissures shortened to the central O so they no longer read as a missing-tooth overlay.

- fix(#101): the module's frontend adopts the useApi error contract — 400/409/422 failures the UI used to swallow now toast the backend's message; calls whose surrounding code already presents the error pass `errorToast: false` (single toast), and hand-built error reads use the shared `errorMessage`/`errorDetail` helpers.

- fix(#101): treatment delete asks for confirmation (names the treatment and tooth); the edit modal stays open with the user's edits when a save fails, and surface edits are actually included in the update payload (they were silently dropped).

- feat: global treatments from unmapped catalog items are creatable —
  `TreatmentService._resolve_clinical_type` falls back to the
  server-internal type `"other"` for `global_mouth`/`global_arch` scopes
  when the catalog item has no odontogram mapping (mirrors the
  `"migrated"` precedent; still rejected as explicit API input; tooth
  scopes still require a mapping or explicit type). `TreatmentBar`'s
  "Boca completa" tab now groups items by clinical category with
  localized subheaders, shows prices in tooltips, and adds a name filter
  when the list exceeds 12 items; neutral `other` icon added.
- fix: `DiagnosesCard` translates clinical types via the real i18n
  namespace `odontogram.treatments.types` (it pointed at a
  `treatmentTypes` namespace that never existed, so every label fell
  back to the humanized raw key — "filling composite", "other").

- fix(#184): the layer type-checks clean under `nuxt typecheck`. Real bugs behind the errors: treatment colour dots read `TREATMENT_COLORS` (a `{light,dark}` config) as a hex string — they now go through `getTreatmentColor()`; the toast undo action used the v3 `click` key (v4: `onClick`), `UPopover :ui.width` is `content`; `TreatmentBar` emitted a possibly-undefined fallback status; touch drags on the timeline guard an empty `touches` list. Tooth-position lookups are typed by `ToothPosition` (1–8) instead of `|| MAP[1]` fallbacks.
- fix(#183): `TreatmentService.perform` publishes with `db=` so the payments earned ledger and the plan-item completion run in its transaction (ADR 0019).
- feat(events): `TreatmentService.perform` accepts `publish_price=False`
  to emit `odontogram.treatment.performed` with `unit_price: null` —
  the caller declares the revenue already attributed elsewhere
  (treatment_plan per-session billing). Default behaviour unchanged.

- style(lint): first ESLint pass over this module's frontend layer —
  module layers were outside the linter's base path until now, so
  CI had never checked them. Mostly auto-fixed formatting; see the
  PR for the handful of manual fixes.

- fix(frontend): render an error state with retry when the odontogram
  fetch fails, instead of falling through to a fabricated all-healthy
  32-tooth chart (audit S5, #95). Adds `odontogram.messages.loadError`.

- feat(ux): ``DiagnosisMode`` now publishes a ``treatmentsToothById`` map
  and an ``onTeethHover`` callback through the
  ``odontogram.diagnosis.sidebar`` slot ctx, so the clinical-notes
  sidebar can pulse the matching tooth on the chart when the user
  hovers/focuses a note. Reuses the existing ``hoveredTeeth`` →
  ``highlightedTeethProp`` plumbing on ``OdontogramChart``.
- feat(treatments): add ``crown_on_implant`` and
  ``provisional_crown_on_implant`` clinical types. Both render on the
  lateral view as a solid prosthetic fill on the crown path (same code
  path as ``bridge``) — the diagonal-stripes pattern used by regular
  ``crown`` looked too sparse / artificial for implant-supported
  restorations. The two new types appear in ``TreatmentPicker`` under
  the Restauradora category, and count as ``hasReplacementTreatment``
  so the underlying ``missing`` / ``extraction`` state stops fading
  the tooth.
- fix(ToothDualView): when a tooth carrying ``missing`` /
  ``extraction_indicated`` / ``extraction`` state receives a
  prosthetic replacement (implant, bridge, crown, pontic,
  bridge_abutment, overlay, inlay, unerupted), render the tooth at
  full opacity — the restoration supersedes the extracted state.
  Also suppress the dashed/solid X overlays (occlusal + lateral) on
  those teeth, so the X no longer paints over the implant/crown.
  Previously, SVG-level opacity (and the wrapper ``.transparent``
  0.4 dim) faded both the natural anatomy and every overlay, so a
  newly placed implant on an extracted tooth rendered almost
  invisible. Opacity now applies only to natural-anatomy paths and
  only when no replacement is present.
- fix(DiagnosisMode): hide treatments whose
  ``source_module === 'migration_import'`` from the Diagnóstico panel.
  Migrated patients arrived with their entire chart history (often
  decades of crowns, fillings and extractions) flooding the active
  diagnosis workflow. The artefacts remain visible on the odontogram
  via ``ToothRecord.general_condition``, and the historical record
  stays in the History tab + the auto-generated treatment plans.
- refactor(types): drop the ``as unknown as Record<string, unknown>`` cast in ``useTreatments`` now that ``useApi`` accepts ``object`` payloads.
- Added per-module `CLAUDE.md` for AI-agent context (2026-04-27).
- Issue #60: `DiagnosisMode.vue` exposes a right-rail
  `odontogram.diagnosis.sidebar` slot (with mobile slideover) and
  `ConditionsList.vue` exposes a per-treatment
  `odontogram.condition.actions` slot. The clinical_notes module fills
  both — odontogram itself does not depend on it.

## 0.3.0 — initial documented version

- Per-tooth state with surface granularity, JSONB-backed.
- Tooth treatment workflow with `added` / `status_changed` /
  `performed` / `deleted` events.
- Drives budget + treatment_plan sync via `odontogram.treatment.performed`.
