---
module: patients
screen: detail
route: /patients/[id]
related_endpoints:
  - DELETE /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - PUT /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - GET /api/v1/patients_clinical/patients/{patient_id}/legal-guardian
  - GET /api/v1/patients/{patient_id}
  - PUT /api/v1/patients/{patient_id}
  - DELETE /api/v1/patients/{patient_id}
  - GET /api/v1/patients/{patient_id}/extended
  - PUT /api/v1/patients/{patient_id}/extended
  - GET /api/v1/periodontogram/patients/{patient_id}/snapshots
  - GET /api/v1/periodontogram/patients/{patient_id}/timeline
  - GET /api/v1/periodontogram/patients/{patient_id}/draft
  - POST /api/v1/periodontogram/patients/{patient_id}/draft
  - GET /api/v1/periodontogram/snapshots/{snapshot_id}
  - GET /api/v1/periodontogram/snapshots/{snapshot_id}/indices
  - PATCH /api/v1/periodontogram/snapshots/{snapshot_id}/teeth/{tooth_number}
  - PATCH /api/v1/periodontogram/snapshots/{snapshot_id}/teeth/{tn}/sites/{site_code}
  - POST /api/v1/periodontogram/snapshots/{snapshot_id}/close
  - DELETE /api/v1/periodontogram/snapshots/{snapshot_id}
  - GET /api/v1/notifications/messages/{message_id}
  - POST /api/v1/odontogram/patients/{patient_id}/treatments/price-preview
  - POST /api/v1/odontogram/patients/{patient_id}/treatments
  - DELETE /api/v1/odontogram/treatments/{treatment_id}
  - GET /api/v1/patients_clinical/legal-guardian-candidates
  - GET /api/v1/patients_clinical/legal-guardian-candidates/{source}/{source_id}
  - POST /api/v1/patients_clinical/legal-guardians/apply
  - GET /api/v1/patients_clinical/patients/{patient_id}/family
  - POST /api/v1/patient_relationships/relationships/family
related_permissions:
  - patients.read
  - patients.write
  - gdpr.access_log.read
  - periodontogram.read
  - periodontogram.write
  - patients_clinical.medical.read
  - patients_clinical.emergency.read
  - patients_clinical.emergency.write
  - notifications.logs.read
  - odontogram.treatments.write
  - odontogram.treatments.price_override
related_paths:
  - backend/app/modules/patients/frontend/components/patient/PatientSectionEditModal.vue
  - backend/app/modules/patients/router.py
  - backend/app/modules/patients/frontend/pages/patients/[id].vue
  - backend/app/modules/patients_clinical/router.py
  - backend/app/modules/patients_clinical/frontend/components/patient/LegalGuardianForm.vue
  - backend/app/modules/patients_clinical/frontend/components/patient/FamilyWindowModal.vue
  - backend/app/modules/patient_relationships/router.py
  - backend/app/modules/periodontogram/frontend/components/PeriodontogramView.vue
  - backend/app/modules/periodontogram/frontend/components/PeriodontogramChart.vue
  - backend/app/modules/periodontogram/router.py
  - backend/app/modules/patient_timeline/frontend/components/patient/PatientTimeline.vue
  - backend/app/modules/notifications/frontend/components/timeline/CommunicationMessageDetail.vue
  - backend/app/modules/notifications/message_detail.py
  - backend/app/modules/treatment_plan/frontend/components/clinical/UnifiedOdontogramView.vue
  - backend/app/modules/treatment_plan/frontend/composables/useUnifiedOdontogram.ts
last_verified_commit: e30edb810
screenshots:
  - patients/document-type-after.png
  - treatment_plan/06-suelto-planned.png
  - treatment_plan/07-confirmacion-quitar.png
  - treatment_plan/08-lista-sueltos.png
  - odontogram/confirmar-tratamiento-realizado.png
---

# Ficha del paciente

Vista de panel del paciente. Una cabecera persistente que muestra
identidad, alergias críticas y acciones rápidas, y debajo un conjunto
de pestañas. La pestaña por defecto **Resumen** es un dashboard
modular donde cada bloque lo aporta un módulo distinto (planes,
agenda, cobros, odontograma, historial médico). Los bloques son
también deep-links — un click llega al detalle.

