---
module: treasury
screen: treasury
route: /treasury
last_verified_commit: 142a1da1
related_endpoints:
  - GET /api/v1/treasury/accounts
  - POST /api/v1/treasury/accounts
  - PATCH /api/v1/treasury/accounts/{account_id}
  - DELETE /api/v1/treasury/accounts/{account_id}
  - GET /api/v1/treasury/accounts/{account_id}/entries
  - POST /api/v1/treasury/transfers
  - POST /api/v1/treasury/accounts/{account_id}/corrections
related_permissions:
  - treasury.read
  - treasury.write
related_paths:
  - backend/app/modules/treasury/frontend/pages/treasury/index.vue
---

# Tesorería

En la entrada **Tesorería** de la barra lateral (solo admin). Cada
cuenta muestra su saldo derivado (apertura + movimientos con signo,
nunca almacenado), con formato en la moneda de la clínica. Las
operaciones fallidas muestran su error en lugar de cerrar el modal
en silencio.

## Qué puedes hacer

- **Crear** cuentas de efectivo o banco (nombres únicos por
  clínica), con saldo inicial opcional.
- **Transferir** entre cuentas — ambas patas comparten una operación
  y aparecen en ambos movimientos. Mientras se guarda un traspaso o
  una corrección, su botón muestra un indicador de carga e ignora más
  clics; tras un traspaso el formulario vuelve a quedar vacío.
- **Corregir** una cuenta con concepto obligatorio (auditoría, nunca
  ediciones silenciosas).
- **Desactivar** cuentas en desuso (reversible, desde la cabecera del
  extracto); las desactivadas salen de los desplegables de traspaso.
- El extracto muestra fecha e importe con signo en las salidas; los
  saldos negativos se ven en rojo (aviso, nunca bloqueo). Los
  importes aceptan coma decimal (`25,50`, también `1.234,50`); un
  punto o una coma delante de grupos de tres cifras separa miles
  (`1.250` y `1,250` son 1250) y los
  desplegables de traspaso solo listan cuentas activas. Corregir
  exige concepto (el botón se habilita al escribirlo).
- El extracto lista primero los 100 movimientos más recientes;
  **Cargar movimientos anteriores** bajo la lista añade los 100
  siguientes, hasta mostrar el más antiguo.
