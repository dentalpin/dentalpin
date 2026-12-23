---
module: reports
screen: production_by_professional
route: /reports/payments/production-by-professional
related_endpoints:
  - GET /api/v1/reports/payments/production-by-professional
related_permissions:
  - reports.budgets.read
related_paths:
  - backend/app/modules/reports/frontend/pages/reports/payments/production-by-professional.vue
last_verified_commit: 871f2457
---

# Producción por profesional

En **Informes → Cobros**, abre **Producción por profesional**. El informe está
disponible para administradores de la clínica.

![Informe de producción con datos sintéticos](../../../../screenshots/reports/production-by-professional-es.png)

1. Elige **Desde** y **Hasta** y pulsa **Consultar**. Se incluyen ambos días
   según la hora de la clínica.
2. Elige un profesional, **Todos los profesionales** o **Sin profesional**.
3. Elige **Ordenar por** (Fecha, Paciente o Importe) y usa la flecha para
   cambiar el sentido. Pulsa **Consultar** para aplicar y guardar la elección
   en la URL. La descarga y la impresión siguen ese orden dentro de cada
   profesional. La impresión indica el criterio y el sentido.
4. Revisa las filas de cada profesional, su subtotal, los subtotales por
   tratamiento y el total del periodo mostrado. Cada fila corresponde a un
   tratamiento realizado o a una sesión completada. Los importes negativos
   aparecen con su signo y se incluyen en la suma.
5. Usa **Exportar CSV** para descargar el detalle filtrado con la referencia
   interna de la ficha. La pantalla y la impresión muestran el nombre del
   paciente. **Imprimir** abre el diálogo del navegador, donde también puedes
   guardar un PDF.

La columna **Factura** muestra el estado de las facturas vinculadas al
tratamiento. Un guion indica que el sistema no encontró un vínculo confirmado.
La producción se toma del importe registrado al realizar el trabajo, incluidos
los descuentos ya aplicados. Las devoluciones y rectificativas no cambian
el total del informe.
