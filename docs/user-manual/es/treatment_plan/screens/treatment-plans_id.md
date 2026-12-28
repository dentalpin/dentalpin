---
module: treatment_plan
screen: detail
route: /treatment-plans/[id]
related_endpoints:
  - DELETE /api/v1/treatment_plan/treatment-plans/{plan_id}
  - DELETE /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}
  - GET /api/v1/treatment_plan/treatment-plans
  - GET /api/v1/treatment_plan/treatment-plans/patient/{patient_id}
  - GET /api/v1/treatment_plan/treatment-plans/patient/{patient_id}/unplanned-treatments
  - GET /api/v1/treatment_plan/treatment-plans/pipeline
  - GET /api/v1/treatment_plan/treatment-plans/{plan_id}
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/items/reorder
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete
  - PATCH /api/v1/treatment_plan/treatment-plans/{plan_id}/status
  - POST /api/v1/treatment_plan/treatment-plans
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/close
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/confirm
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/contact-log
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/generate-budget
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/items
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/items/bulk
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/link-budget
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/reactivate
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/reopen
  - POST /api/v1/treatment_plan/treatment-plans/{plan_id}/sync-budget
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}
  - PUT /api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/installments
related_permissions:
  - treatment_plan.plans.read
  - treatment_plan.plans.write
  - treatment_plan.plans.confirm
  - treatment_plan.plans.close
  - treatment_plan.plans.reactivate
related_paths:
  - backend/app/modules/treatment_plan/frontend/pages/treatment-plans/[id].vue
  - backend/app/modules/treatment_plan/router.py
last_verified_commit: 3da239a6
---

# Detalle del plan de tratamiento

Vista del plan: cabecera con paciente, profesional y estado;
columna principal con los ítems (catálogo o tratamiento odontograma)
y columna lateral con presupuesto enlazado, ejecuciones y contactos.
Aquí se confirma, sincroniza con el presupuesto, marca ítems como
ejecutados y se cierra o reactiva.

## De un vistazo

- **Estado y chip.** El chip en la cabecera refleja el estado:
  `draft`, `pending`, `active`, `completed`, `closed`. Las acciones
  cambian según el estado.
- **Ítems** — añadir, reordenar, completar. Cada ítem referencia un
  ítem del catálogo y, opcionalmente, un tratamiento del odontograma.
  Al completar un ítem se publica
  `treatment_plan.treatment_completed` (con `treatment_category_key`
  para recalls).
- **Doctor por tratamiento.** Cada ítem lleva su propio
  `assigned_professional_id`. Los nuevos ítems heredan el doctor del
  plan. Pulsa el chip de color junto al nombre del tratamiento para
  asignar a otro profesional (p. ej. empaste por Dr. A, endodoncia
  por Dr. B). Cuando intervienen dos o más doctores en el plan, el
  color del chip deja visible la mezcla de un vistazo. El chip
  sigue editable mientras el ítem esté pendiente, incluso después
  de validar el plan y de que el presupuesto esté activo —
  reasignar es operativo y no cambia el acuerdo con el paciente.
  Al completarlo, el chip pasa a ser un indicador de solo lectura
  que sigue mostrando `assigned_professional_id` (el doctor
  responsable del tratamiento); marcarlo como completado puede
  hacerlo recepción o un admin en nombre del clínico, así que
  "quién pulsó Completar" no es la referencia del chart.
- **Presupuesto enlazado.** Botones **Generar presupuesto** /
  **Enlazar con presupuesto existente** / **Sincronizar** según el
  caso. El plan publica `treatment_plan.treatment_added /
  _removed / budget_sync_requested` para que `budget` mantenga el
  presupuesto al día.
- **Contactos** — historial de toques de recepción. Útil cuando el
  plan está en *pendiente* esperando aceptación.
- **Notas clínicas.** Pueden engancharse al plan desde el módulo
  `clinical_notes` (slot `patient.detail.clinical.notes`).

## Añadir tratamientos desde el odontograma

La barra de tratamientos bajo el odontograma muestra las categorías
terapéuticas (Restauradora, Cirugía, Endodoncia, Ortodoncia) y la
pestaña **Boca completa**:

- **Franja de diagnósticos sin planificar (planes borrador).** En un
  plan `draft` desbloqueado, los usuarios con
  `odontogram.treatments.write` ven la franja desplegable **Diagnósticos
  sin planificar** sobre la lista de ítems siempre que el paciente
  conserve patologías diagnosticadas sin un tratamiento terapéutico
  planificado, activo o realizado con posterioridad que cubra todas sus
  caras. Pasar el ratón por una fila resalta el diente en
  el odontograma; pulsar **Planificar** crea el tratamiento terapéutico
  sugerido (editable) heredando diente y superficies y lo añade al plan
  en un solo paso. Si falla la vinculación al plan, el tratamiento
  planificado recién creado se revierte automáticamente.
- **Tratamientos por diente** — selecciona el tratamiento y pulsa el
  diente (o dientes) en el odontograma.
