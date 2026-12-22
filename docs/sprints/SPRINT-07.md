# Sprint 07: Ejecución, lotes y terminal de planta

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Ejecutar manualmente órdenes liberadas desde una interfaz táctil, registrando lotes, turno, operadores, cantidades y eventos sin perder trazabilidad, sin comunicarse con el PLC ni competir con un SCADA o HMI Lite.

## Decisiones arquitectónicas cerradas

- Este sprint implementa solamente el modo `manual_terminal`: el operador declara en InduGestor lo ocurrido en planta. Ninguna acción escribe tags, direcciones, registros o comandos en un PLC.
- Cada línea tiene un único propietario de ejecución efectivo: `manual_terminal`, `existing_scada` o `hmi_lite`. La terminal solo permite operar cuando el modo es `manual_terminal`.
- La ausencia de un `ExecutionRoute` activo en Sprint 06 significa `manual_terminal`. Una ruta `existing_scada` o `hmi_lite` significa control externo. Cambiar el modo con una ejecución abierta responde `409 active_run`. El bloqueo se aplica tanto en los servicios de ejecución como en la administración de rutas: crear, activar, desactivar o cambiar el destino de una línea con una ejecución abierta responde `409 active_run`.
- En una línea `existing_scada` o `hmi_lite`, este sprint permite consultar orden, lote y timeline, pero toda acción manual responde `409 execution_owned_externally`. Los eventos automáticos llegarán mediante un futuro adaptador.
- `ProductionOrder` conserva la planeación; `ProductionRun` representa una ejecución real. Una orden puede generar varias ejecuciones o lotes, pero solo una ejecución no terminal por orden a la vez.
- Cada `ProductionRun` corresponde exactamente a un `Batch`. Para producir otro lote se crea otra ejecución de la misma orden por la cantidad pendiente.
- Lote y bache son distintos (ADR-0005). El lote (`Batch`) es la unidad de trazabilidad. El bache o cochada es un ciclo del equipo dentro de la ejecución, numerado con `cycle_no`. Solo existe en líneas con modo de ejecución `cycles`; en líneas `continuous` no hay baches. Este sprint agrega al Sprint 04 la capacidad por ciclo del equipo y el modo de ejecución de la línea, con migraciones nuevas y valor por omisión `continuous`, sin cambiar el comportamiento de las líneas existentes.
- El estado de la orden y el de la ejecución se actualizan dentro de la misma transacción. No se simulan estados del SCADA ni se cambian mensajes de outbox del Sprint 06.
- No se descuentan inventarios ni se calculan consumos reales. Los materiales y la receta se muestran desde snapshots de la orden.
- Las cantidades se declaran como movimientos append-only. Una corrección agrega un movimiento compensatorio relacionado con el original; nunca lo sobrescribe.
- La hora oficial es la del servidor en UTC. La hora del dispositivo puede conservarse como dato no confiable y nunca decide el orden de eventos.
- Toda acción mutable usa `Idempotency-Key`, con alcance usuario + operación + recurso, y conserva la respuesta para repetición segura.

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
- Supervisor reasigna operadores y corrige declaraciones sin alterar el historial.
- Usuario de una línea controlada por SCADA consulta el estado, pero no puede ejecutar acciones manuales.

## Pantallas y experiencia

