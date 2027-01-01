# Primeros pasos: configuración inicial y la tarjeta "Puesta en marcha"

Esta guía explica qué ocurre la primera vez que abres una instalación nueva de DentalPin y cómo el panel de inicio te ayuda a terminar de configurar la clínica sin soporte externo.

## 1. Configuración inicial (`/setup`)

La primera visita a una instalación nueva abre el asistente de configuración. Lleva unos dos minutos.

1. **Cuenta de administrador** — tu nombre, correo y una contraseña (mínimo 12 caracteres con letras y números). Será la cuenta administradora de la clínica. El interruptor **«Yo mismo atiendo pacientes»** (activado por defecto) te marca como profesional agendable — déjalo activado si trabajas solo, desactívalo si solo gestionas la clínica.
2. **Clínica** — nombre de la clínica, **país** e identificación fiscal. El país fija por ti la zona horaria, la moneda y el IVA (puedes cambiarlos en *Zona horaria y moneda*). Para España, el asistente comprueba el formato del NIF/CIF y avisa si la letra de control no cuadra. El bloque opcional **Dirección de la clínica** (calle, código postal, ciudad) rellena la dirección que aparece en presupuestos y facturas — completarlo aquí deja resuelto el paso *Datos de la clínica* desde el primer momento.

Pulsa **Crear mi clínica**. DentalPin crea por ti:

- el catálogo de tratamientos y los tipos de IVA (España: exento / 10 % / 21 %; otros países: un único tipo exento editable),
- una serie de facturas (`FAC`) y otra de rectificativas (`RECT`),
- un gabinete ("Gabinete 1"),
- un horario de lunes a viernes (España: 09–14 y 16–20; resto: 09–18).

Todo se puede cambiar después en *Configuración*.

> Usa el selector de idioma de la cabecera del asistente para cambiar el idioma de la interfaz en cualquier momento. Mientras no lo toques, el asistente sigue el idioma del país que elijas — al seleccionar España cambia solo a español.

## 2. La tarjeta "Puesta en marcha"

Tras entrar, los administradores ven al principio del panel de inicio la tarjeta **Puesta en marcha**, con una barra de progreso y los pasos pendientes:

| Paso | Qué significa | A dónde lleva |
|---|---|---|
| Datos de la clínica | Nombre, CIF/NIF y dirección que aparecen en presupuestos y facturas | *Configuración → General → Clínica* |
| Gabinetes | Al menos un gabinete para poder crear citas | Diálogo en la propia tarjeta |
| Horario de la clínica | Tus horas reales de apertura (una instalación nueva puede seguir "abierta 24 h") | Diálogo con horarios predefinidos |
| Tu equipo | Añade a los profesionales que atienden citas, o márcate como profesional si trabajas solo | Diálogo en la propia tarjeta |
| Catálogo de tratamientos | Tratamientos para presupuestar, planificar y facturar | Diálogo en la propia tarjeta: **Cargar catálogo por defecto** (IVA, categorías y tratamientos de referencia según el país) o *Prefiero crear los míos* → *Configuración → Clínica → Catálogo* |
| Serie de facturas | Necesaria para emitir la primera factura | *Configuración → Facturación → Series* |
| Opcional: VeriFactu (España), Envío de emails, Primer paciente | Siguientes pasos recomendados | Módulos / Notificaciones / Pacientes |

- **Configurar** abre el paso (un diálogo si existe; si no, la pantalla de ajustes).
- **Omitir** (icono del ojo) oculta un paso que no necesitas; **Deshacer** lo recupera.
- **Ocultar** quita la tarjeta para toda la clínica; los pasos siguen resolviéndose solos según aparecen los datos.
- Cuando el último paso obligatorio se completa, la tarjeta se pliega a una línea de «todo listo» con un botón **Cerrar** (los pasos opcionales siguen accesibles hasta que la cierres).

Los pasos se comprueban contra datos reales: si borras tu último gabinete, el paso vuelve a aparecer.

## 3. Modo guiado

**Modo guiado** te lleva por los pasos pendientes página a página. Una barra bajo la cabecera muestra *Paso N de M* — contando solo los pasos que faltan, así que con cuatro de seis hechos indica *Paso 1 de 2* — con **Siguiente** (vuelve a comprobar y salta al siguiente pendiente) y **Salir**. En el último paso, **Finalizar** te devuelve al inicio.