- **Boca completa** — tratamientos sin diente asociado (primera
  visita, limpieza dental, radiografía panorámica, blanqueamiento,
  prótesis…), agrupados por categoría clínica. Al pulsarlos se añaden
  directamente al plan, sin pasar por el odontograma. Los de
  **arcada** (férulas, prótesis parciales/completas) piden elegir
  arcada superior o inferior antes de añadirse.
- Con más de 12 tratamientos globales aparece un **buscador** para
  filtrar por nombre.
- En la lista del plan, los tratamientos de boca completa se muestran
  sin número de diente; los de arcada indican superior/inferior.
- **Cuotas periódicas con número de cuotas** — solo los tratamientos del
  catálogo marcados con **Permite pagar en cuotas** admiten **Nº de
  cuotas** (`2–120`) al añadirlos a un plan editable; crea una sola
  línea con precio `N × P` y `N` sesiones pendientes de `P` etiquetadas
  `Cuota 1/N`, `Cuota 2/N`, …. El campo aparece una sola vez, precargado
  a `12` (con vista previa del total en boca completa y arcada). En una
  línea pendiente editable de esos tratamientos, la acción
  **Cambiar nº de cuotas** añade o elimina solo sesiones pendientes del
  final sin tocar las ya completadas, e impide bajar por debajo de las
  completadas. El presupuesto generado o sincronizado muestra la línea
  como `N × P` usando la cantidad `N`. Quien puede cambiar precios
  (`odontogram.treatments.price_override`) ve además **Precio por
  cuota**, precargado con el del catálogo; un importe distinto se
  aplica a todas las cuotas (p. ej. `12 × 80 = 960`) y llega a las
  sesiones, al presupuesto y a la producción al completarlas.

### Si ya lo marcaste como planificado en Diagnóstico

1. Abre el plan del paciente en **Clínica → Planes de tratamiento**.
2. Pulsa **Añadir tratamientos planificados del odontograma**. El número
   indica cuántos tratamientos siguen sin plan. El botón solo aparece
   cuando hay alguno disponible y puedes editar el plan.
3. Revisa el nombre, las piezas o la zona y el precio registrado.
   Todos aparecen seleccionados. Desmarca los que quieras dejar para otro plan.
4. Pulsa **Añadir**. Si ya hay un presupuesto en borrador, se actualiza
   automáticamente. Si no, puedes presupuestar los tratamientos desde el plan.

Si otra persona ya ha añadido uno de los tratamientos, se cancela todo
el grupo. Revisa la lista actualizada y vuelve a elegir.

## Confirmar un plan

> Requiere `treatment_plan.plans.confirm`.

1. Sobre un plan en `draft`, pulsa **Confirmar**.
2. Se publica `treatment_plan.confirmed`. El plan pasa a `pending`.
3. Si no había presupuesto enlazado, **Generar presupuesto** crea
   uno nuevo en el módulo `budget`.

Si se cancela el presupuesto aceptado de un plan activo, **Generar
presupuesto** crea uno nuevo solo con los ítems aún no realizados;
tampoco incluye los ítems cancelados.
Cuando el paciente lo acepta, las sesiones pendientes toman los nuevos
precios y descuentos.

## Marcar ítems como ejecutados

> Requiere `treatment_plan.plans.write`.

1. En el ítem, pulsa **Marcar como hecho**.
2. Se publica `treatment_plan.treatment_completed`. `recalls` puede
   sugerir un próximo recall basado en `treatment_category_key`.
3. Para anotar una nota clínica en ese momento, usa el botón de
   *Añadir nota* (lo aporta `clinical_notes`).

**Realizado por.** El tratamiento se registra como realizado por el
doctor asignado al ítem (después, el doctor de la cita y, por último,
tú). Para registrar a otro profesional, marca el tratamiento desde el
modal de edición del odontograma o desde el aviso de seguimiento de la
cita: ambos muestran un selector **Realizado por**. El historial
conserva quién lo registró cuando es otra persona.

## Tratamientos en varias sesiones

Algunos tratamientos del catálogo (p.ej. corona, endodoncia) tienen
una **plantilla de sesiones** con nombre e importe por paso. Al
añadirlos al plan se crea automáticamente una sesión por cada paso.

- El item muestra un chip **X/Y sesiones** con el progreso.
- Bajo el item aparece la lista de sesiones (icono ✓ por completada,
  círculo punteado por pendiente).
- Pulsa el check de cada sesión para marcarla realizada — publica
  `treatment_plan.item_session_completed` y `payments` registra una
  entrada de "trabajo realizado" por ese importe.
- El item se finaliza automáticamente al completar la última sesión
  pendiente (entonces se ejecuta el flujo legacy de cierre).
- **Solo se pueden completar sesiones con el plan *En curso*** (presupuesto
  aceptado). En planes borrador/pendientes el check no aparece y la API
  responde 400 — no se cobra nada antes de que el paciente firme.
