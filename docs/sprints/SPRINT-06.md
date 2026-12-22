# Sprint 06: Planeación y órdenes de producción

## Mandato para Claude

Implementar exactamente este alcance. HMI Lite es un proceso Python separado; Django no lee PLC dentro de peticiones HTTP. React no accede a PostgreSQL ni a PLC. No modificar el logo aprobado. Las dudas de producto se registran antes de codificar.

## Objetivo y resultado de negocio

Crear, importar, validar y liberar órdenes de producción trazables por planta, línea y versión de receta, dejando un contrato estable para entregarlas posteriormente a un SCADA existente o a HMI Lite sin acoplar el núcleo MES a ninguno de ellos.

## Decisiones arquitectonicas cerradas

Registradas en [ADR-0004](../ADR/0004-postgresql-unica-base-transaccional.md); aqui se aplican al alcance del sprint.

- PostgreSQL es la fuente de verdad de InduGestor. SQL Server, Oracle o una base del SCADA son sistemas externos y se atienden mediante adaptadores.
- Hay tres modos de origen: `manual`, `file_import` y, en un sprint posterior, `erp_connector`. TXT, CSV, JSON y XML se resuelven con perfiles declarativos versionados, no con codigo especifico por cliente.
- Hay dos destinos de ejecucion mutuamente excluyentes por planta y linea: `existing_scada` y `hmi_lite`. Una orden no se envia por ambos.
- Si existe SCADA, este conserva la comunicacion con el PLC. InduGestor no escribe tags ni direcciones del PLC y HMI Lite no duplica al SCADA.
- El Sprint 06 define el contrato canonico de despacho y persiste una outbox transaccional, pero no implementa todavia conectores productivos con InTouch, SQL Server, API o PLC. Esos adaptadores consumiran el mismo contrato en el sprint de integracion/ejecucion.
- El SCADA nunca accede a tablas internas. Una futura integracion por base de datos usara una base o esquema dedicado con tablas/vistas de contrato, confirmaciones de entrada y un worker.
- La importacion nunca libera, publica ni ejecuta automaticamente una orden.
- El archivo del ERP es evidencia de la orden, no una receta maestra. Sus componentes se conservan como snapshot de requerimientos de la orden.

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
- Asistente de importacion: seleccionar perfil y archivos, analizar, corregir equivalencias, revisar diferencias y confirmar.
- Administracion de perfiles y sus versiones, mapeos de codigos y secuencias de numeracion.
- Detalle con historial, materiales requeridos y eventos.
- Acciones liberar, retener, reprogramar, cancelar y dividir, sujetas a permisos.
- Vista de conflictos de capacidad y disponibilidad lógica.
- Estado de integracion solo informativo. En este sprint la interfaz muestra unicamente “Pendiente de integración; no transmitida” (o cancelada si la orden se cancela). No existe boton que transmita ni escriba al PLC.

Requisitos comunes: filtros en URL, paginación de servidor, ordenamiento seguro, estados de carga/vacío/error/sin conexión/sin permiso, accesibilidad de teclado, confirmación de acciones críticas y diseño táctil para terminales.

## Modelo de datos

- ProductionOrder: company, plant, order_no (unico por empresa + planta + order_no; el UUID publico es el identificador global), external_ref, product, recipe_version, planned_quantity/uom, produced_quantity, line, priority, planned_start/end, status.
- OrderStatusHistory: from/to, actor, reason, timestamp.
- OrderRequirement snapshot de componentes calculados.
- OrderSplit parent/child relationship y cantidades.
- PlanningConstraint: línea, ventana, capacidad nominal y calendario.
- ImportProfile e ImportProfileVersion inmutable al aprobar; CodeMapping; ImportBatch, ImportFile, StagedOrder, StagedOrderLine e ImportMessage.
- OrderNumberSequence con alcance (`plant` o `company`), prefijo, relleno, siguiente valor y reinicio. Cada planta usa exactamente una secuencia activa: la suya o la de alcance empresa.
- ExecutionOutbox con mensaje canonico, version de contrato, destino logico, estado y clave idempotente. Se crea al liberar cuando la planta tiene configurado un destino, pero ningun adaptador externo lo transmite en este sprint. En el Sprint 06 su estado solo puede ser `pending` o `cancelled` (restriccion en PostgreSQL); `published`, `acknowledged`, `rejected`, reintentos y resultados se agregan en el sprint que implemente el adaptador SCADA/HMI Lite.

Usar UUID público, UTC, Decimal, restricciones e índices de base de datos, snapshots donde el histórico no pueda depender de maestros mutables y eventos append-only donde se exija trazabilidad.