- Terminal por línea con cola, orden activa y acciones grandes.
- Selección/confirmación de operador y turno.
- Inicio de lote y visualización de receta aprobada en solo lectura.
- Registro de cantidades, observaciones, pausa, reanudación y cierre.
- En líneas por baches, bache en curso y baches declarados frente a planeados.
- Resumen de lote y desviaciones antes de confirmar cierre.
- Indicador permanente del modo de ejecución. En SCADA/HMI Lite muestra «Control externo; solo consulta».
- Estado de conectividad con el servidor sin afirmar conexión con PLC o SCADA.
- Componente moderno de progreso para operaciones largas. En la carga de órdenes muestra porcentaje real solo durante la transferencia HTTP y después un stepper indeterminado («Validando», «Analizando») hasta mostrar la vista previa o los errores. No muestra porcentajes ficticios durante etapas sin avance medible.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- ProductionRun: order, line, batch_no, shift, status, started/ended, operators, execution_mode y planned_cycles (snapshot; nulo en líneas continuas).
- ExecutionEvent append-only: type, timestamp, actor/source, payload, correlation.
- ProductionDeclaration: good_qty, rejected_qty, rework_qty, uom, reason, cycle_no (obligatorio en líneas por baches, nulo en continuas).
- RunPause: reason_code, start/end, comment.
- Batch: code, product, recipe snapshot, manufacturing/expiry date, quality_status.
- RunOperatorAssignment: run, user, role, assigned_from/to, assigned_by.
- ExecutionIdempotency: key hash, user, operation, resource, request hash, response/status, expiry.
- ExecutionReason: company, category (`pause`, `reject`, `rework`, `abort`, `correction`), code, name, requires_comment, active.
- ExecutionPolicy: company, short-close tolerance, overproduction tolerance, allow_external_batch_code.
- BatchNumberSequence: plant, prefix, padding, next value and reset policy; transactional and concurrency-safe.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

### Estados

- `ProductionRun`: `running`, `paused`, `completed`, `aborted`. `start-run` crea la ejecución directamente en `running`.
- La primera ejecución de una orden exige la orden en `released`. Una ejecución posterior admite la orden en `in_progress`, siempre que tenga cantidad pendiente y no exista otra ejecución abierta de esa orden.
- Transiciones: `running → paused|completed|aborted`; `paused → running|aborted`.
- `completed` y `aborted` son finales e inmutables.
- Una orden pasa de `released` a `in_progress` al iniciar su primera ejecución. Al completar una ejecución:
  - si la producción buena neta alcanza la cantidad planeada, la orden pasa a `completed` en la misma transacción;
  - si queda cantidad pendiente, la orden permanece `in_progress` y puede iniciar otro lote con una nueva ejecución.
- `ProductionOrder.produced_quantity` es la suma neta de declaraciones buenas; rechazo y reproceso se informan pero no satisfacen por sí solos la cantidad planeada.
- Abortar una ejecución mueve atómicamente la orden de `in_progress` a `held`. El aborto nunca cancela automáticamente la orden.
- Desde `held`, el supervisor puede reanudar la orden hacia `planned` para volver a liberarla, o cancelarla mediante la acción existente de órdenes del Sprint 06, con su motivo.

### Snapshots obligatorios al iniciar

- Empresa, planta, área, línea, orden y números internos/externos.
- Producto, cantidad/unidad y versión/hash de receta.
- Requerimientos/componentes de la orden.
- Turno calculado y zona horaria de la planta.
- Modo de ejecución efectivo y operadores iniciales.
- Modo de la línea (`continuous` o `cycles`), capacidad por ciclo del equipo y baches planeados.

Los snapshots son inmutables. Cambios posteriores en maestros, receta, turno u orden no reescriben una ejecución iniciada.

## API y contratos

- GET /api/v1/terminals/{line}/state/.
- POST /production-orders/{id}/start-run/.
- POST /production-runs/{id}/pause, resume, declare, complete, abort.
- GET /production-runs/{id}/timeline/.
- POST /production-runs/{id}/operators/.
- POST /production-runs/{id}/handover/ para confirmar el cambio de turno y el equipo de operadores.
- GET/POST /api/v1/execution-reasons/ para administrar causas corporativas.
- GET /api/v1/production-orders/{id}/runs/ y GET /api/v1/batches/.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

Las acciones mutables de ejecución requieren `Idempotency-Key`. Repetir la misma clave con el mismo cuerpo devuelve la respuesta original; reutilizarla con otro cuerpo responde `409 idempotency_conflict`. Una acción sin cabecera responde `400 idempotency_key_required`.

## Reglas de negocio

