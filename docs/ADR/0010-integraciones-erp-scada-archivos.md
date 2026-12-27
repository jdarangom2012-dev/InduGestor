# ADR-0010: Integraciones con ERP, SCADA existente y archivos

- Estado: Aceptada
- Fecha: 2026-12-27
- Decide: Juan (dueño del producto) con la revisión arquitectónica
- Relacionado: ADR-0004 (importador de órdenes del Sprint 06), ADR-0009 (sincronización edge)

## Contexto

El Sprint 15 abre el MES a sistemas externos: el ERP envía órdenes y maestros y recibe resultados y consumos; el SCADA existente entrega estados de equipo y alarmas sin ser reemplazado; un administrador carga archivos JSON o CSV. Las 10 decisiones de producto están en `docs/sprints/SPRINT-15.md` («Decisiones de producto»). Este ADR fija cómo se construye para que ningún tercero toque tablas internas, nada se duplique ni se pierda y cada dato se pueda seguir de punta a punta.

## Decisión

### Frontera y contratos

1. **Nueva app `apps.integrations`, sin acceso a tablas.** El tercero solo usa rutas versionadas (`/inbound/v1/…`, `/outbound/v1/…`, `/webhooks/{código}/receiver/`). Cada mensaje pasa por los mismos servicios de dominio que usa la interfaz: órdenes (`orders.services`), catálogo (`catalog.audit`) y estados de equipo (`downtime.services.record_state` con origen `existing_scada`). No se agrega Celery ni una cola externa: la arquitectura sigue siendo Django, PostgreSQL y React.
2. **Contrato v1 propio del MES.** Cada tipo tiene campos obligatorios y opcionales (`mapping.CONTRACTS`); los componentes de una orden van en `components`. Los ejemplos de referencia viven en `backend/tests/golden/integrations/` y las pruebas los validan. Un cambio incompatible será `v2` con su propia ruta; `v1` se mantiene.
3. **Órdenes del ERP en borrador.** Como en el Sprint 06, nunca se liberan solas. El origen es `integration` (nuevo valor de `ProductionOrder.origin`); su desviación contra la receta se calcula igual que la importada por archivo (`ERP_ORIGINS`). Una revisión posterior solo cambia la orden mientras está en borrador; si no, el mensaje se rechaza con `order_not_draft`. Una revisión menor que la aplicada se rechaza con `out_of_order`.
4. **Alarmas SCADA solo como mensajes.** Se guardan, se consultan y se trazan, pero no crean registros productivos (el MES no tiene todavía un modelo de alarmas de planta). Los estados de equipo sí abren y cierran `EquipmentStateEvent` y, con ellos, los paros del Sprint 10.

### Seguridad de entrada y salida

5. **Llave por integración y firma HMAC.** La llave `igk_<prefijo>.<secreto>` se muestra una vez; el MES guarda su SHA-256 y el prefijo; rotar revoca la anterior. Cada solicitud lleva `X-IG-Timestamp`, `X-IG-Nonce` y `X-IG-Signature: v1=<HMAC-SHA256>` sobre `"<timestamp>.<nonce>.<cuerpo>"` (en un GET, la ruta con su consulta). Ventana de 5 minutos; `ReplayNonce` guarda cada firma 15 minutos y rechaza repeticiones (409 `replay`). El nonce permite que un reenvío legítimo, que se firma de nuevo, no se confunda con un replay. El secreto vive solo en una variable de entorno del servidor, nombrada en `auth_ref` como `env:NOMBRE` (mínimo 32 caracteres); la API solo dice si está disponible. Cada fallo se audita como `integrations.auth_failed` sin llave ni secreto. La entrada no se limita por red (la protegen la llave y la firma) y tiene su propio límite de tasa (`INTEGRATIONS_THROTTLE_RATE`) y tamaño (1 MB).
6. **Salida por cursor o webhook.** Sin URL, el ERP consulta `GET /outbound/v1/production-results/` o `/consumptions/` con `after` (el `seq` global del mensaje) y confirma con `POST /outbound/v1/acks/`, que sirve de conciliación. Con URL `https` (http solo hacia 127.0.0.1 o localhost), el MES envía webhooks firmados con el mismo esquema y la cabecera `X-Correlation-ID`. Solo se generan resultados y consumos de órdenes cuyo `source_system` es el sistema de la integración: un ERP no recibe datos de órdenes ajenas.

### Confiabilidad

