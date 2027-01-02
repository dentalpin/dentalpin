---
module: documents
screen: p_consent
route: /p/consent
last_verified_commit: 5aa0effc
related_endpoints:
  - GET /api/v1/documents/public/consents/current
  - POST /api/v1/documents/public/consents/current/sign
related_paths:
  - backend/app/modules/documents/frontend/pages/p/consent/index.vue
---

# Firma de consentimiento en tablet

Abre el enlace facilitado por la clínica en la tablet sin una sesión del personal. La página usa el mismo diseño que el PDF firmado: logo del membrete (o nombre de la clínica), título, una franja con el paciente y el facultativo (con su número de colegiado) y, a continuación, el texto, los datos de quien firma y el recuadro de firma. Se adapta a móvil y tablet. La franja incluye el DNI y la fecha de nacimiento del paciente, igual que el PDF, y solo mientras el enlace esté vigente y sin usar. Si firma el propio paciente, el DNI de la ficha aparece ya escrito en «DNI/NIE / documento de identidad»; si se elige tutor o representante, el campo se vacía y debe escribir el suyo. Lee el texto, indica si firmas como paciente, tutor o representante y escribe tu nombre. Indica tu documento de identidad (DNI, NIE o número de pasaporte): es obligatorio si firmas como tutor o representante y opcional si eres el paciente. Usa letras sin acentos (A-Z), números y los caracteres `-`, `.` o `/`, los espacios se ignoran y se aceptan los números escritos con cualquier teclado. Dibuja la firma y confirma. El enlace caduca a los 30 minutos y solo admite una firma. Para revocar un consentimiento se utiliza otro enlace y se recoge una firma independiente.

El personal puede mostrar un código QR o copiar el enlace para abrirlo en la tablet. El administrador debe configurar en `ALLOWED_ORIGINS` la dirección pública de la aplicación como primer origen. Las vistas previas sin firmar llevan la marca BORRADOR; una revocación firmada se identifica como revocada.

El texto del consentimiento puede incluir títulos, negrita, cursiva y listas. Se muestra ya formateado y se imprime igual en el PDF firmado.