- Una línea tiene máximo una ejecución activa. Ampliar este límite requiere una decisión arquitectónica posterior.
- Inicio bloquea snapshot de orden, receta, línea y turno.
- Eventos son append-only y usan hora del servidor; hora del dispositivo se conserva como metadato.
- Una declaración normal contiene cantidades mayores o iguales a cero y al menos una positiva. Las correcciones siguen la regla de compensación descrita abajo.
- Completar exige resolver pausas abiertas y campos obligatorios.
- Abortar requiere supervisor y motivo; no elimina eventos.
- Botones previenen doble envío mediante idempotency key.
- Solo se inicia una orden de la misma línea de la terminal, con cantidad pendiente y sin otra ejecución abierta de la orden ni de la línea. La primera ejecución exige la orden en `released`; las siguientes, la orden en `in_progress`.
- El inicio bloquea orden, línea y ejecuciones abiertas para impedir doble inicio concurrente.
- El turno se determina con la hora del servidor y la zona horaria de la planta. Si no existe uno vigente, el inicio responde `409 no_active_shift`; un supervisor puede seleccionar explícitamente un turno válido, dejando motivo y auditoría.
- Un turno que cruza medianoche pertenece a la fecha local en la que comenzó. El cambio de turno no cierra el lote automáticamente; registra un evento y deja un handover pendiente, que se resuelve confirmando el nuevo turno y el equipo de operadores con `POST /production-runs/{id}/handover/`. Con handover pendiente:
  - `declare`, `complete`, `resume`, las correcciones y los cambios ordinarios de operadores responden `409 handover_required`.
  - `pause` siempre está permitida para un operador asignado a la ejecución.
  - `abort` siempre está permitido para un supervisor con `execution.abort`, causa y motivo.
  - Consultar estado, timeline y resumen nunca se bloquea.
  - `handover` permanece disponible para el supervisor o un usuario autorizado y establece el nuevo turno y equipo.
  - Si la ejecución ya estaba pausada al cambiar el turno, no puede reanudarse hasta completar el handover.
  - Pausar o abortar con handover pendiente registra expresamente en el evento que existía un relevo pendiente.
- Código de lote generado por una secuencia configurable por planta. Valor inicial recomendado: `LOT-00001`, sin reinicio. Se admite código externo manual si la política de empresa lo permite y es único por empresa + planta.
- Una orden puede ejecutarse en varios lotes. Cada categoría mantiene un neto no negativo. La cantidad buena neta no supera la cantidad asignada más la tolerancia corporativa; rechazo y reproceso se registran aparte y no reducen el pendiente de producto bueno.
- La cantidad asignada a una ejecución es positiva y no supera el pendiente de la orden. Completar normalmente exige que la cantidad buena neta alcance lo asignado. Un supervisor puede cerrar corto dentro de la tolerancia aprobada o con desviación y motivo explícitos; el faltante permanece pendiente en la orden.
- Declaraciones y correcciones:
  - Una declaración normal registra `good_qty`, `rejected_qty` y `rework_qty` mayores o iguales a cero, con al menos una positiva.
  - Una corrección puede contener movimientos positivos o negativos. Referencia obligatoriamente una declaración previa de la misma ejecución y exige `execution.correct_declaration` y motivo.
  - Ninguna corrección puede dejar negativo el acumulado de ninguna categoría de la ejecución.
  - La declaración original permanece inmutable; la corrección es un registro nuevo y append-only.