7. **Idempotencia y orden.** La clave es SHA-256 de sistema + `message_id` + tipo, única por empresa y dirección en PostgreSQL. Un duplicado exacto devuelve el mismo resultado (200, `duplicate: true`); el mismo identificador con otro contenido crea un mensaje `conflict` enlazado al original (409) y no cambia nada. Los mensajes del mismo objeto (`ordering_key`, por ejemplo el número externo de la orden) se aplican en orden de revisión en la entrada y se entregan en orden en la salida: un webhook espera mientras haya uno anterior pendiente.
8. **Reintentos y dead-letter.** `run_integrations` (cada minuto desde el programador del sistema; `--loop N` para desarrollo) genera la salida, entrega lo vencido y purga. Hasta 8 intentos, con espera exponencial de 1 minuto a 6 horas y variación. Errores permanentes van directo a dead-letter: datos inválidos y cualquier 4xx salvo 408 y 429. Reintentar o cancelar es manual, pide motivo y queda auditado; reintentar una entrada rechazada la procesa con el mapeo publicado en ese momento, y cada intento guarda la versión de mapeo usada. El contenido original nunca se modifica.
9. **Integridad en PostgreSQL.** Secuencia `integrations_message_seq` para el cursor; FK compuestas para que mensajes, llaves y mapeos queden en la empresa (y planta) de su integración; triggers que impiden cambiar la identidad de un mensaje, reabrir un estado final o saltarse transiciones (entregado solo pasa a confirmado), editar un mapeo publicado o borrar uno que no sea borrador, y que hacen inmutables los intentos y los nonces. Una llave solo cambia para revocarse o registrar su uso.

### Mapeos, datos sensibles y archivos

10. **Mapeos declarativos y versionados.** `MappingProfile` por integración y tipo: un borrador y una versión publicada a la vez; publicar retira la anterior; lo publicado es inmutable. Solo se aceptan transformaciones de una lista cerrada (`trim`, `upper`, `lower`, `decimal`, `date` con zona, `code_map` con las equivalencias `CodeMapping` del Sprint 06, `map` con tabla de valores). No se evalúa ninguna expresión ni código. Sin mapeo publicado se aplica el contrato v1 tal cual. Las columnas que el contrato no usa se avisan y se ignoran.
11. **Contenido sensible.** Cada mensaje guarda un resumen redactado (lista blanca de campos) y el contenido completo cifrado con el `StoredFile` AES-GCM del Sprint 06. Ver el contenido completo exige `integrations.view_payload_sensitive`, motivo y queda auditado. A los 90 días se borran el mensaje terminado y su contenido; la orden, el lote o el paro creados en el MES no se borran.
12. **Archivos.** JSON o CSV (coma, punto y coma o tabulador), hasta 10 MB y 10.000 filas. La vista previa mapea todas las filas y valida las primeras 200 con el procesador real dentro de una transacción que se deshace, sin escribir datos. Las celdas que empiezan con `= + - @` se neutralizan con un apóstrofo (los números negativos se conservan). Las filas de una orden en CSV se agrupan por `external_no`. Importar convierte cada fila en un mensaje con la misma idempotencia que la API, todos con el `correlation_id` del archivo.

### Permisos y trazabilidad

13. **Rol «Administrador de integraciones»** (código `integration_admin`, alcance de empresa) con `integrations.view`, `manage`, `test`, `retry` y `view_payload_sensitive`. `manage`, `test`, `retry` y `view_payload_sensitive` son permisos de empresa (`COMPANY_LEVEL_PERMS`). Administrador corporativo, Supervisor y Auditor solo consultan el catálogo, el monitor y la traza (el Supervisor, en su planta). Se asignan con `RoleAssignment` y su alcance existente (`seed_integrations_roles`).
14. **correlation_id de punta a punta.** Se toma de `X-Correlation-ID` (o del id de la solicitud) y se propaga al historial de la orden, a la ejecución y al mensaje de salida que la reporta. `GET /integration-trace/` une mensajes, órdenes y pasos del historial por esa correlación. La página «Integraciones» muestra catálogo, configuración (la llave una sola vez), mapeos, archivos, monitor, dead-letter y traza.

## Consecuencias

- El ERP se integra sin conocer tablas ni credenciales del MES, y un error suyo nunca libera ni modifica una orden que ya pasó de borrador.
- Un corte de red o un acuse perdido no duplica ni pierde datos: la idempotencia y el cursor lo cubren, y lo que no se puede entregar queda visible en dead-letter.
- `run_integrations` debe programarse en el servidor (cron o el programador de Windows); sin él, la salida por webhook no avanza (la salida por cursor sí funciona).
- Adaptadores de recetas desde PDF o software de formulación quedan en el backlog.