En **Editar → Datos demográficos** también editas la **Dirección** del paciente (calle, ciudad, código postal, provincia y país), la que aparece en la tarjeta *Contacto*. Las facturas la usan cuando la dirección de facturación está vacía.

En la pestaña **Info**, las tarjetas *Datos personales* y *Contacto* muestran siempre género, documento, profesión, lugar de trabajo, notas y dirección; si falta un dato aparece un guion largo (—), así que los registros incompletos se detectan y se completan fácilmente con **Editar**.

En **Editar → Datos demográficos**, abre **Tipo de documento** para ver las opciones completas, aunque todavía no hayas seleccionado ninguna.

En **Editar → Tutor legal**, quienes tienen permiso para editar el tutor y consultar pacientes pueden usar la caja **Buscar tutor ya registrado** (por nombre, DNI o teléfono, navegable con teclado). La lista muestra el DNI enmascarado y unifica pacientes activos con tutores ya anotados en otras fichas. Al elegir una persona se copian nombre, DNI, teléfono, email y dirección sin cambiar la relación ni guardar automáticamente; si ya había datos escritos, pide confirmación antes de sustituirlos. Si no hay resultados, los datos se siguen escribiendo a mano como siempre.

## Tutor legal

En la ficha de un menor, ve a **Contacto** y pulsa **Añadir tutor legal**. Busca por nombre, DNI o teléfono, o pulsa **Añadir tutor nuevo**. Si no hay coincidencias, puedes aprovechar lo escrito para rellenar el campo identificado. Si el número es ambiguo, introduce los datos a mano.

Escribe el nombre completo y el teléfono. Si el contacto elegido no tiene teléfono, añádelo antes de guardar. La falta de la letra del DNI es un aviso. Corrige los errores que aparecen junto a cada campo. Pulsa el texto de ayuda sobre **Guardar** para ir al primer campo que necesita revisión.

Para editar el tutor registrado, pulsa el lápiz de la tarjeta. **Cambiar por otro** abre el buscador y conserva el borrador. Confirma la sustitución para copiar otro contacto. Guardar un formulario vacío o sin cambios cierra la ventana. Para quitar al tutor, pulsa **Eliminar tutor** y confirma.

### Facturar al tutor legal

En **Datos → Administración**, si la ficha tiene tutor, abre **Editar** y elige **Usar datos del tutor**. Si no hay datos de facturación también puedes usar el enlace de la tarjeta. La copia no se guarda hasta pulsar **Guardar**. Si ya había datos, revisa la comparación y confirma antes de sustituirlos. Para evitar mezclar destinatarios, la sustitución vacía los datos anteriores.

El tutor debe tener DNI/NIE; si falta, abre **Editar tutor legal** y añádelo. Su dirección se copia en una sola línea en Calle: revisa ciudad y código postal, o usa los del paciente si comparten domicilio. Si no tiene dirección, se usa la del paciente; si no tiene correo, se usa el correo del paciente, si existe. Las facturas ya emitidas no cambian. Una edición posterior del tutor tampoco actualiza automáticamente los datos de facturación.

## Ventana «Familia»

Desde la ficha de un hijo — mediante el botón **Familia** en la tarjeta de *Tutor legal* o la entrada **Familia** en el menú **Acciones** de la cabecera — recepción puede aplicar un mismo tutor legal hasta a 10 hermanos de una vez y, si el módulo **Relaciones** está instalado, crear los enlaces de hermanos y de padre/madre en un único flujo guiado:

1. **Adulto**: busca pacientes o tutores ya registrados (viene preseleccionado si la ficha ya tiene tutor) o introduce uno nuevo. Un adulto sin ficha de paciente solo se copia como tutor legal.
2. **Hijos**: la ficha actual viene marcada; permite añadir más buscando pacientes o desde **Posibles hermanos (sugerencias)** (mismo DNI de tutor, mismo teléfono o mismo domicilio — nunca se marcan solos). Cada hijo muestra su estado de tutor; las fichas con otro tutor quedan bloqueadas y nunca se sobrescriben. Con permiso de alta de pacientes está disponible **+ Nuevo hijo** (propone apellidos y contacto, nunca DNI, datos médicos, notas ni consentimientos) con aviso previo de fichas parecidas.
3. **Opciones**: permite elegir la relación de tutoría y, si **Relaciones** está instalado y editable, activar enlaces de hermanos entre sí, enlaces padre/madre (cuando el adulto es paciente), exclusión por hijo y nota opcional.
4. **Resumen y resultado**: muestra los recuentos exactos antes de guardar, ejecuta la asignación del tutor y la creación de enlaces como dos pasos idempotentes con reintento independiente y presenta el resultado por hijo.

