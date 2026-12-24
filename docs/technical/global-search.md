# Global record search

One search box (home screen, plus a button and the `/` shortcut in the header) finds records across modules: patients, appointments, quotes, invoices and payments. Issue #1875.

It searches **records**, not commands: there is no command palette. `Cmd/Ctrl+K` stays with the copilot and the settings palette.

## Contract for modules

A module contributes results by overriding `BaseModule.get_search_providers()` (optional, default `[]`), like `get_tools()`:

```python
def get_search_providers(self) -> list:
    from . import search
    return search.get_search_providers()
```

```python
SearchProvider(
    key="invoices",                 # unique, also the i18n key search.groups.<key>
    label="Invoices",               # English fallback when the key is not translated
    permission="billing.read",      # the permission that gates the module's list route
    handler=_search,                # async (db, clinic_id, query, limit) -> list[SearchHit]
    order=40,
)
```

Rules for a provider:

- Filter by `clinic_id`, in the main table **and** in any joined table.
- Return identifying data only: names, document numbers, dates, amounts. **No clinical content** (notes, history, prescriptions, treatment names), no text snippets.
- Use `fold_contains` (`app.core.text_search`) so matching ignores case and accents.
- `SearchHit.to` is the frontend path that opens the record. It must not contain the text that was searched.
- Return at most `limit` hits (the endpoint asks for one more than it shows, to flag "more results").

Dependencies stay as declared: a provider may import the modules in its `manifest.depends` (the invoice provider uses `patients.search.name_match`).

## Endpoint

`POST /api/v1/search` with `{"q": "...", "group": "invoices"}` (`q`: 2 to 100 characters, at most 6 terms; `group` optional). Without `group` each type answers with 3 hits; with it only that type answers, with up to 20 ("show more" and the type filter).

- The text travels in the body, never in a URL, and is not logged. A failing provider is logged by key and error class only, because a database error message can echo the statement and the typed text. Responses carry `Cache-Control: no-store`.
- A provider runs only if the caller holds its `permission` (`has_permission_for`, clinic-scoped). Others are skipped silently, so people only find what they could already open.
- Each provider runs in a savepoint: one failure does not break the rest.
- Searching does not write to the patient access log (as with the lists); opening the record does, as usual.
- Result: `groups: [{key, label, hits[], has_more}]`, only groups with hits, at most 3 hits each (20 when `group` is given). `available` lists every type the caller may search, with or without hits, so the screen only offers filter buttons for what they can open.

## Frontend

`GlobalSearchBox` (`components/search/`) holds the input and the grouped results; `GlobalSearchModal` is the header button, the modal and the `/` shortcut (on the home page the shortcut focuses the inline box). One filter button per permitted type, a coloured strip with the type's icon (the same icons as the sidebar, so type never depends on colour alone; dark mode supported), and "Show more" that filters to that type. Debounce 250 ms, the previous request is aborted, up/down/Enter/Esc work, and nothing typed is kept in a URL or storage.

## Phase 1 and later

Phase 1 covers patients (name, phone, e-mail, national id), appointments (by patient name), quotes, invoices and payments. Candidates for later, each as a provider in its module: treatment plans, consents, sent messages, catalog. Clinical content stays out unless a separate decision adds it with its own permission and "type + patient + date" only.
