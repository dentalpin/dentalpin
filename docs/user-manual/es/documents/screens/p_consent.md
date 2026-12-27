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

Abre el enlace facilitado por la clínica en la tablet sin una sesión del personal. En la cabecera se muestran la clínica, el título del documento, el paciente (junto con su documento de identidad y su fecha de nacimiento cuando constan en la ficha) y el facultativo asignado. Lee el texto, indica si firmas como paciente, tutor o representante y comprueba o escribe tu nombre. Al firmar como paciente, el campo del documento de identidad (DNI, NIE o número de pasaporte) aparece ya rellenado con el de la ficha si es válido; puede modificarse antes de firmar y sigue siendo opcional. Al cambiar a tutor o representante el campo se vacía y es obligatorio indicar el documento de quien firma. Usa letras sin acentos (A-Z), números y los caracteres `-`, `.` o `/`, los espacios se ignoran y se aceptan los números escritos con cualquier teclado. Dibuja la firma y confirma. El enlace caduca a los 30 minutos y solo admite una firma. Para revocar un consentimiento se utiliza otro enlace y se recoge una firma independiente.

El personal puede mostrar un código QR o copiar el enlace para abrirlo en la tablet. El administrador debe configurar en `ALLOWED_ORIGINS` la dirección pública de la aplicación como primer origen. Las vistas previas sin firmar llevan la marca BORRADOR; una revocación firmada se identifica como revocada.

El texto del consentimiento puede incluir títulos, negrita, cursiva y listas. Se muestra ya formateado y se imprime igual en el PDF firmado.