En el odontograma, la confirmación de **Registrar como realizado** muestra el profesional y el importe tras seleccionar las piezas o superficies.

## Tratamientos sueltos en el odontograma único

En **Clínica › Diagnóstico**, al seleccionar un tratamiento de **Apuntado sin plan**
o **Ya lo tenía**, la ficha indica «Este tratamiento no está en ningún plan».
Los tratamientos planificados sin línea de presupuesto ofrecen **Marcar como realizado**
y **Quitar**. Quitar pide confirmación para eliminarlo del odontograma y abre con
**Cancelar** seleccionado. Al confirmar, desaparece del gráfico y se cierra la selección.
Los tratamientos existentes o realizados no ofrecen Quitar; las líneas de un plan
confirmado conservan su aviso y solo permiten marcarlas como realizadas.

La lista no muestra el mensaje de vacío mientras haya tratamientos sueltos planificados
o existentes, aunque no haya líneas en ningún plan.

![Tratamiento suelto planificado](../../../../screenshots/treatment_plan/06-suelto-planned.png)

![Confirmación para quitar del odontograma](../../../../screenshots/treatment_plan/07-confirmacion-quitar.png)

![Lista de tratamientos sueltos sin mensaje vacío](../../../../screenshots/treatment_plan/08-lista-sueltos.png)

## Accesos

Con el módulo GDPR y el permiso `gdpr.access_log.read`, la pestaña **Accesos**
muestra quién consultó la ficha y cuándo. Puedes elegir las fechas y
exportar el resultado a CSV. Consulta la [guía de accesos](../../gdpr/screens/access-log.md).

## Diseño

- **Cabecera sticky** — avatar, nombre, edad, DNI, contacto, chips de
  alergias críticas (alergia, embarazo, anticoagulante…) y botones
  *Editar* + *Acciones ▾* (Cita, Cobrar, Nota, Archivar).
  Permanece visible al hacer scroll y entre pestañas. El título de la
  pestaña del navegador muestra el nombre de pila y la inicial del
  primer apellido (p. ej. `María G. · DentalPin`) para distinguir varias
  fichas abiertas sin exponer el apellido completo en el historial;
  mientras carga o en caso de error muestra `Pacientes · DentalPin`.
