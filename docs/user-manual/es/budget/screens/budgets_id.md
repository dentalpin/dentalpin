---
module: budget
screen: detail
route: /budgets/[id]
related_endpoints:
  - DELETE /api/v1/budget/budgets/{budget_id}
  - DELETE /api/v1/budget/budgets/{budget_id}/items/{item_id}
  - GET /api/v1/budget/budgets
  - GET /api/v1/budget/budgets/{budget_id}
  - GET /api/v1/budget/budgets/{budget_id}/history
  - GET /api/v1/budget/budgets/{budget_id}/pdf
  - GET /api/v1/budget/budgets/{budget_id}/pdf/preview
  - GET /api/v1/budget/budgets/{budget_id}/pdf/signed
  - GET /api/v1/budget/budgets/{budget_id}/signature
  - GET /api/v1/budget/budgets/{budget_id}/versions
  - POST /api/v1/budget/budgets
  - POST /api/v1/budget/budgets/{budget_id}/accept
  - POST /api/v1/budget/budgets/{budget_id}/accept-in-clinic
  - POST /api/v1/budget/budgets/{budget_id}/cancel
  - POST /api/v1/budget/budgets/{budget_id}/duplicate
  - POST /api/v1/budget/budgets/{budget_id}/items
  - POST /api/v1/budget/budgets/{budget_id}/reject
  - POST /api/v1/budget/budgets/{budget_id}/renegotiate
  - POST /api/v1/budget/budgets/{budget_id}/resend
  - POST /api/v1/budget/budgets/{budget_id}/send
  - POST /api/v1/budget/budgets/{budget_id}/send-reminder
  - POST /api/v1/budget/budgets/{budget_id}/set-public-code
  - POST /api/v1/budget/budgets/{budget_id}/tablet-sign-link
  - POST /api/v1/budget/budgets/{budget_id}/unlock-public
  - PUT /api/v1/budget/budgets/{budget_id}
  - PUT /api/v1/budget/budgets/{budget_id}/items/{item_id}
related_permissions:
  - budget.read
  - budget.write
  - budget.admin
  - budget.renegotiate
  - budget.accept_in_clinic
related_paths:
  - backend/app/modules/budget/frontend/pages/budgets/[id].vue
  - backend/app/modules/budget/router.py
last_verified_commit: 1eaf1b86
---

# Detalle del presupuesto

Vista completa de un presupuesto: cabecera con datos del paciente,
columna principal con las líneas y totales, y columna lateral con
acciones, info y la tarjeta de cobros que aporta el módulo de pagos.
Desde aquí se mueve el presupuesto por todo su flujo
`borrador → enviado → aceptado` y se firma, factura o renegocia.

## De un vistazo

