---
module: billing
screen: detail
route: /invoices/[id]
related_endpoints:
  - DELETE /api/v1/billing/invoices/{invoice_id}
  - DELETE /api/v1/billing/invoices/{invoice_id}/items/{item_id}
  - GET /api/v1/billing/invoices
  - GET /api/v1/billing/invoices/{invoice_id}
  - GET /api/v1/billing/invoices/{invoice_id}/history
  - GET /api/v1/billing/invoices/{invoice_id}/on-account-candidates
  - GET /api/v1/billing/invoices/{invoice_id}/payments
  - GET /api/v1/billing/invoices/{invoice_id}/pdf
  - GET /api/v1/billing/invoices/{invoice_id}/pdf/preview
  - GET /api/v1/billing/patients/{patient_id}/summary
  - GET /api/v1/billing/series
  - GET /api/v1/billing/settings
  - PATCH /api/v1/billing/invoices/{invoice_id}/billing-party
  - POST /api/v1/billing/invoices
  - POST /api/v1/billing/invoices/from-budget/{budget_id}
  - POST /api/v1/billing/invoices/{invoice_id}/apply-on-account
  - POST /api/v1/billing/invoices/{invoice_id}/credit-note
  - POST /api/v1/billing/invoices/{invoice_id}/issue
  - POST /api/v1/billing/invoices/{invoice_id}/items
  - POST /api/v1/billing/invoices/{invoice_id}/payments
  - POST /api/v1/billing/invoices/{invoice_id}/send-email
  - POST /api/v1/billing/invoices/{invoice_id}/void
  - POST /api/v1/billing/series
  - POST /api/v1/billing/series/{series_id}/reset
  - PUT /api/v1/billing/invoices/{invoice_id}
  - PUT /api/v1/billing/invoices/{invoice_id}/items/{item_id}
  - PUT /api/v1/billing/series/{series_id}
  - PUT /api/v1/billing/settings
related_permissions:
  - billing.read
  - billing.write
  - payments.record.write
  - billing.admin
related_paths:
  - backend/app/modules/billing/frontend/pages/invoices/[id]/index.vue
  - backend/app/modules/billing/router.py
last_verified_commit: 1eaf1b8
---

# Detalle de factura

Vista de una factura concreta. Cabecera con datos legales (emisor,
receptor, NIF, dirección), líneas, totales y panel lateral con
cobros enlazados, historial y estado de envío fiscal (verifactu).
Desde aquí se emite, se manda al paciente y, si procede, se anula o
se emite un abono.

Al emitir una rectificativa de una factura con cobros, elige **Dejarlos como cobrado sin factura** para poder aplicar los cobros sin devolución a otra factura, o **Lo decido luego** para dejarlos enlazados. La opción predeterminada es decidirlo después. Los cobros que tengan alguna devolución permanecen enlazados. Para dejar dinero como cobrado sin factura necesitas `payments.record.write`, además de `billing.write`. Para devolver dinero al paciente, usa **Reembolsar**.

## De un vistazo

- **Presupuesto y plan vinculados.** Una factura creada desde un presupuesto enlaza a él y, si ese presupuesto nació de un plan de tratamiento, también al plan.
- **Datos legales** — receptor (paciente o tercero pagador), NIF,
  dirección fiscal y serie + número (en `issued`). Si el pagador no
  es el paciente se ve un chip *Pagador distinto*.
- **Cobros enlazados.** Listado de `invoice_payments` con importe y
  método, y el botón **Cobrar** (facturas `issued`/`partial`). El
  cobro se registra en el módulo `payments` y se enlaza aquí en la
  misma operación. Si la factura nació de un presupuesto, el cobro
  se asigna a ese presupuesto: la tarjeta *Cobrado* del presupuesto
  y la ficha del paciente lo reflejan al instante. Al revés también:
  cobrar desde el presupuesto imputa a sus facturas emitidas, y al
  emitir una factura desde un presupuesto ya cobrado (anticipo) la
  factura nace `paid`. Lo devuelto del presupuesto antes de la factura
  no cuenta: 1000 cobrados y 500 devueltos pagan una factura de 500, y
  su fila de cobro muestra 500. En una **factura manual** (sin
  presupuesto), si el paciente tiene cobros *a cuenta* sin imputar, un
  aviso junto al saldo muestra el importe disponible y la acción
  **Aplicar cobros a cuenta** abre un diálogo con los cobros candidatos
  preseleccionados por orden de antigüedad hasta cubrir el saldo pendiente
  (enlazando el cobro existente sin duplicar dinero). El diálogo de
  **Registrar pago** también avisa cuando existe saldo a cuenta y permite
  aplicarlo en su lugar.
