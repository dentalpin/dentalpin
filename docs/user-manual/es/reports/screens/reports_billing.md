---
module: reports
screen: billing
route: /reports/billing
related_endpoints:
  - GET /api/v1/reports/billing/aging
  - GET /api/v1/reports/billing/by-payment-method
  - GET /api/v1/reports/billing/by-professional
  - GET /api/v1/reports/billing/gaps
  - GET /api/v1/reports/billing/issued-trend
  - GET /api/v1/reports/billing/overdue
  - GET /api/v1/reports/billing/summary
  - GET /api/v1/reports/billing/vat-summary
related_permissions:
  - reports.billing.read
  - reports.financial.read
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/billing.vue
  - backend/app/modules/reports/router.py
last_verified_commit: 5103972f
---

# Informes de facturación

Cuadro de mando de facturación. Resume lo emitido y lo pendiente,
con desglose por profesional, método de pago, IVA, vencimientos y
huecos de facturación. Sirve para cierre mensual, conciliación y
preparación de IVA.

## De un vistazo

- **Rango por defecto** — últimos 90 días. El filtro de fechas vive
  en la cabecera y se aplica a todas las secciones excepto a las que
  son *ahora* (vencimientos, huecos).
- **Resumen** — totales facturados, número de facturas y media por
  factura para el rango. **Pendiente** es lo que las facturas abiertas
  aún deben hoy: las mismas facturas que *Antigüedad*, cada una neta de
  sus propias rectificativas y cobros. Una rectificativa nunca compensa
  otra factura.
- **Por método de pago** — desglose de lo que se ha facturado a cada
  método. **Ojo:** lo cobrado por método vive en
  [informes de cobros](../../payments/screens/reports_payments.md);
  aquí ves *qué se ha facturado*.
- **Por profesional** — facturación atribuida a cada profesional.
- **IVA** — agregado por tipo de IVA. Útil para preparar el modelo
  fiscal del periodo.
- **Vencidos y huecos** — facturas pasadas de fecha (las rectificativas
  nunca cuentan como vencidas) y series con saltos en la numeración
  (gaps), si los hay. La insignia de vencidas cuenta todas las
  facturas vencidas; la lista muestra las 200 más antiguas y lo
  indica cuando hay más. La tarjeta *Pagos vencidos* del inicio muestra el
  mismo total y el importe pendiente completo.
- **Antigüedad** — totales emitidos pendientes por tramo
  (no vencidas aparte, luego 0–30/31–60/61–90/90+ días, solo importes
  emitidos). Cada factura cuenta neta de sus rectificativas y sale
  cuando queda rectificada del todo; las rectificativas nunca aparecen
  por sí solas. Etiquetado como antigüedad de facturas — definición
  distinta de la tarjeta de cobros del panel (ganado-menos-cobrado
  por paciente).
- **Tendencia emitida** — totales emitidos por mes del rango
  (`?format=csv` disponible).

## Drill-downs

- Si llegas desde una tarjeta del panel de informes, la página abre
  con el periodo del panel (el menú de rango muestra *Rango
  personalizado*).
- Cualquier sección que represente facturas individuales (vencidas,
  huecos) tiene un *Abrir en /invoices* que lleva al listado
  filtrado.
- Para auditar un profesional o un método concreto, usa los filtros
  del listado de facturas con el mismo rango.

## Salvaguarda *off-books*

Este informe **no** cruza *cobrado* contra *facturado*: la
comparación se evita por diseño (ADR 0010). Si necesitas saber qué
queda por cobrar, ve a
[/reports/payments](../../payments/screens/reports_payments.md), que
no compara contra `invoiced`.

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver cualquiera de las secciones | `reports.billing.read` |
| Ver antigüedad de facturas y tendencia emitida | `reports.financial.read` |
| Acceder al listado base de facturas (drill-down) | `billing.read` |

## Resolución de problemas

- **Una sección está vacía.** El rango por defecto no captura datos
  o el filtro elimina todo. Amplía el rango.
- **Los huecos en la serie son raros.** Si solo emites borradores no
  consumes número; un hueco real solo aparece al borrar una factura
  emitida (no permitido) o al usar series con resets antiguos.
  Investiga en el listado.
- **El IVA no cuadra con tu modelo.** Comprueba que las facturas en
  el rango están emitidas (no borradores) y que los tipos de IVA del
  catálogo están bien definidos en *Ajustes → Tipos de IVA*.