- **Precio neto por línea.** Cada línea muestra lo que paga el paciente tras el descuento de línea **y** su parte del descuento global, con el precio sin descuento tachado. El descuento y el IVA del pie siguen la misma regla (IVA sobre la base descontada), igual que la factura.
- **Un descuento en porcentaje no pasa del 100 %.** En una línea o como descuento global, un porcentaje mayor se rechaza al guardar (#1241). Un descuento en importe mayor que la línea se limita al importe de la línea.
- **Layout en dos columnas.** Izquierda: líneas del presupuesto con
  ítem del catálogo, diente, superficies, cantidad, descuento e IVA.
  Derecha (de arriba abajo): tarjeta de **cobros** (slot
  `budget.detail.sidebar` rellenado por `payments`; incluye también
  los cobros hechos desde las facturas emitidas de este presupuesto,
  y lo que se cobra aquí se imputa a esas facturas), **totales**
  (subtotal, descuento, IVA, total), **info** (número, versión,
  validez, creador, plan asociado).
- **Los reembolsos descuentan en la tarjeta de cobros.** *Cobrado* es
  neto de reembolsos: un cobro reembolsado deja de contar y su fila
  muestra el importe original tachado junto a lo que queda. Un reembolso
  parcial de un cobro repartido entre este presupuesto y otros destinos
  (otro presupuesto, dinero a cuenta) se reparte en proporción a cada
  parte (#1030).
- **Estado del presupuesto** — chip de color en la cabecera. Las
  acciones disponibles dependen del estado.
- **Versionado.** Cada renegociación crea una versión nueva
  enlazada con `parent_budget_id`; el historial se ve desde
  *Historial de versiones*.
- **Firma y PDF.** Al aceptar se guarda la firma (`BudgetSignature`)
  y la huella SHA-256 del PDF generado en ese momento. La descarga
  del PDF firmado genera un documento nuevo y muestra esa huella.
  El PDF sin firmar también está disponible.
- **Crear factura.** Si el presupuesto está *aceptado* y aún tiene
  ítems sin facturar, aparece el botón *Crear factura* que lleva a
  `/invoices/from-budget/{id}`.

## Editar líneas

> Requiere `budget.write` y que el presupuesto esté en `draft`.

> **Presupuesto vinculado a un plan de tratamiento:** no se pueden
> añadir ni borrar líneas aquí (la API responde `409`). Se añaden y
> quitan tratamientos **desde el plan**, que las refleja en el
> presupuesto. Sí puedes editar precio, descuento o IVA de una línea.

1. Pulsa **Editar** sobre la línea o **Añadir ítem** abajo de la
   tabla.
2. Cambia ítem del catálogo, diente, superficies, cantidad,
   descuento o IVA. Los totales se recalculan al guardar.
   Al añadir un ítem, el **Total línea** del diálogo es el importe
   que mostrará la línea: con el IVA del ítem del catálogo incluido, y un
   descuento absoluto nunca lo deja por debajo de cero (el descuento
   global se aplica después).
3. Al guardar se publica un `budget.updated` lógico interno (no
   evento aún), pero el invariante de totales se reescribe en el
   backend.

## Ver y enviar el PDF

Con `budget.read`, abre **⋯ → Ver PDF** para revisar el presupuesto sin descargarlo. Los borradores llevan marca de agua. La descarga del PDF firmado sigue siendo independiente.

1. Con `budget.write`, pulsa **Enviar al paciente** y elige el canal. El correo se encola con el PDF adjunto junto al [enlace público](./p_budget_token.md) (salvo que esté desactivado en Ajustes de notificaciones).
2. Si la clínica usa WhatsApp manual, completa el envío en la bandeja con **Abrir con PDF**. **Marcar como enviado** solo registra la entrega en mano.
3. En estado `sent`, pulsa **Enviar de nuevo** para repetir el envío de la misma versión. El historial registra el envío y los recordatorios cuentan desde esa fecha. El estado se mantiene.

## Aceptar o rechazar

> Requiere `budget.write` para aceptar online,
> `budget.accept_in_clinic` para aceptación firmada en tablet.

1. **Aceptar (online)** — usado cuando el paciente acepta por el
   enlace público. La aceptación crea una `BudgetSignature` y un
   PDF firmado. Publica `budget.accepted`.
2. La ficha del presupuesto incluye un formulario de aceptación o
   rechazo con el nombre y la relación de quien firma.
3. **Rechazar** — registra motivo y publica `budget.rejected`.

## Renegociar

> Requiere `budget.renegotiate`.

1. Pulsa **Renegociar**. Crea una nueva versión enlazada con la
   actual; la antigua queda como histórica.
2. Edita ítems y guarda. Publica `budget.renegotiated`.

## Reenviar (nueva versión de un presupuesto finalizado)

> Requiere `budget.write`. Solo visible con el presupuesto en estado
> *rechazado*, *caducado* o *cancelado*.

1. Pulsa **Reenviar**. Se crea un borrador nuevo (versión +1) con las
   mismas líneas y un enlace público nuevo, y la pantalla navega a él.
   Su validez empieza hoy y dura los días de validez por defecto de la
   clínica, así que un presupuesto caducado reenviado no nace caducado.
   Si el original no tenía fecha de caducidad, el nuevo tampoco.
2. El plan de tratamiento vinculado pasa automáticamente a la nueva
   versión (evento `budget.superseded`); su estado no cambia.
3. Edita el borrador si hace falta y envíalo al paciente. Si el plan
   estaba *cerrado por rechazo del paciente* y el paciente acepta esta
   nueva versión, el plan se reactiva solo a *En curso*.

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver detalle, líneas, historial de versiones, descargar PDF | `budget.read` |
| Editar líneas, enviar, aceptar online, rechazar, cancelar, duplicar, reenviar | `budget.write` |
| Aceptar firmando en clínica | `budget.accept_in_clinic` |
| Renegociar (crear nueva versión) | `budget.renegotiate` |
| Borrar | `budget.admin` |

## Resolución de problemas

- **No veo el botón *Crear factura*.** El presupuesto no está
  aceptado (estado válido: `accepted`), o ya hay una factura no
  cancelada, o todos los ítems se facturaron ya
  (`invoiced_quantity == quantity`).
- **No puedo editar líneas.** El presupuesto ya no está en
  `draft`. Para cambiar precios o cantidades de un presupuesto
  enviado/aceptado debes **renegociar** (requiere
  `budget.renegotiate`).
- **No aparece la tarjeta de cobros.** El módulo `payments` no está
  instalado. La columna lateral muestra solo totales e info.
- **El PDF firmado da 404.** El presupuesto no está aceptado todavía.
  El PDF firmado solo existe a partir del estado `accepted`.
- **Una acción ha fallado.** El aviso de error muestra el motivo que
  devuelve el servidor, no un mensaje genérico. Los habituales son
  *Cannot send empty budget* (añade al menos una línea), *Patient has
  no email address* (rellénalo en la ficha del paciente, o desmarca
  *Enviar por email* y márcalo como entregado en mano).