- **Los descuentos del presupuesto llegan a las sesiones.** Al aceptar
  un presupuesto con descuento por línea o global, las sesiones
  pendientes se reescalan al importe con descuento (sin IVA) y el item
  muestra el precio de catálogo ~~tachado~~ junto al efectivo. Se cobra
  lo que se firmó.
- Cancela una sesión si no llegó a hacerse: no genera cobro. Si se
  cancelan todas las sesiones de un ítem, el ítem completo pasa a
  **Cancelado**, se elimina su tratamiento planificado sin realizar
  del odontograma y no se genera ningún ingreso. El plan se completa
  automáticamente cuando todos sus ítems están completados o cancelados.
- Aparece una confirmación antes de cancelar la última sesión pendiente.
  En planes borrador o pendientes, la API rechaza esa cancelación (409);
  en su lugar, elimina el ítem del plan.
- Si el tratamiento se marca realizado desde el **odontograma**, el
  cargo se registra completo por esa vía y las sesiones pendientes del
  item pasan a canceladas automáticamente — el total nunca se cobra
  dos veces.

## Cambiar el doctor del plan

> Requiere `treatment_plan.plans.write`.

1. Abre **Editar plan** y selecciona otro profesional.
2. Si hay tratamientos pendientes asignados al doctor anterior,
   aparece un confirm: *"¿Reasignar los tratamientos pendientes?"*.
3. Pulsa **Sí, reasignar pendientes** para mover todos los ítems
   pendientes que coincidían con el doctor anterior al nuevo en el
   mismo guardado. Los ítems con override explícito (otro doctor)
   y los completados no se tocan nunca.
4. Pulsa **No, dejar como están** si solo quieres cambiar el
   doctor del plan; los ítems mantienen su asignación.

## Cerrar o reactivar

> Cerrar requiere `treatment_plan.plans.close`. Reactivar requiere
> `treatment_plan.plans.reactivate`.

1. **Cerrar** — elige motivo: rechazado, expirado, cancelado,
   abandono u *otro*. Publica `treatment_plan.closed` con
   `closure_reason`. Si el presupuesto sigue en borrador o enviado,
   se cancela con el plan y el paciente ya no puede firmarlo; un
   presupuesto aceptado no se toca.
2. **Reactivar** — vuelve al estado `draft`. Publica
   `treatment_plan.reactivated`. Al **volver a confirmar** se genera
   un presupuesto nuevo (el rechazado/caducado anterior queda como
   histórico y deja de bloquear el plan). Los ítems cancelados no
   vuelven a presupuestarse.
3. **Reactivación automática** — un plan cerrado por *rechazo del
   paciente* vuelve solo a *En curso* si el paciente acepta una nueva
   versión del presupuesto (botón *Reenviar* en el presupuesto).

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver detalle, ítems y contactos | `treatment_plan.plans.read` |
| Añadir/reordenar ítems, completarlos, registrar contactos | `treatment_plan.plans.write` |
| Confirmar (draft → pending) | `treatment_plan.plans.confirm` |
| Cerrar | `treatment_plan.plans.close` |
| Reactivar | `treatment_plan.plans.reactivate` |

Los botones que tu rol no puede usar no aparecen, ni en esta página
ni en la ficha del paciente. Un rol sin `treatment_plan.plans.write`
ve el plan en solo lectura. Añadir tratamientos desde el odontograma
requiere además `odontogram.treatments.write`.

## Resolución de problemas

- **Confirmé el plan pero el presupuesto no aparece.** Confirmar crea
  el borrador de presupuesto automáticamente; recarga la página. Si el
  plan ya tenía un borrador vivo, se reutiliza en vez de crear otro.
- **El plan aparece bloqueado.** Solo bloquean los presupuestos
  *enviados* o *aceptados* (son un contrato con el paciente). Un
  presupuesto cancelado, rechazado o caducado no bloquea: puedes
  seguir editando el plan.
- **Cancelé el presupuesto desde el módulo de presupuestos.** El plan
  vinculado en *pendiente* vuelve solo a *borrador* para que puedas
  editarlo y re-confirmarlo.
- **El paciente aceptó el presupuesto pero el plan sigue en
  pendiente.** Comprueba que el evento `budget.accepted` está
  fluyendo (el módulo `budget` ha de estar instalado y el
  presupuesto realmente aceptado). El handler
  `on_budget_accepted` lo mueve a *activo*.
- **El paciente aceptó el presupuesto y el plan pasó directamente a
  completado.** Todos los ítems ya estaban hechos (realizados en el
  odontograma o en una cita) antes de la aceptación, así que no
  quedaba nada por hacer.
- **No puedo borrar un ítem.** El ítem ya está marcado como hecho.
  Los ítems completados quedan como histórico.
- **No me deja completar un ítem.** Tu rol no tiene
  `treatment_plan.plans.write` — o el plan aún no está *En curso*
  (primero hay que aceptar el presupuesto).