- **Resumen (dashboard)** — grid de smart-cards aportadas por cada
  módulo dueño vía el slot `patient.summary.cards`:
  - **Plan activo** *(treatment_plan)* — nombre, progreso, n/m
    tratamientos. Click → detalle del plan.
  - **Próxima cita** *(agenda)* — día/hora/profesional. Click → cita.
  - **Última visita** *(agenda)* — fecha más reciente entre una cita
    completada y un tratamiento realizado no borrado y sin fecha futura.
    Muestra el profesional; las citas también muestran hora y enlazan a la
    agenda, los tratamientos enlazan a la pestaña Clínica. Las notas, las
    citas no completadas y los tratamientos planificados no cuentan.
    Si no hay visitas, ofrece agendar una cita.
  - **Saldo** *(payments)* — debe / a cuenta / cobrado. Click →
    Administración → Cobros.
  - **Diagnósticos** *(odontogram)* — hallazgos sin tratar y hasta
    tres de ellos con sus dientes y caras (p. ej. «Corona #16»).
    Click → odontograma en modo diagnóstico.
  - **Historial médico** *(patients_clinical)* — alergias,
    enfermedades sistémicas, medicación. Click → editar historial. Si
    otra persona lo cambia mientras lo editas, no se guarda: cierra el
    formulario, ábrelo de nuevo y vuelve a introducir tus cambios.
  - **Acciones rápidas** *(patients)* — Cita, Presupuesto, Documento
    y el slot `patient.summary.actions` para módulos hermanos
    (recalls *Set recall*, notificaciones, etc.).
- **Pestañas** — Datos, Clínica, Administración, Galería, Histórico.
  En Clínica y Administración el sub-nav es un pill-bar con todos los
  modos visibles desde el primer momento (Diagnóstico · Planes ·
  Citas · Histórico / Presupuestos · Facturación · Cobros · Documentos).
- **Galería** — muestra las 60 fotos más recientes; *Cargar más*, bajo
  la cuadrícula, añade las 60 siguientes hasta mostrarlas todas. El
  visor y el selector antes/después trabajan sobre todas las fotos
  cargadas. Al cambiar de categoría vuelve a las 60 más recientes.
- **Mobile** — la cabecera se condensa, las cards se apilan a una
  columna y aparece una barra inferior fija (Cita · Cobrar · Nota).

<a id="periodontogram"></a>

## Periodontograma (sub-vista de diagnóstico)

> Requiere `periodontogram.read`. Módulo opcional: actívalo desde
> *Admin → Módulos → Periodontograma → Instalar*.

La sub-pestaña **Periodontograma** vive dentro de *Clínica →
Diagnóstico*, junto al odontograma. Reúne el slider de histórico, el
banner de índices y la representación SEPA de las dos arcadas. La
ayuda dentro de la app llega aquí mediante el ancla `#periodontogram`.

### De un vistazo

```
┌────────────────────────────────────────────────────────────────────┐
│ [Banner ámbar — solo si miras un snapshot pasado] ............... │
│                                                                    │
│ [Slider de fechas]──●──────●──●─────────[Hoy]                      │
│                                                                    │
│ ┌────────────────────────────────────────────────────────────────┐ │
│ │ [Pill] Borrador / Cerrada · 23 mar 2026                        │ │
│ │ BoP 18%  ·  PI 12%  ·  CAL 1.8mm  ·  Bolsas ≥5mm: 3            │ │
│ └────────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ SUPERIOR                                                           │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │  Tabla SEPA (9 filas × 16 dientes)                            │ │
│  │  Dientes — cara vestibular                                    │ │
│  │  Dientes — cara palatina (flip vertical)                      │ │
│  └──────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ INFERIOR                                                           │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │  Dientes — cara lingual (flip vertical)                       │ │
│  │  Dientes — cara vestibular                                    │ │
│  │  Tabla SEPA                                                   │ │
│  └──────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ [Botonera sticky — solo borradores]                                │
│  [⏳ Guardado]      [Descartar borrador]  [Cerrar sesión ✓]       │
└────────────────────────────────────────────────────────────────────┘
```

### Estado vacío

Si el paciente no tiene ningún snapshot ni borrador, la sub-pestaña
muestra una tarjeta con el botón **Iniciar exploración**. Al pulsarlo
se crea un borrador prerelleno y se carga la vista completa.

### Captura por celda

1. **Sitio (sondaje, margen, sangrado, placa, supuración).** Pulsa
   cualquier dot del diente o cualquier sub-celda de las filas
   *Sangrado / Placa / Margen gingival / Sondaje*. Se abre un modal
   con cinco campos.
2. **Diente (movilidad, pronóstico, furca, anchura encía).** Pulsa
   sobre la fila correspondiente del diente. Se abre un modal con
   los campos por diente. Furca solo aparece en molares.

Los cambios se autoguardan con un retardo de 600 ms (debounce). El
indicador inferior izquierdo del periodontograma muestra el estado:
*Guardando…* / *Cambios pendientes* / *Guardado*.

### Heatmap visual

El sondaje pinta cada dot según la profundidad:

| Sondaje | Color |
|---------|-------|
| 0–3 mm | Verde |
| 4 mm | Amarillo |
| 5–6 mm | Naranja |
| ≥ 7 mm | Rojo |

Sangrado y placa añaden indicadores pequeños sobre el dot
(rojo y azul respectivamente).

### Histórico

El slider superior es el mismo componente que usa el odontograma:
cada nodo es un snapshot cerrado. Al seleccionar una fecha pasada
aparece un banner ámbar y todos los inputs quedan deshabilitados.
*Volver al actual* descarga el snapshot más reciente o el borrador
activo si lo hay.

### Cerrar sesión

Desde la botonera inferior, *Cerrar sesión* abre un modal de
confirmación con un campo opcional para una nota clínica. Al
confirmar:

1. Se vuelcan al backend los cambios pendientes en cola.
2. Se calculan los índices SEPA y se persisten en el snapshot.
3. El snapshot pasa a `closed`, aparece en el slider y los inputs
   quedan deshabilitados.

### Descartar borrador

*Descartar borrador* elimina todos los datos del draft activo. No es
reversible — el modal lo advierte antes de confirmar.

## Editar identidad

> Requiere `patients.write`.

1. Pulsa el icono del lápiz en la cabecera, o el botón **Editar** de
   la sub-pestaña *Identidad*.
2. Actualiza nombre, contacto, documento, demografía. Los datos
   extendidos viven detrás de *Identidad → Extendido* y se guardan
   por el endpoint `/extended`.
3. **Guardar** publica un evento `patient.updated` con los campos
   modificados, para que los dependientes (recalls, notificaciones…)
   puedan reaccionar.

## Archivar un paciente

> Requiere `patients.write`. **Nunca** se borra físicamente.

1. Abre el menú **⋮ Más** en la cabecera resumen.
2. Pulsa **Archivar paciente**.
3. Confirma. El `status` del paciente pasa a `archived`, la fila se
   oculta del listado por defecto y se publica un evento
   `patient.archived`.
4. Para restaurar, ejecuta un `UPDATE` SQL sobre la columna `status` —
   no hay flujo en la app para des-archivar todavía.

## Pestaña Pagos — "Pendiente de cobrar"

La pestaña **Administración → Pagos** muestra el ledger del paciente
(total pagado, deuda, saldo a cuenta) y, cuando hay deuda real, una
tarjeta de **Pendiente de cobrar** al principio.

- La tarjeta lista las sesiones recién completadas que aún no están
  cubiertas por los pagos del paciente (FIFO).
- El total del paciente se calcula como `clinic_receivable =
  earned − net_paid`.
- El botón **Cobrar X €** abre el modal de cobro con el importe ya
  rellenado; recepción elige método y **Destino** (presupuesto
  abierto o *a cuenta*) y confirma. Un cobro *a cuenta* no toca
  facturas ni presupuestos; el modal lo indica.
- Tras el cobro, la tarjeta desaparece o reduce su importe según
  cuánto se cobró.
- En **Movimientos**, cada cobro muestra el método de pago en tu idioma.
- En el menú de cada cobro del historial: **Asignar a presupuesto…**
  (mueve un anticipo a cuenta al presupuesto elegido y, si tiene
  facturas emitidas, las imputa) y **Reembolsar**. El menú muestra
  solo las acciones que tu rol permite.

Las facturas importadas con el distintivo **Histórica** siguen visibles en la sección de facturación de la ficha. Su importe pendiente es cero y el saldo del paciente se conserva.

La tabla de facturas de la ficha se ordena pulsando cualquier cabecera (Número, Fecha, Estado, Total, Pendiente); pulsar de nuevo invierte el orden. Por defecto salen primero las más recientes, y el orden vale para todas las páginas, no solo para la visible.

## Pestaña Presupuestos

**Administración → Presupuestos** lista los presupuestos del paciente. Los
generados desde un plan de tratamiento llevan la etiqueta "Vinculado a
plan `<número de plan>`" junto a la fecha, para distinguirlos de los
presupuestos sueltos.

## "No contactar"

El flag `do_not_contact` es la opción de exclusión operativa. Cuando
está activo:

- El módulo de recalls excluye al paciente de cualquier cola.
- Futuros módulos de comunicación (email, SMS) DEBEN respetarlo.
- El paciente sigue apareciendo en el listado y se puede abrir con
  normalidad — solo deja de recibir contactos automatizados.

## Preferencias de notificación

La tarjeta de resumen lleva preferencias por paciente y canal: canal
preferido (email, WhatsApp o SMS), interruptor de SMS (solo se envía
con opt-in) e idioma. `do_not_contact` prevalece sobre todo.

Debajo de los canales hay un interruptor por tipo de mensaje
(recordatorio de cita, envío de presupuesto, envío de factura,
recordatorio de revisión…). Desactivar un tipo lo bloquea en todos los
canales, también en los envíos manuales del personal; el encendido o
apagado de cada tipo para toda la clínica sigue en los ajustes de
notificaciones.

Si el adaptador de WhatsApp de la clínica exige consentimiento expreso,
el personal con permiso para editar las preferencias verá el interruptor
**Consentimiento de WhatsApp**. Actívalo cuando hayas registrado la
autorización del paciente. Retirarla, desactivar WhatsApp o marcar **No
contactar** cancela los mensajes de WhatsApp pendientes de envío manual.
Los mensajes que ya se enviaron siguen en el historial.

El borrador manual usa la plantilla configurada salvo que el personal
haya aportado su propio texto. Ese texto se conserva tal como se escribió.
Un adaptador de borradores manuales puede desactivar las respuestas desde
la conversación.

## Abrir un mensaje desde la línea de actividad

La línea de actividad lista cada email y WhatsApp que la clínica envió al
paciente ("Email enviado: appointment_confirmation") y cada respuesta
recibida. Al hacer clic en una de estas entradas se abre un panel a la derecha
con:

- el canal, el destinatario, la plantilla y el asunto;
- el estado: enviado, entregado, leído, fallido (con el error y el número de
  intentos) u omitido (con el motivo por el que no se envió);
- cuándo se creó, envió, entregó y leyó, y quién o qué lo originó;
- el contenido del mensaje.

Cuando un envío falla, el sistema lo reintenta varias veces. La línea de
actividad muestra una sola entrada de "fallido" para el mensaje, aunque hayan
fallado varios intentos, y después una de "enviado" si un intento posterior
salió bien. Las dos entradas abren el mismo panel, con el estado actual del
mensaje.

Los mensajes escritos a mano o recibidos del paciente muestran su texto
exacto. En los mensajes enviados desde una plantilla el sistema no guarda una
copia de lo que salió, así que el contenido se reconstruye a partir de la
plantilla y de los datos guardados con el mensaje, y aparece con la etiqueta
**Contenido regenerado a partir de la plantilla**. Puede diferir de lo que
recibió el paciente si la plantilla o el diseño del email de la clínica han
cambiado después. Si la plantilla ya no existe, o los datos se eliminaron a
petición del paciente, el panel lo indica en lugar de mostrar contenido.

Los emails HTML se muestran en un marco aislado: los enlaces y las imágenes
no se cargan. Solo pueden abrir estas entradas los usuarios con el permiso
`notifications.logs.read` (los administradores por defecto); para el resto no
son pulsables.

## Grupos

La tarjeta de **Grupos** lista las etiquetas locales asignadas al
paciente (p. ej. *vip*, *riesgo-recall*). Con
`patient_segments.write` puedes asignar grupos existentes, crear
nuevos sobre la marcha o quitarlos. Los grupos son solo etiquetas —
sin puntos ni caducidad.

## Permisos

| Lo que ves / puedes hacer | Permiso |
|---------------------------|---------|
| Ver la ficha | `patients.read` |
| Editar identidad / extendido | `patients.write` |
| Archivar | `patients.write` |
| Chips de alergias en la cabecera, tarjeta de historial médico y resumen médico de la pestaña Datos | `patients_clinical.medical.read` |
| Acciones de módulos hermanos (recalls, notificaciones…) | El permiso del módulo hermano. |

## Resolución de problemas

- **No veo los botones Editar y Archivar.** Tu rol no tiene
  `patients.write`. Un administrador puede concederlo en
  *Ajustes → Usuarios → Roles*.
- **Falta una pestaña que esperaba.** Esa pestaña la aporta un módulo
  hermano (p. ej., *Planes de tratamiento*). Asegúrate de que ese
  módulo está instalado y de que tienes su permiso de lectura.

La sección de contacto permite ver y editar teléfonos adicionales con etiqueta. El contacto de emergencia se mantiene por separado.

## Dirección de facturación

Deja en blanco toda la dirección de facturación para usar la del paciente. Al escribir una sola línea se sustituye la dirección completa y desaparecen las sugerencias.
