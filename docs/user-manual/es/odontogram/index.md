---
module: odontogram
last_verified_commit: 02474f65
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

## Registrar un tratamiento realizado hoy (visita sin cita)

Para un paciente que llega y se trata el mismo día, sin plan de tratamiento:

1. Abre el odontograma del paciente (pestaña Clínica) y activa **Registrar como realizado** en la barra de tratamientos. Solo lo ven los usuarios con `odontogram.treatments.write`.
2. Elige quién realizó el trabajo en el selector **Realizado por** que aparece junto al interruptor. Se rellena contigo si eres profesional clínico y queda vacío en caso contrario; la selección se mantiene mientras el interruptor siga activo y se reinicia al desactivarlo.
3. Elige el tratamiento. Con el interruptor activado, la barra muestra los tratamientos que se pueden realizar y **Boca completa** (revisión, limpieza, tratamientos de arcada). Haz clic en un diente, selecciona varios dientes o pulsa un tratamiento de boca completa.
4. El tratamiento se guarda como realizado hoy con su precio de catálogo y atribuido al profesional elegido, y un aviso lo confirma. Quien pueda ver pagos tiene además **Ir a cobrar**, que abre la pestaña Administración > Pagos del paciente, donde el importe aparece en «Pendiente de cobrar».

No hace falta plan, y la regla de planes de tratamiento (el plan debe estar activo para completar sus tratamientos) no cambia. **Existente** sigue significando trabajo registrado solo en la ficha: nunca se cobra. Si el tratamiento se crea pero no se puede marcar como realizado, un aviso lo indica y queda como planificado; márcalo como realizado desde su diente.

## Pastillas de boca completa y arcada

Los tratamientos de boca completa y arcada aparecen como pastillas debajo del odontograma. Las planificadas mantienen un estilo rayado; las realizadas muestran un estilo verde sólido con un icono de verificación para distinguirlas a simple vista.

Al hacer clic en cualquier pastilla se abre un panel emergente con el nombre del tratamiento, su estado (**Planificado** o **Realizado**), la fecha y el profesional que lo realizó (si consta). Quien tenga el permiso `odontogram.treatments.write` fuera de los modos de solo lectura, historial y planificación verá además un botón **Eliminar** con confirmación previa. Si se registró como realizado y generó un cargo, el cargo se retira; los cargos de sesiones de un plan de tratamiento se mantienen. En planificación, elimina el elemento desde la lista del plan.

## Pantallas

Este módulo no aporta páginas Nuxt propias.

## Marcar un tratamiento como realizado

En el modal de edición del tratamiento, **Marcar como realizado** incluye
un selector **Realizado por**, rellenado contigo si eres profesional. Elige
a otro profesional cuando lo haya hecho otra persona; el historial mostrará
"Realizado por X (Registrado por Y)".

## Odontograma único (prueba)

Un administrador puede activar **Odontograma único (prueba)** en Clínico › Diagnóstico. Con él activado, el odontograma sirve para apuntar y para registrar lo hecho:

1. Elige el tratamiento y pulsa la pieza (con las caras si hace falta). La línea se apunta en el plan en borrador del paciente; si no hay ninguno, se crea con la primera línea.
2. **Ya lo tenía** apunta un tratamiento ya hecho sin crear plan.
3. En «Lo que necesita» pulsa una línea para cambiar las caras, quitarla o marcarla como realizada eligiendo quién la ha hecho.

Cuando el plan está listo, la doctora pulsa **Confirmar plan** (se crea el presupuesto) y recepción pulsa **Presentar presupuesto**. **Editar importes** y **Aceptado en clínica** abren el presupuesto, donde se cambia el precio de cada línea y se recoge la firma. **Ir a cobrar** abre los cobros del paciente.

Los puentes y las férulas todavía no están en esta vista. El importe sale del catálogo y se edita en el presupuesto.

## Permisos

- `odontogram.read`
- `odontogram.write`
- `odontogram.treatments.read`
- `odontogram.treatments.write`

## Recursos técnicos

- [Resumen técnico](../../../technical/odontogram/overview.md)
- [Permisos](../../../technical/odontogram/permissions.md)
- [Eventos](../../../technical/odontogram/events.md)
