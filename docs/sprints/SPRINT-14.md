# Sprint 14: Escritura segura y sincronización offline

## Mandato para Claude

Este documento es el contrato de ejecución. No modificar el logo aprobado ni las fronteras: Django gestiona MES, React presenta la experiencia, PostgreSQL es la fuente central y HMI Lite Python es el único componente que conversa con PLC. Cualquier cambio estructural requiere ADR y aprobación.

## Objetivo y resultado de negocio

Habilitar comandos PLC expresamente autorizados y entregar eventos al MES de forma idempotente durante conexiones inestables.

## Dependencias de entrada

- Todos los sprints anteriores aceptados.
- Contratos versionados y datos semilla disponibles.
- Permisos y auditoría aplicados.
- Ambiente de integración aislado de equipos productivos.

## Historias de usuario

- Ingeniero habilita un tag escribible con límites y confirmación.
- Operador solicita una acción y conoce aceptación o rechazo del PLC.
- Administrador ve cola offline y reintentos.
- MES recibe cada evento una sola vez aunque haya reconexiones.

## Pantallas y experiencia

- Política de escritura por tag.
- Diálogo de comando con valor, unidad, riesgo y confirmación.
- Historial de solicitudes y resultado verificado.
- Estado de sincronización, cola, reintentos y errores.
- Resolución asistida de conflictos no automáticos.

Aplicar sistema visual aprobado, fuentes locales, contraste AA, teclado, táctil donde aplique y estados completos: carga, vacío, error, sin permiso, desconectado, obsoleto y operación parcial.

## Modelo de datos y configuración

- WritePolicy: tag, allowed roles, min/max/enum, confirmation, cooldown, verification tag/timeout.
- CommandRequest: idempotency_id, actor, requested value, status, timestamps, result.
- OutboxEvent/InboxReceipt con sequence, checksum, retry schedule.
- SyncCursor por canal y nodo.
- ConflictRecord con tipo, payload references y resolución.

UUID público, UTC, Decimal para valores industriales, retención explícita, índices, integridad en base y snapshots/eventos inmutables cuando el histórico lo requiera.

## API y contratos

- POST /api/local/v1/commands/ y GET status.
- /api/local/v1/write-policies/ CRUD/publish.
- POST /api/v1/edge/events/batch/ en MES.
- GET /api/v1/edge/{node}/ack y configuración versionada.
- GET/retry /api/local/v1/sync/outbox/.

Documentar OpenAPI, autenticación, permisos, idempotencia, errores, límites, versionado, auditoría y ejemplos. Prohibido exponer secretos, stack traces o acceso directo a tablas.

## Reglas de negocio y seguridad

- Tags son solo lectura por defecto; driver debe declarar write capability.
- Escritura pasa permisos, política, rango, confirmación, cooldown y auditoría.
- PLC conserva interlocks; rechazo se muestra como rechazo, no error genérico.
- Verificar por lectura posterior; timeout produce estado desconocido, nunca éxito supuesto.
- Idempotency_id global evita duplicados.
- Outbox persiste antes de enviar y solo se marca entregado tras acuse.
- Relojes no determinan orden solos; usar secuencia por nodo.

## Permisos y auditoría

- hmi.request_command, approve_high_risk, manage_write_policy, sync.manage.
- Comandos de alto riesgo pueden requerir segunda aprobación.
- Soporte reintenta; no edita payload.

Toda acción sensible registra actor/fuente, planta, entidad, resultado, motivo, correlation_id y marcas temporales. Redactar secretos y valores clasificados.

## Pruebas obligatorias

- Rangos, enums, cooldown y permisos.
- Doble clic/doble entrega.
- PLC rechaza, timeout y verificación distinta.
- Corte de red durante envío/acuse.
- Reinicio con outbox pendiente.
- Orden, idempotencia y conflictos.

Añadir pruebas unitarias, integración, contrato, permisos negativos, regresión, build frontend y evidencia de rendimiento/recuperación cuando corresponda.

## Demostración de aceptación

- Solicitar comando permitido y verificar valor.
- Intentar valor fuera de rango y usuario sin permiso.
- Cortar red, producir eventos, reconectar y sincronizar una vez.
- Reiniciar HMI con cola y recuperar.

## Fuera de alcance

- Seguridad funcional certificada.
- Control PID o secuencias.
- Resolución automática de conflictos de negocio complejos.

## Trabajo exacto por sesión

1. **Sesión 1:** Aprobar clasificación de riesgo y protocolo de sincronización.
2. **Sesión 2:** Implementar políticas y command pipeline.
3. **Sesión 3:** Implementar verificación, auditoría e interfaz.
4. **Sesión 4:** Implementar outbox/inbox, acuses e idempotencia.
5. **Sesión 5:** Pruebas de caos, reinicio y seguridad.
6. **Sesión 6:** Demostración offline/escritura y aceptación.

## Criterio de terminado

- Alcance, reglas y errores demostrados.
- Configuración/migraciones reproducibles.
- Pruebas y CI aprobados.
- Documentación técnica, operativa y de usuario actualizada.
- Sin secretos ni datos reales.
- Riesgos residuales explícitos.
- Revisión del arquitecto y aceptación del orquestador.

## Entrega obligatoria de Claude

1. Resumen de lo construido y lo omitido.
2. Lista de archivos, migraciones, endpoints y configuración.
3. Supuestos y ADR relacionados.
4. Comandos y resultados de pruebas.
5. Evidencia de rendimiento, seguridad o recuperación aplicable.
6. Guion de demostración.
7. Riesgos, deuda y propuesta del siguiente paso.

