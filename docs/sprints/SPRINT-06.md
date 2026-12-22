# Sprint 06: Planeación y órdenes de producción

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Convertir demanda autorizada en órdenes ejecutables, programadas y trazables por planta, línea y versión de receta.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Planificador crea y programa órdenes con prioridad y fechas.
- Supervisor libera, retiene o cancela órdenes con motivo.
- Operador consulta la cola válida de su línea.
- Auditor reconstruye cambios de cantidad, receta, línea y estado.

## Pantallas y experiencia

- Tablero de órdenes con filtros, calendario y cola por línea.
- Formulario de orden: producto, receta, cantidad, unidad, fechas, línea, prioridad y referencia externa.
- Detalle con historial, materiales requeridos y eventos.
- Acciones liberar, retener, reprogramar, cancelar y dividir, sujetas a permisos.
- Vista de conflictos de capacidad y disponibilidad lógica.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- ProductionOrder: company, plant, order_no, external_ref, product, recipe_version, planned_quantity/uom, produced_quantity, line, priority, planned_start/end, status.
- OrderStatusHistory: from/to, actor, reason, timestamp.
- OrderRequirement snapshot de componentes calculados.
- OrderSplit parent/child relationship y cantidades.
- PlanningConstraint: línea, ventana, capacidad nominal y calendario.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- /api/v1/production-orders/ CRUD y filtros.
- POST /production-orders/{id}/validate, release, hold, resume, cancel, reschedule, split.
- GET /production-lines/{id}/queue/.
- GET /production-orders/{id}/requirements/.
- GET /planning/conflicts/?plant=&from=&to=.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Número consecutivo único por planta y año, generado transaccionalmente.
- Solo receta aprobada y vigente puede liberarse.
- Cantidad positiva y unidad compatible con producto/receta.
- Estados: draft, planned, released, in_progress, held, completed, cancelled.
- Orden iniciada no cambia producto ni receta; ajustes autorizados crean evento.
- Cancelar o dividir exige motivo; suma de hijas no supera cantidad pendiente.
- Conflictos informan y bloquean solo según política configurable.

## Permisos y auditoría

- orders.view/create/edit/release/hold/cancel/reschedule/split.
- Planificador trabaja en plantas asignadas; operador no modifica planificación.
- Liberación y cancelación quedan auditadas.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Consecutivos bajo concurrencia.
- Máquina de estados y transiciones inválidas.
- Vigencia de receta y snapshot de requerimientos.
- División y redondeo de cantidades.
- Detección de conflictos.
- Aislamiento y permisos por planta.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Crear, validar y liberar orden.
- Mostrar conflicto de línea y reprogramación.
- Dividir orden y demostrar conservación de cantidades.
- Intentar liberar con receta obsoleta y recibir error claro.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Fuera de alcance

- Optimización avanzada APS y promesa de entrega.
- Compras o MRP completo.
- Ejecución real de lote.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar estados, consecutivos y reglas de liberación.
2. **Sesión 2:** Implementar orden, historial y requerimientos snapshot.
3. **Sesión 3:** Implementar transiciones y acciones compuestas.
4. **Sesión 4:** Implementar cola, calendario y conflictos básicos.
5. **Sesión 5:** Construir UI, permisos, concurrencia y pruebas.
6. **Sesión 6:** Demostración de ciclo de planeación y aceptación.

## Criterio de terminado

- Historias, reglas, permisos y errores demostrados.
- Migraciones verificadas desde base limpia.
- Pruebas y CI aprobados.
- API/OpenAPI y documentación actualizados.
- Sin secretos ni datos reales.
- Sin hallazgos críticos de arquitectura, seguridad o accesibilidad.
- Aceptación expresa del orquestador.

## Formato de entrega de Claude

1. Resumen y alcance completado.
2. Archivos, migraciones y endpoints.
3. Supuestos y decisiones.
4. Pruebas ejecutadas con resultados.
5. Guion y evidencia de demostración.
6. Riesgos, deuda y fuera de alcance.

