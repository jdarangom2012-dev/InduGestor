# Sprint 09: Calidad en proceso y liberación

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Definir planes de control, capturar resultados y gobernar bloqueo o liberación de lotes con evidencia.

## Dependencias de entrada

- Sprints anteriores aceptados.
- Contexto organizacional, permisos y auditoría reutilizados.
- Contratos bajo /api/v1 y errores normalizados.
- Datos de prueba ficticios y reproducibles.

## Historias de usuario

- Calidad define especificaciones por producto y etapa.
- Inspector registra muestras y resultados.
- Supervisor bloquea o libera lote con decisión trazable.
- Producción visualiza restricciones sin alterar resultados.

## Pantallas y experiencia

- Planes de calidad y versiones.
- Parámetros, métodos, unidades, límites y frecuencia.
- Bandeja de inspecciones pendientes.
- Captura de muestra y resultados con evidencias.
- Detalle de lote, desviaciones y decisión.
- No conformidades y acciones básicas.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- QualityPlan/Version con producto, etapa, vigencia y estado.
- QualityParameter: code, method, data_type, target/min/max, uom, required.
- Inspection: batch/run, plan snapshot, sampling_time, inspector, status.
- InspectionResult: parameter snapshot, numeric/text/boolean value, conformity.
- QualityDecision: status pending/released/blocked/conditionally_released, actor, reason.
- NonConformance: code, severity, description, disposition, status.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- /api/v1/quality-plans/ CRUD, submit, approve, obsolete.
- /api/v1/inspections/ create, results, complete.
- POST /batches/{id}/quality-decision/.
- /api/v1/non-conformances/ CRUD y acciones.
- GET /quality/pending/?plant=&line=.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Plan aprobado es inmutable; inspección guarda snapshot.
- Tipos de resultado se validan según parámetro.
- Conformidad automática por límites, con revisión humana cuando corresponda.
- Lote bloqueado no se consume ni despacha sin excepción explícita.
- Liberación exige resultados requeridos completos y permiso.
- Decisiones no se sobrescriben; nuevas decisiones crean historial.
- Evidencias se validan por tipo/tamaño y se analizan de forma segura.

## Permisos y auditoría

- quality.design_plan, approve_plan, inspect, decide, override_block y view.
- Producción consulta; calidad modifica.
- Liberación condicional y override requieren motivo y rol especial.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Límites inclusivos/exclusivos y precisión.
- Resultados por tipo.
- Plan snapshot e inmutabilidad.
- Bloqueo integrado con consumo.
- Decisiones concurrentes.
- Archivos inválidos y permisos.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Crear y aprobar plan.
- Generar inspección para lote y registrar resultados.
- Bloquear por resultado fuera de rango.
- Corregir mediante nueva muestra y liberar con historial.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Ajustes de la matriz funcional (ADR-0005)

- **Reglas de secuencia y contaminación cruzada**: `SequenceRule` por empresa y, opcionalmente, por línea, con origen (receta o material) y destino (receta). Acción: `block` o `require_cleaning`.
- La regla se evalúa contra la última ejecución completada o abortada de la línea.
- En la cola de órdenes del Sprint 06 se muestra un aviso. Al iniciar una ejecución del Sprint 07, `block` responde `409 sequence_restricted`. `require_cleaning` exige registrar antes una limpieza (`CleaningRecord`: línea, tipo, inicio, fin, responsable, observación).
- La regla queda en el snapshot de la ejecución y en la auditoría. Las reglas se versionan y nunca se borran.
- Se implementa en el punto de extensión de inicio que deja el Sprint 07.
- Pruebas: regla por receta y por material, alcance por línea, limpieza registrada y vencida, y concurrencia entre dos inicios.

## Decisiones de producto (aprobadas por Juan, 2026-12-23)

1. **Etapas.** En proceso (durante la ejecución o por bache) y producto terminado (el lote producido). La inspección de materia prima en la recepción queda fuera de este sprint.
2. **Muestreo.** El plan fija la frecuencia: una vez por lote, cada N baches, cada X minutos de ejecución o manual. La bandeja de pendientes se calcula al consultar; no hay proceso en segundo plano.
3. **Lote pendiente.** El lote producido entra al inventario en cuarentena. Liberado pasa a disponible y bloqueado a bloqueado. Una política por planta permite consumir lotes pendientes; por defecto no.
4. **Fuera de rango.** El resultado es no conforme automáticamente. Un parámetro crítico bloquea el lote de inmediato; si no es crítico, queda para revisión humana. Una muestra nueva conforme no libera el lote por sí sola.
5. **Tipos de resultado.** Numérico (límites inclusivos o exclusivos, con unidad), sí o no, texto y lista de opciones.
6. **Evidencias.** PDF, JPG y PNG hasta 10 MB, guardadas en el servidor. Se valida el tipo real del archivo, no solo la extensión. Sin antivirus.
7. **Quién decide.** Calidad registra, bloquea y libera. La liberación condicional y la anulación de un bloqueo exigen motivo y un permiso especial (`quality.override_block`), que tienen el Administrador corporativo y el nuevo rol «Jefe de calidad».
8. **No conformidades.** Severidad menor, mayor o crítica. Disposición reproceso, desecho, uso con condición o devolución al proveedor. Estado abierta, en tratamiento o cerrada.

**Reglas de secuencia.** Una limpieza exigida es una limpieza registrada en la línea después de la última ejecución y antes del nuevo inicio. La regla puede fijar, opcionalmente, cuántas horas vale la limpieza.

## Fuera de alcance

- LIMS completo y calibración de instrumentos.
- Control estadístico avanzado.
- Firma regulatoria.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar etapas, estados y política de muestreo.
2. **Sesión 2:** Implementar planes, versiones y parámetros.
3. **Sesión 3:** Implementar inspecciones y resultados.
4. **Sesión 4:** Implementar decisiones y no conformidades.
5. **Sesión 5:** Construir UI, integración de bloqueos y pruebas.
6. **Sesión 6:** Demostración de calidad y aceptación.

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