- Todas las cantidades usan unidades compatibles con la orden y se normalizan a su unidad para validar límites. No se permite conversión entre dimensiones.
- Baches en líneas `cycles`:
  - Al iniciar, `planned_cycles` = cantidad asignada ÷ capacidad por ciclo, redondeado hacia arriba. Sin capacidad configurada, el inicio responde `409 cycle_capacity_missing`. La capacidad se convierte a la unidad de la cantidad asignada con las conversiones del Sprint 03; si las dimensiones no son compatibles, el inicio responde `409 cycle_capacity_incompatible_uom`.
  - Cada declaración normal lleva `cycle_no` entre 1 y `planned_cycles`. Puede haber varias declaraciones del mismo bache; PostgreSQL impide un `cycle_no` fuera de rango o nulo en una línea por baches con un trigger de restricción que compara contra `execution_mode` y `planned_cycles` de la ejecución, porque un CHECK no puede leer otra tabla. `execution_mode` y `planned_cycles` no cambian después del inicio.
  - Una corrección referencia una declaración y conserva su `cycle_no`.
  - El resumen muestra baches con declaración frente a planeados. Completar no exige declarar todos los baches; el cierre corto sigue las reglas de cantidad y tolerancia.
  - En líneas `continuous`, enviar `cycle_no` responde `400`.
- Punto de extensión al iniciar: `start-run` consulta las restricciones de inicio registradas dentro de la misma transacción. En este sprint no hay ninguna registrada; el Sprint 09 agrega las reglas de secuencia y contaminación cruzada sin cambiar este contrato.
- Pausar exige causa activa; reanudar cierra exactamente una pausa abierta. PostgreSQL impide más de una pausa abierta por ejecución.
- Completar exige ejecución en curso, sin pausa abierta, al menos una declaración, cantidades netas no negativas, campos obligatorios del lote y resumen confirmado.
- `manufacturing_date` se deriva de la fecha local de inicio, salvo corrección supervisada con motivo. `expiry_date` es opcional y no se inventa sin política aprobada de vida útil.
- Calidad inicial del lote: `pending`. La liberación o rechazo de calidad pertenece al sprint de Calidad; aquí solo se consulta.
- Abortar exige supervisor, causa y comentario cuando la causa lo requiera. Conserva lote, declaraciones, pausas y eventos.
- Los eventos tienen secuencia monotónica por ejecución asignada bajo bloqueo; `created_at` y UUID no sustituyen esa secuencia.
- Los payloads tienen esquema versionado y lista cerrada por tipo. React no puede enviar JSON arbitrario para guardarlo como evento.
- Progreso de la carga de órdenes. El importador del Sprint 06 analiza de forma síncrona y no publica progreso interno; este sprint no lo cambia:
  - Se muestra porcentaje real únicamente durante la transferencia HTTP.
  - Después se muestra un stepper indeterminado: «Validando» y «Analizando».
  - Al terminar se muestra la vista previa o los errores.
  - Si la respuesta se pierde por una recarga, la pantalla consulta los lotes recientes y reconcilia por usuario, archivos/SHA-256 y fecha. Si el servidor completó la carga, abre el lote encontrado; si no existe, permite reintentar. La protección de duplicados del Sprint 06 evita crear dos órdenes.
  - No se agregan worker, SSE ni progreso porcentual ficticio.

## Permisos y auditoría

- execution.operate_line, supervise, correct_declaration, abort y view_timeline.
- execution.manage_reasons y execution.assign_operators.
- `execution.operate_line` tiene alcance de planta, con el `RoleAssignment` existente. No se agrega un nuevo alcance de autorización por línea.
- Al iniciar, el operador queda asignado a la ejecución; después solo los operadores asignados a esa ejecución pueden operarla. Un supervisor puede agregar o retirar operadores con vigencia, sin borrar el historial.
- Correcciones y abortos requieren permiso reforzado.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Doble inicio concurrente.
- Idempotencia de acciones repetidas.
- Pausa/reanudación y cruce de turno.
- Handover pendiente:
  1. `declare`, `complete` y `resume` responden `409 handover_required`.
  2. `pause` sigue disponible para un operador asignado.
  3. `abort` supervisado sigue disponible.
  4. Las consultas de estado, timeline y resumen siguen disponibles.
  5. Después del handover, las operaciones normales vuelven a funcionar.
