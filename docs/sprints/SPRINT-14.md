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

## Decisiones de producto (aprobadas por Juan, 2026-12-26)

1. **Origen de los comandos.** Solo desde la consola local de HMI Lite. El MES no envía comandos al PLC en este sprint.
2. **Drivers con escritura.** Simulador, Modbus TCP (bobinas y holding registers) y OPC UA (atributo Value). Todo tag es de solo lectura hasta que Ingeniería le publica una política de escritura.
3. **Roles locales.** Nuevo rol Operador: opera pantallas y pide los comandos que su política permita. Supervisor también pide y aprueba comandos de riesgo alto. Ingeniería además gestiona políticas y la cola de envío. Consulta nunca escribe.
4. **Política por tag, versionada.** Roles que pueden pedir, mínimo y máximo o lista de valores, riesgo (bajo, medio, alto), espera entre comandos de 0 a 3.600 s, tag de verificación, plazo de 1 a 60 s y tolerancia. Una política publicada no se edita; cada comando guarda la versión con que se pidió.
5. **Riesgo.** Bajo: confirmar. Medio: confirmar escribiendo el valor de nuevo. Alto: además lo aprueba otra persona (Supervisor o Ingeniería distinta de quien pidió) dentro de 5 minutos; si no, vence.
6. **Ciclo del comando.** Pedido, esperando aprobación, enviado, verificado, rechazado por el PLC, valor distinto, desconocido (venció la verificación), denegado o vencido. Nunca se supone éxito sin leer el valor. Identificador único desde el navegador (un doble clic no duplica). Un solo comando en curso por tag.
7. **Widgets de escritura.** «Consigna» (número) y «botón» (sí/no o valor de una lista), que abren el diálogo con valor, unidad, riesgo y confirmación.
8. **Protocolo de envío al MES.** Lotes HTTPS de hasta 500 eventos (alarmas, resultados de comandos, salud de equipos y cambios de configuración; no muestras), cada uno con secuencia del nodo, identificador idempotente y huella SHA-256. El MES guarda cada evento una vez (único por nodo e identificador) y responde con la secuencia más alta recibida sin huecos; el nodo marca entregado solo hasta ese acuse. Reintentos de 1 a 300 s con variación aleatoria.
9. **Autenticación del nodo.** Token por nodo edge (nodo del Sprint 04) generado en el MES, mostrado una vez, guardado solo como hash, revocable y rotable. El nodo lo usa como `env:HMI_MES_TOKEN` junto con la URL del MES. Ninguna IP, dirección ni dato de PLC se guarda en el MES.
10. **Vista en el MES.** Página «Sincronización edge» por planta: última conexión, acuse, atraso, eventos y conflictos por nodo. Mismo identificador con distinta huella es un conflicto que se resuelve a mano (aceptar o descartar con motivo, auditado). Permisos nuevos con `RoleAssignment` y alcance de planta. Eventos recibidos se guardan 90 días.

Pruebas y demostración escriben solo en servidores simulados de `127.0.0.1`.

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

