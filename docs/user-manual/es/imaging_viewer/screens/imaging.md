---
module: imaging_viewer
screen: imaging
route: /imaging
related_endpoints:
  - GET /api/v1/imaging_viewer/patients/{patient_id}/studies
  - GET /api/v1/imaging_viewer/studies/{study_id}
  - GET /api/v1/imaging_viewer/studies/{study_id}/render
  - POST /api/v1/imaging_viewer/rvg/imports/approve-batch
  - GET /api/v1/imaging_viewer/studies/{study_id}/roi-stats
related_permissions:
  - imaging_viewer.studies.read
  - imaging_viewer.rvg.write
related_paths:
  - backend/app/modules/imaging_viewer/router.py
  - backend/app/modules/imaging_viewer/frontend/pages/imaging/index.vue
  - backend/app/modules/imaging_viewer/frontend/components/AnnotationPanel.vue
last_verified_commit: dac768d3743a164a46ca0173dca59658cacbca1a
screenshots: []
---

# Imagen

La página de imagen lista los estudios DICOM visibles de un paciente.
Elige un paciente en la cabecera (o abre `/imaging?patient_id=...`
desde la ficha del paciente); al seleccionar un estudio se muestra su
imagen con anotaciones encima. Mientras se resuelve el paciente, el
selector muestra carga; un id irresoluble dice "Paciente desconocido",
nunca un UUID. Las fechas salen en el idioma de la clínica y cada
botón de borrar anotación tiene nombre accesible. Al lanzar un escaneo
manual de la carpeta RVG se muestra un resumen (escaneados / nuevos /
autoaprobados / fallidos). La cola RVG tiene
pestañas por estado (pendientes / aprobadas / rechazadas / fallidas)
con conteos en vivo; las acciones solo se muestran en pendientes y las
fallidas muestran su error. Las filas pendientes tienen casillas de
selección con un control de seleccionar todo, y dos acciones por
lote que reflejan los botones de fila: aprobar la selección por la
sugerencia de cada fila, o aprobar la selección para el paciente
elegido en la cabecera. El lote se ejecuta fila a fila: una fila ya
decidida o con archivo fuente ausente se reporta por su nombre
mientras las aprobadas se mantienen, y un aviso indica cuántas se
aprobaron. Debajo de la cola de
importación se listan las identidades de sensor vinculadas con el nombre
del paciente, con acción para desvincular un emparejamiento DICOM erróneo.

## Visor

La imagen se genera en el servidor (con ventana aplicada) desde el
archivo de la propia clínica. Si un estudio no se puede mostrar, la
página lo indica en lugar de mostrar una imagen rota.

Al borrar el archivo del que se indexó un estudio (en los documentos del
paciente), el estudio y sus anotaciones se archivan y salen de la lista.

Al archivar un paciente se archivan sus estudios y anotaciones; al
restaurarlo vuelven. Los estudios y anotaciones que archivó usted, o cuyo
archivo borró, siguen archivados.

## Estadísticas ROI

La herramienta "Estadísticas ROI" está disponible sin permiso de
escritura: arrastra un rectángulo sobre la imagen y el panel muestra las
estadísticas de píxel (media, desviación típica poblacional, mínimo, máximo y
recuento de píxeles) en los valores nativos del estudio - valores de
medida que no cambian con la ventana de visualización, no los grises de
pantalla. Un estudio que no se pueda decodificar da el mismo rechazo y
remedio que el render. El rectángulo es transitorio: desaparece al
cambiar de herramienta o de estudio y no se guarda nada.

Los estudios mostrados aquí son solo una ayuda visual — nunca un
diagnóstico.