- Declaraciones y compensaciones.
- Cierre con validaciones pendientes.
- Usabilidad táctil y recuperación tras recarga.
- Terminal manual bloqueada en líneas `existing_scada` y `hmi_lite`.
- Estados de orden y ejecución actualizados atómicamente.
- Una sola ejecución activa por línea y por orden bajo concurrencia.
- Secuencia monotónica de eventos bajo concurrencia.
- Idempotencia: repetición, cuerpo diferente, usuario diferente, expiración y solicitudes simultáneas.
- Turnos normales, cruce de medianoche, hueco sin turno y cambio durante un lote.
- Unidades convertibles, dimensión incompatible, redondeo y tolerancia.
- Baches: cálculo de baches planeados con redondeo, capacidad faltante (`409 cycle_capacity_missing`), unidad incompatible (`409 cycle_capacity_incompatible_uom`), intento de cambiar `planned_cycles` después del inicio, `cycle_no` fuera de rango o nulo rechazado por API y por SQL directo, `cycle_no` en línea continua rechazado, corrección que conserva el bache y cierre corto con baches sin declarar.
- Punto de extensión: una restricción de inicio registrada en la prueba bloquea `start-run` dentro de la transacción; sin restricciones el inicio no cambia.
- Lotes múltiples para una orden y consecutivo de lote concurrente.
- Corrección compensatoria sin editar ni borrar la declaración original; rechazo de una corrección que deja negativo un acumulado; declaración normal con cantidad negativa o todas en cero rechazada.
- Segunda ejecución de una orden `in_progress` con pendiente; orden `completed` al alcanzar la cantidad planeada.
- Aborto: la orden pasa a `held`; reanudación a `planned` y cancelación desde `held`.
- Cambio de `ExecutionRoute` con ejecución abierta bloqueado desde ejecución y desde la administración de rutas.
- Integridad por SQL directo: transiciones, snapshots, eventos/declaraciones append-only, una pausa abierta y relaciones de empresa/planta/línea.
- Progreso de importación: porcentaje de subida, transición a análisis indeterminado, resultado final, error recuperable, reconciliación tras recarga (lote encontrado y reintento sin duplicar) y accesibilidad con `aria-live`/`progressbar`.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Iniciar orden, producir, pausar, reanudar y cerrar lote.
- Producir un lote en una línea por baches, declarando por bache y mostrando baches declarados frente a planeados.
- Recargar navegador sin perder estado.
- Enviar doble clic y demostrar una sola acción.
- Mostrar timeline completo y permisos de operador.
- Intentar operar una línea configurada para SCADA y recibir `409 execution_owned_externally`.
- Cruzar un cambio de turno sin perder la ejecución ni el lote.
- Corregir una declaración con movimiento compensatorio y mostrar ambos eventos.
- Cargar una orden y demostrar el progreso de subida, análisis y llegada a la vista previa; recargar durante el análisis y recuperar el lote o reintentar sin doble creación.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Fuera de alcance

- Lectura automática PLC, consumos e inventario.
- Firma electrónica regulada.
- Modo offline del terminal MES; HMI offline se cubre después.
- Recepción de eventos desde SCADA/HMI Lite y cualquier worker o adaptador de ejecución.
- Transmisión, acuses o cambios de estado de la outbox del Sprint 06.
- Consumos reales de materiales, genealogía, inventarios y reservas.
- Decisiones de liberación o rechazo de Calidad.
- OEE, paros analíticos y mantenimiento.

## Trabajo exacto por sesión

1. **Sesión 1:** Cerrar máquina de estados, propiedad de ejecución, turnos, lotes, cantidades e idempotencia.
2. **Sesión 2:** Implementar Run, Batch, operadores, causas, snapshots e integridad PostgreSQL.
3. **Sesión 3:** Implementar inicio, pausa, reanudación, aborto, timeline e idempotencia.
4. **Sesión 4:** Implementar declaraciones append-only, compensaciones, validaciones y cierre.
5. **Sesión 5:** Construir terminal táctil, consulta en modo externo, accesibilidad y recuperación tras recarga.
6. **Sesión 6:** Completar concurrencia, volumen, permisos, E2E y demostración de turno completo.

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