Dos pasos se abren listos para actuar: *Datos de la clínica* entra directamente en el formulario de edición, y *Tu equipo* muestra el interruptor **«Yo mismo atiendo pacientes»** encima de la lista de usuarios si aún no estás marcado como profesional — actívalo y el paso queda resuelto sin crear un segundo usuario.

## 4. Dar de alta compañeros sin email

En *Tu equipo* (o *Configuración → Personas → Usuarios*), crea el usuario y **deja la contraseña vacía**. DentalPin muestra un **enlace de acceso** de un solo uso que puedes **copiar** o **enviar por WhatsApp**. Tu compañero lo abre, elige su contraseña y entra directamente. El enlace sirve una vez y caduca a los siete días.

El icono de enlace en la fila de un usuario genera un enlace nuevo, útil cuando alguien olvida su contraseña. Si es un administrador, su enlace, su email y su rol los gestiona otro administrador.

Para volver a dar de alta a alguien que quitaste de la clínica, crea el usuario de nuevo con el mismo email. DentalPin recupera su cuenta con el rol nuevo y su historial sigue enlazado. Su contraseña y sesiones anteriores dejan de funcionar: pon una contraseña nueva o envíale un enlace de acceso nuevo. Un email que ya pertenece al personal de otra clínica no se puede añadir así.

Si alguien trabaja en varias clínicas de la misma instalación, solo un administrador de todas ellas puede crear su enlace de acceso o cambiar su nombre, email, número de colegiado o estado activo. Su rol y si atiende pacientes se definen en cada clínica.

> Trátalo como una contraseña: quien tenga el enlace puede entrar con esa cuenta hasta que se use.

## Autenticación en dos pasos del personal

En **Ajustes → General → Autenticación en dos pasos de la clínica** el
administrador puede permitir el alta voluntaria, exigirla a todo el
personal o exigirla a los roles seleccionados. El personal sujeto a la
política configura su aplicación de autenticación en el siguiente acceso.

Si el alta es opcional, abre **Ajustes → Cuenta → Perfil**. Escanea el QR,
introduce un código de seis dígitos y guarda los códigos de recuperación
antes de continuar. Inicia sesión con tu contraseña y el código de tu
aplicación o un código de recuperación sin usar.

Para restablecer la autenticación en dos pasos de otra persona, usa el
icono del escudo en **Ajustes → Personas → Usuarios**. El icono aparece cuando esa persona tiene un segundo factor configurado. Esa persona volverá
a iniciar sesión y configurará un segundo factor nuevo.

Al editar un usuario, solo se guardan los campos modificados. Si se rechaza algún valor, el error muestra el detalle de validación del servidor.

## La tarjeta «Pendientes» en Inicio

La tarjeta **Pendientes** de la pantalla de Inicio resume el trabajo pendiente de la clínica con contadores que, al pulsarlos, abren directamente la pantalla correspondiente:

- **Pacientes por contactar** — recordatorios ya vencidos, pendientes de contactar o sin respuesta (`recalls.read`) → *Recordatorios*. Ten en cuenta que la tarjeta de Recordatorios de Inicio enseña su propio número de atrasados, que incluye los ya citados, por lo que puede no coincidir con este contador.
- **Presupuestos sin respuesta** — presupuestos enviados y pendientes de respuesta (`budget.read`) → *Presupuestos* con filtro «Enviado».
- **Planes sin cita** — planes de tratamiento aceptados sin cita programada (`treatment_plan.plans.read`) → *Planes de tratamiento* (pestaña «Sin cita»).
- **Solicitudes online** — solicitudes entrantes de reserva online confirmadas y por atender (`online_booking.read`) → *Reservas online*. Las solicitudes que todavía esperan la confirmación por email no entran en el conteo.
- **Mensajes fallidos** — mensajes salientes fallidos de los últimos 7 días (`notifications.logs.read`) → *Mensajes* con filtro «Fallidos» desde la misma fecha de inicio.
- **Tareas abiertas** — tareas abiertas del equipo (`staff_tasks.read`) → *Tareas del equipo* filtradas por abiertas.

Cada contador solo se muestra si tu rol tiene permiso para esa pantalla y el módulo está instalado; si no tienes permiso para ninguno, la tarjeta no aparece. Los contadores a `0` se muestran apagados y el aviso **Todo al día** solo aparece cuando todos los contadores visibles han cargado a `0`; si alguno falla al cargar, se muestra un aviso discreto en su lugar. Solo se muestran números y etiquetas, sin nombres de pacientes ni contenido clínico.