## API y contratos

- /api/v1/production-orders/ CRUD y filtros.
- POST /production-orders/{id}/validate, release, hold, resume, cancel, reschedule, split.
- GET /production-lines/{id}/queue/.
- GET /production-orders/{id}/requirements/.
- GET /planning/conflicts/?plant=&from=&to=.
- /api/v1/import-profiles/ y sus acciones `validate`, `approve`, `retire` y `clone`.
- /api/v1/code-mappings/ y /api/v1/order-number-sequences/.
- POST /api/v1/imports/ para cargar; GET de lote, vista previa y mensajes; POST `confirm` y `cancel`; GET `report.csv`.
- GET /api/v1/production-orders/{id}/execution-message/ para inspeccionar el contrato canonico; no transmite al SCADA.

Cada endpoint debe documentar solicitud, respuesta, permisos, códigos de error, idempotencia, paginación y efectos de auditoría. Operaciones compuestas deben ser transaccionales.

## Reglas de negocio

- Para orden manual, numero generado transaccionalmente por una secuencia configurable. El valor inicial recomendado es alcance por planta, prefijo `OPM-`, relleno de 5 y sin reinicio. No se codifica el año salvo configuracion expresa.
- El numero interno es unico por empresa + planta + `order_no` (restriccion unica en PostgreSQL). Con secuencias por planta, `OPM-00001` puede existir en varias plantas de la misma empresa; la orden se identifica globalmente por su UUID publico y en pantalla siempre junto a su planta. Si una empresa necesita numeracion corporativa, configura una secuencia de alcance empresa y sus numeros no se repiten entre plantas.
- Cambio de secuencias: cada planta tiene exactamente una secuencia efectiva para ordenes (la propia o la corporativa) y nunca consume ambas. Activar, reemplazar o pasar de una secuencia de planta a una corporativa, o al contrario, valida dentro de la misma transaccion que los proximos numeros no colisionen con ordenes existentes de las plantas afectadas; si hay riesgo de colision responde `409` y exige cambiar el prefijo, el siguiente valor o la configuracion. Una secuencia que ya emitio numeros no permite modificar su alcance, prefijo, relleno ni regla de reinicio: se retira y se clona o se crea otra. El cambio es transaccional, bloquea las secuencias y plantas afectadas para que dos activaciones concurrentes no dejen dos secuencias efectivas, y se audita con motivo. Retirar una secuencia no altera ni renumera ordenes historicas.
- Una orden importada conserva el numero externo y recibe ademas numero interno. La unicidad externa es empresa + sistema de origen + numero externo.
- Solo receta aprobada y vigente puede liberarse.
- Una orden importada puede quedar en borrador sin receta; antes de liberar debe enlazar una version aprobada y vigente.
- Los componentes importados mandan para el snapshot de esa orden. Si difieren de la receta se muestra una desviacion y se exige resolucion con motivo; por defecto bloquea la liberacion hasta que un planificador autorizado la acepte. Nunca modifica la receta.
- Cantidad positiva y unidad compatible con producto/receta.
- Estados: draft, planned, released, in_progress, held, completed, cancelled.
- Orden iniciada no cambia producto ni receta; ajustes autorizados crean evento.
- Cancelar o dividir exige motivo; suma de hijas no supera cantidad pendiente.
- Conflictos informan y bloquean solo según política configurable.
- La carga y el analisis no escriben ordenes. Solo la confirmacion crea o actualiza borradores dentro de una transaccion.
- Una importacion nunca modifica una orden liberada, iniciada, terminada o cancelada. El reenvio se clasifica como conflicto.
- Confirmar es idempotente; dos confirmaciones concurrentes no duplican la orden. Los originales se conservan con SHA-256, cifrado en reposo y retencion configurable.
- El perfil usa una lista cerrada de transformaciones y validaciones. No admite codigo, SQL, plantillas ejecutables, expresiones libres ni acceso a red o disco.
- XML se procesa sin DTD, entidades externas, expansion de entidades ni inclusiones. JSON/XML, regex, campos, archivos, filas y tiempo tienen limites globales que un perfil no puede superar.
- Por defecto la confirmacion es atomica. El modo parcial solo puede habilitarse explicitamente en una version aprobada del perfil.
- Quien carga puede confirmar si posee ambos permisos; el control dual de importacion es una politica de empresa configurable, desactivada por defecto.
- Producto, material, unidad, planta o codigo sin equivalencia producen error; la importacion no crea maestros automaticamente.
- Fechas ausentes quedan sin programar y deben completarse antes de pasar a `planned`.
- La tolerancia entre suma de componentes y cantidad procede del perfil; por defecto es cero y el incumplimiento es error.
- La liberacion crea en la misma transaccion un mensaje canonico de ejecucion con snapshot, UUID idempotente y version de contrato, en estado `pending`. No significa que el SCADA lo haya recibido. Cancelar la orden pasa su mensaje no transmitido a `cancelled` en la misma transaccion.

