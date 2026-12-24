---
module: whatsapp_evolution
last_verified_commit: 0000000
---

# whatsapp_evolution — permissions

Namespaced by the registry from the module's `get_permissions()`.

| Permission | Gates | Endpoints |
|------------|-------|-----------|
| `whatsapp_evolution.settings.read` | View connection state | `GET /api/v1/whatsapp_evolution/settings` |
| `whatsapp_evolution.settings.write` | Connect, disconnect, test | `POST /api/v1/whatsapp_evolution/connect`, `/disconnect`, `/test` |

`POST /api/v1/whatsapp_evolution/webhook/{token}` is public; the per-clinic
random token in the path authenticates it.

`manifest.role_permissions` grants `*` to **admin** only.
