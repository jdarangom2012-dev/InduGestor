# Sprint 07: Ejecución, lotes y terminal de planta

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Ejecutar órdenes liberadas desde una interfaz táctil, registrando lotes, turno, operador y eventos sin perder trazabilidad.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Operador inicia una orden asignada a su línea.
- Operador pausa y reanuda con causa autorizada.
- Supervisor registra producción buena, rechazo y cierre.
- Auditor consulta la secuencia exacta de eventos.

## Pantallas y experiencia

- Terminal por línea con cola, orden activa y acciones grandes.
- Selección/confirmación de operador y turno.
- Inicio de lote y visualización de receta aprobada en solo lectura.
- Registro de cantidades, observaciones, pausa, reanudación y cierre.
- Resumen de lote y desviaciones antes de confirmar cierre.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- ProductionRun: order, line, batch_no, shift, status, started/ended, operators.
- ExecutionEvent append-only: type, timestamp, actor/source, payload, correlation.
- ProductionDeclaration: good_qty, rejected_qty, rework_qty, uom, reason.
- RunPause: reason_code, start/end, comment.
- Batch: code, product, recipe snapshot, manufacturing/expiry date, quality_status.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- GET /api/v1/terminals/{line}/state/.
- POST /production-orders/{id}/start-run/.
- POST /production-runs/{id}/pause, resume, declare, complete, abort.
- GET /production-runs/{id}/timeline/.
- POST /production-runs/{id}/operators/.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Una línea tiene máximo una ejecución activa salvo configuración aprobada.
- Inicio bloquea snapshot de orden, receta, línea y turno.
- Eventos son append-only y usan hora del servidor; hora del dispositivo se conserva como metadato.
- Cantidad declarada no puede ser negativa; corrección crea evento compensatorio.
- Completar exige resolver pausas abiertas y campos obligatorios.
- Abortar requiere supervisor y motivo; no elimina eventos.
- Botones previenen doble envío mediante idempotency key.

## Permisos y auditoría

- execution.operate_line, supervise, correct_declaration, abort y view_timeline.
- Operador limitado a líneas asignadas.
- Correcciones y abortos requieren permiso reforzado.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Doble inicio concurrente.
- Idempotencia de acciones repetidas.
- Pausa/reanudación y cruce de turno.
- Declaraciones y compensaciones.
- Cierre con validaciones pendientes.
- Usabilidad táctil y recuperación tras recarga.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Iniciar orden, producir, pausar, reanudar y cerrar lote.
- Recargar navegador sin perder estado.
- Enviar doble clic y demostrar una sola acción.
- Mostrar timeline completo y permisos de operador.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Fuera de alcance

- Lectura automática PLC, consumos e inventario.
- Firma electrónica regulada.
- Modo offline del terminal MES; HMI offline se cubre después.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar flujo de terminal y eventos.
2. **Sesión 2:** Implementar Run, Batch y snapshots.
3. **Sesión 3:** Implementar acciones idempotentes y timeline.
4. **Sesión 4:** Implementar declaraciones, correcciones y cierre.
5. **Sesión 5:** Construir terminal táctil y pruebas E2E.
6. **Sesión 6:** Simular turno completo y aceptar.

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

