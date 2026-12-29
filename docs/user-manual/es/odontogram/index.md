---
module: odontogram
last_verified_commit: 0000000
---

# Odontogram

> _Esqueleto generado automáticamente — reemplazar con documentación real cuando se toque este módulo._

Página de aterrizaje del módulo `odontogram` en el manual de usuario.

## Presupuestar un tratamiento planificado

Si editas un tratamiento en **Diagnóstico** y lo guardas como **Planificado**,
verás un aviso la primera vez. Para incluirlo en un presupuesto, abre
**Clínica → Planes de tratamiento**, elige un plan editable y pulsa
[**Añadir tratamientos planificados del odontograma**](../treatment_plan/screens/treatment-plans_id.md).
Se conserva el registro original.

## Registrar un tratamiento realizado

1. Abre **Clínica** en la ficha y activa **Registrar como realizado** en el odontograma.
2. Elige el tratamiento y selecciona la pieza, las superficies o las piezas del puente. Para boca completa o arcada, elige el tratamiento y su alcance.
3. En la confirmación, revisa **Realizado por** y el **Importe total**. DentalPin sugiere el profesional de la cita de hoy si identifica la visita (o el usuario actual si es profesional; recepción nunca aparece por omisión). Si eliges otro profesional a mano y confirmas, se recuerda durante esa misma visita del paciente y se borra al cambiar de paciente, desactivar **Registrar como realizado** o salir de la ficha. Si tienes permiso de ajuste (`odontogram.treatments.price_override`), puedes cambiar el importe del catálogo.
4. Pulsa **Registrar** (o **Intro** cuando los campos sean válidos y el desplegable esté cerrado; **Esc** cancela). Cuando tengas acceso a Pagos, **Ir a cobrar** abre los cargos pendientes de la ficha.

Puedes cancelar la confirmación sin guardar. El trabajo histórico que marcas como **Existente** solo se anota en la ficha.

![Confirmación del tratamiento realizado en una pieza](../../../screenshots/odontogram/confirmar-tratamiento-realizado.png)

## Pastillas de boca completa y arcada

Los tratamientos de boca completa y arcada aparecen como pastillas debajo del odontograma. Las planificadas mantienen un estilo rayado; las realizadas muestran un estilo verde sólido con un icono de verificación para distinguirlas a simple vista.

Al hacer clic en cualquier pastilla se abre un panel emergente con el nombre del tratamiento, su estado (**Planificado** o **Realizado**), la fecha y el profesional que lo realizó (si consta). Quien tenga el permiso `odontogram.treatments.write` fuera de los modos de solo lectura, historial y planificación verá además un botón **Eliminar** con confirmación previa. Si se registró como realizado y generó un cargo, el cargo se retira; los cargos de sesiones de un plan de tratamiento se mantienen. En planificación, elimina el elemento desde la lista del plan.

## Pantallas

Este módulo integra sus controles en la ficha del paciente.

## Cambiar el profesional de un tratamiento realizado

Este módulo integra sus controles en la ficha del paciente.

## Marcar un tratamiento como realizado

En el modal de edición del tratamiento, **Marcar como realizado** incluye
un selector **Realizado por**, rellenado contigo si eres profesional. Elige
a otro profesional cuando lo haya hecho otra persona; el historial mostrará
"Realizado por X (Registrado por Y)".

## Cambiar las superficies de un tratamiento planificado

Al cambiar las superficies de un tratamiento planificado en el modal de
edición, su precio se recalcula. Si el tratamiento está en un plan de
tratamiento, el plan y su presupuesto en borrador toman las nuevas superficies
y el nuevo precio. Si el presupuesto ya se ha enviado o aceptado, el plan está
bloqueado y el cambio se rechaza. Corregir las superficies de un tratamiento
realizado no modifica el plan ni el presupuesto.

## Odontograma único (prueba)

Un administrador puede activar **Odontograma único** en **Ajustes › Clínica › [Odontograma único](../treatment_plan/screens/settings_unified-odontogram.md)** (`admin.clinic.write`). Con él activado, **Paciente › Clínico › Diagnóstico** abre un único odontograma para anotar hallazgos, trabajos previos y tratamientos planificados:

1. Elige el tratamiento y pulsa la pieza (con las caras si hace falta). La línea se apunta en el plan en borrador del paciente; si no hay ninguno, se crea con la primera línea.
2. **Ya lo tenía** apunta un tratamiento ya hecho sin crear plan.
3. En «Lo que necesita» pulsa una línea para cambiar las caras, quitarla o pulsar **Marcar como realizado** para abrir la misma confirmación del odontograma clásico (sugiere el profesional de la cita de hoy y permite ajustar el importe con `odontogram.treatments.price_override`; **Intro** confirma y **Esc** cancela).

Cuando el plan está listo, la doctora pulsa **Confirmar plan** (se crea el presupuesto) y recepción pulsa **Presentar presupuesto**. **Editar importes** y **Aceptado en clínica** abren el presupuesto, donde se cambia el precio de cada línea y se recoge la firma. **Ir a cobrar** abre los cobros del paciente.

Los puentes y las férulas todavía no están en esta vista. Desactivar el ajuste devuelve de inmediato la pantalla clásica de Diagnóstico sin perder datos.

## Permisos

- `odontogram.read`
- `odontogram.write`
- `odontogram.treatments.read`
- `odontogram.treatments.write`
- `odontogram.treatments.price_override`
- `odontogram.treatments.reassign_performer`

## Recursos técnicos

- [Resumen técnico](../../../technical/odontogram/overview.md)
- [Permisos](../../../technical/odontogram/permissions.md)
- [Eventos](../../../technical/odontogram/events.md)