## Permisos y auditoría

- orders.view/create/edit/release/hold/cancel/reschedule/split; imports.view/upload/confirm; import_profiles.view/manage/approve; code_mappings.manage; order_sequences.manage (activar, retirar y clonar secuencias, con motivo).
- Planificador trabaja en plantas asignadas; operador no modifica planificación.
- Liberación y cancelación quedan auditadas.

Registrar actor o fuente, contexto, acción, entidad, estado anterior/posterior permitido, resultado, motivo y correlation_id. No registrar secretos ni payloads industriales sensibles sin redacción.

## Pruebas obligatorias

- Consecutivos bajo concurrencia; el mismo `order_no` en dos plantas de una empresa es valido y en la misma planta lo rechaza PostgreSQL; una secuencia de alcance empresa no repite numeros entre plantas.
- Transicion de secuencias: cambio de planta a corporativa (y al contrario) sin colision; `409` cuando el nuevo espacio de numeracion colisiona con ordenes existentes; inmutabilidad de alcance, prefijo, relleno y reinicio en una secuencia ya utilizada; ordenes historicas con su numero intacto tras retirar la secuencia; dos activaciones concurrentes dejan una sola secuencia efectiva por planta.
- Máquina de estados y transiciones inválidas.
- Vigencia de receta y snapshot de requerimientos.
- División y redondeo de cantidades.
- Detección de conflictos.
- Aislamiento y permisos por planta.
- TXT delimitado y de ancho fijo, CSV, JSON y XML; encabezado/detalle separados y archivo unico.
- Seguridad de XML, limites de profundidad/tamano/filas/campos/regex y rechazo de perfiles ejecutables.
- Vista previa sin escrituras, confirmacion atomica, rollback, modo parcial explicito e idempotencia.
- Duplicados de archivo, orden y linea; reenvio cambiado; confirmaciones concurrentes.
- Equivalencias faltantes, componentes repetidos por posicion/lote y diferencias contra receta.
- Aislamiento de empresa en perfiles, mapeos, lotes, archivos, staging y secuencias.
- Outbox creada atomicamente al liberar en `pending`, cancelada con la orden, sin otros estados posibles en PostgreSQL, contrato versionado y ausencia total de acceso a PLC/SCADA.

Incluir unitarias, API, integración, permisos negativos, concurrencia cuando aplique, build frontend y regresión de flujos anteriores.

## Demostración de aceptación

- Crear, validar y liberar orden.
- Mostrar conflicto de línea y reprogramación.
- Dividir orden y demostrar conservación de cantidades.
- Intentar liberar con receta obsoleta y recibir error claro.
- Importar dos archivos ficticios cabecera/detalle con componentes repetidos, revisar la vista previa y confirmar.
- Importar un JSON o CSV de otra empresa mediante un perfil diferente sin cambiar codigo.
- Reprocesar el mismo archivo y demostrar que no duplica ordenes.
- Liberar una orden y mostrar el mensaje canonico que podra consumir InTouch o HMI Lite, dejando claro que aun no se transmitio.

La demostración debe partir de datos semilla documentados y entregar evidencia de pruebas.

## Fuera de alcance

- Optimización avanzada APS y promesa de entrega.
- Compras o MRP completo.
- Ejecución real de lote.
- Conexion productiva con SAP, carpetas vigiladas, SFTP, API, ODBC o middleware (Sprint 15).
- Adaptador productivo de SCADA, tablas/vistas SQL Server, lectura de acuses y comunicacion con PLC.
- Cambiar o crear recetas y maestros durante una importacion.

## Trabajo exacto por sesión

1. **Sesión 1:** Cerrar modelo, estados, consecutivos, contrato canonico y reglas de liberacion.
2. **Sesión 2:** Implementar orden, historial, snapshot de requerimientos y outbox sin transmisor.
3. **Sesión 3:** Implementar perfiles versionados, equivalencias, almacenamiento seguro y parsers.
4. **Sesión 4:** Implementar staging, vista previa, confirmacion, idempotencia y reportes.
5. **Sesión 5:** Implementar transiciones, cola y conflictos basicos; construir UI y permisos.
6. **Sesión 6:** Completar concurrencia, seguridad, volumen, E2E y demostracion de aceptacion.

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