- **PDF.** Dos formatos: borrador (vista previa con marca de agua)
  y definitivo (solo desde `issued`). El PDF borrador muestra los datos de
  facturación actuales del paciente (nombre de facturación, o si no el
  nombre del paciente; NIF; dirección de facturación), los mismos que
  la emisión congela en la factura. El PDF se genera con
  WeasyPrint. Si una línea usa un tipo de IVA con nota legal (p. ej.
  la exención española, art. 20.Uno.5º LIVA, sembrada por el preset
  `es`), la nota se imprime en el bloque de avisos legales. El pie
  muestra fecha y hora de generación en la zona horaria de la
  clínica. Si están configurados en las
  [preferencias de facturación](./settings_preferences.md), el PDF
  imprime también los datos bancarios de la clínica y un texto de
  pie personalizado.
- **Historial.** Cambios de estado y eventos clave en orden
  cronológico.
- **VeriFactu.** Si el módulo está instalado, al emitir se encola el
  envío a AEAT. El estado (`pending`, `sent`, `rejected`) se ve en
  el lateral.

El distintivo **Histórica** identifica una factura importada de solo lectura. Puedes consultar la fecha original, los importes y las líneas. Las acciones de registrar un cobro, enviar la factura y crear una rectificativa están deshabilitadas.

## Emitir una factura

> Requiere `billing.write`.

1. Revisa el destinatario, los importes y las líneas. Una vez emitida, la factura no se puede editar.
2. Si falta un NIF/CIF obligatorio, pulsa **Completar datos** en el aviso o en la cabecera. Guarda los datos de facturación para volver al borrador.
3. Si aparece **Emitir** con el aviso **Sin NIF/CIF**, puedes añadirlo o pasar a la confirmación. Las reglas de la clínica pueden exigirlo para esta factura. Si se acepta, la serie activa asigna el número y la factura queda cerrada.

## Ver y enviar el PDF

Con `billing.read`, abre **⋯ → Ver PDF** para revisar la factura sin descargarla. El borrador lleva marca de agua.

Con `billing.write`, pulsa **Enviar factura** en una factura emitida, parcialmente cobrada o pagada. Puedes repetir el envío. El historial registra cada solicitud. Las facturas históricas son de solo lectura.

- Por email, el paciente recibe el PDF adjunto sin necesidad de abrir un enlace.
- Si la clínica usa WhatsApp manual, completa el envío desde **Abrir con PDF** en la bandeja.
- **Marcar como enviada** solo registra la entrega en mano.

Al emitir una factura manual con saldo a cuenta disponible, verás el saldo y cuánto puedes aplicar a esa factura. Elige **Aplicar** para usar los cobros por antigüedad, **Emitir sin aplicar** para conservar el saldo a cuenta o **Cancelar** para volver al borrador. Si el saldo baja mientras confirmas, se aplicará lo que quede. Si sube, se respeta el importe confirmado. La factura muestra los cobros aplicados en **Pagos** y queda **Pagada** si se cubre el total o en **Pago parcial** si queda importe pendiente. Puedes usar **Aplicar cobros a cuenta** después de emitir.

## Anular o emitir abono

> Requiere `billing.admin` para anular, `billing.write` para emitir
> abono.

- **Anular** — marca la factura como `void`. Su número queda en el
  histórico para auditoría. Solo admin.
- **Crear nota de crédito** — emite un abono asociado con los
  importes de la factura origen. Pasa por el mismo flujo de emisión.
  El conjunto de abonos de una factura, borradores incluidos, no puede
  superar su total; una vez abonada por completo, uno nuevo se rechaza
  indicando el importe que queda por abonar. Borra un abono en borrador
  para liberar su importe. La factura original conserva su estado fiscal
  y muestra la insignia **Rectificada** (o **Rectificada parcialmente**
  con el importe) junto al importe rectificado en el resumen; su saldo
  pendiente se calcula en neto, deja de figurar como vencida cuando está
  totalmente rectificada y se ocultan las acciones de **Registrar pago**
  y **Aplicar cobros a cuenta** (también bloqueadas en servidor).

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver factura, PDF e historial | `billing.read` |
| Editar borrador, emitir, enviar email, crear abonos | `billing.write` |
| Anular factura emitida | `billing.admin` |

## Resolución de problemas

- **No puedo editar líneas.** La factura ya no está en `draft`.
  Anula y emite una nueva, o emite un abono parcial.
- **El PDF descargado es la vista previa con marca de agua.** La
  factura está en `draft` o `void`. El PDF definitivo solo existe
  para facturas emitidas.
- **VeriFactu en `rejected`.** Mira el panel lateral o el módulo
  `verifactu` para el motivo. Suele requerir editar datos del
  emisor o del receptor y reenviar manualmente. **Editar datos del
  cliente** solo aparece si puedes editar facturas; **Corregir mis datos
  fiscales**, solo si puedes editar los ajustes de la clínica (por
  defecto, el administrador). Si no, pídeselo a un administrador.
- **Cobré desde la ficha del paciente y la factura sigue sin cobrar.**
  El cobro quedó *a cuenta* (sin presupuesto). Si es una **factura
  manual** (sin presupuesto), pulsa **Aplicar cobros a cuenta** en el
  detalle de la factura para enlazar el cobro existente sin duplicarlo.
  Si la factura viene de un presupuesto, ve a Administración → Pagos y
  usa **Asignar a presupuesto…** sobre ese cobro para que se impute
  automáticamente.
