---
module: budget
screen: tablet_sign
route: /p/budget-sign
related_endpoints:
  - GET /api/v1/budget/public/tablet-sign/current
  - POST /api/v1/budget/public/tablet-sign/current/sign
related_permissions:
  - budget.accept_in_clinic
related_paths:
  - backend/app/modules/budget/frontend/pages/p/budget-sign/index.vue
  - backend/app/modules/budget/frontend/components/budget/BudgetTabletSignModal.vue
  - backend/app/modules/budget/public_router.py
  - backend/app/modules/budget/tablet_sign.py
last_verified_commit: 1eaf1b86
---

# Firma de presupuesto en tablet

Pantalla pública pensada para que el paciente (o su tutor legal o representante en el caso de menores) revise y firme un presupuesto con el dedo en la tablet de recepción. **No utiliza sesión de personal**: se autentica mediante un enlace de un solo uso válido durante 30 minutos cuyo token viaja en el fragmento `#token` de la URL y se envía en la cabecera `Authorization: Bearer`.

## Qué ve el paciente

- Nombre o logotipo de la clínica, número de presupuesto y fecha de validez.
- Nombre del paciente y nombre y relación de quien firma (paciente, tutor legal o representante).
- Lista de tratamientos incluidos, pieza dental (si aplica), desglose de cuotas si hay líneas recurrentes, descuentos e importe total.
- Texto de aceptación y recuadro de firma manuscrita táctil (`SignatureCanvas`) con botones **Borrar** y **Aceptar y firmar** (desactivado hasta que haya trazo).

No muestra teléfonos, correos, notas internas, comentarios privados ni enlaces de vuelta a la aplicación de clínica.

## Estados

- **Cargando**: solicita el detalle del presupuesto con el token del fragmento.
- **Error de envío**: si hay un fallo temporal al enviar, muestra un aviso y conserva el trazo dibujado para reintentar sin volver a firmar.
- **Gracias**: confirma que el presupuesto quedó firmado y pide devolver la tablet a recepción.
- **Enlace caducado o usado**: indica que el enlace ya no está disponible y que pida otro en recepción.

> Nota: esta firma es una firma electrónica simple (trazo PNG, firmante, fecha, IP, agente de usuario y huella SHA-256 del PDF firmado); no incluye sellado de tiempo cualificado.
