---
module: lab_orders
screen: index
route: /lab-orders
related_endpoints:
  - GET /api/v1/lab_orders/
  - GET /api/v1/lab_orders/{order_id}
  - PATCH /api/v1/lab_orders/{order_id}
related_permissions:
  - lab_orders.read
  - lab_orders.write
related_paths:
  - backend/app/modules/lab_orders/router.py
  - backend/app/modules/lab_orders/frontend/pages/lab-orders/index.vue
last_verified_commit: c84c3c08
---

# Trabajos de laboratorio

Use **Trabajos de laboratorio** para enviar trabajos a un laboratorio externo y seguir su estado.

## Crear un trabajo

Abra **Nuevo trabajo de laboratorio**, seleccione el paciente y el contacto del laboratorio, complete el tipo de trabajo, los datos dentales opcionales, las fechas y las notas, y pulse **Enviar trabajo**.

## Seguir el estado

Abra **Trabajos de laboratorio** para revisar los pedidos existentes. Use el selector de estado para avanzar por `Enviado`, `En curso`, `Listo`, `Recibido` o `Cancelado`. Al elegir `Recibido` se registra hoy como fecha de recepción; si el pedido pasa a otro estado, esa fecha se borra. Los roles sin permiso de escritura ven el estado como una etiqueta de solo lectura.

## Ver el detalle de un trabajo

Pulse **Detalles** en un trabajo para ver todo lo que se registró: paciente, laboratorio, tipo de trabajo, diente/referencia, impresión, información antagonista, color, estado, fechas de envío, prevista y de recepción, y notas. Los campos vacíos muestran un guion. La vista es de solo lectura; para cambiar el estado use el selector de estado de la lista.
