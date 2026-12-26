# ADR-0009: Escritura segura en HMI Lite y sincronización con el MES

- Estado: Aceptada
- Fecha: 2026-12-26
- Decide: Juan (orquestador) con la revisión arquitectónica
- Modifica: ADR-0007 (punto 4, «Solo lectura»)

## Contexto

El Sprint 14 habilita dos cosas que hasta ahora estaban prohibidas: que HMI Lite escriba en el PLC y que envíe sus eventos al MES. Las 10 decisiones de producto están en `docs/sprints/SPRINT-14.md`. Este ADR fija cómo se construyen para que un clic nunca cambie un equipo sin control y un corte de red no pierda ni duplique datos.

## Decisión

### Escritura (solo desde la consola local)

1. **El MES nunca comanda el PLC.** Los comandos nacen en la consola de HMI Lite y los ejecuta el nodo. El MES no tiene ninguna ruta que escriba en equipos ni guarda direcciones, IP, NodeId ni credenciales de PLC.
2. **Capacidad `write` en los drivers.** El simulador, Modbus TCP (bobinas con función 5; registros con 6 y 16) y OPC UA (atributo `Value` con el tipo de variante del nodo) declaran `write`. `drivers.write_problem` rechaza en la API un tag `read_write` en un área que no se escribe (entradas Modbus). La conversión inversa de escala y desplazamiento (`unscale`) se aplica antes de escribir. Un rechazo del equipo (excepción Modbus, código OPC UA malo, enclavamiento simulado) es `WriteRejected`.
3. **Sin política publicada, el tag es de solo lectura.** `write_policy` es versionada por tag: roles que pueden pedir, rango o lista de valores, riesgo, espera (0–3.600 s), tag de verificación, tiempo (1–60 s) y tolerancia. SQLite lo garantiza además de la API: un borrador y una publicada por tag (índices parciales), una publicada solo pasa a retirada, solo se borran borradores y un tag con política no se borra. Cambiar dirección, acceso, escala o desplazamiento de un tag con política responde `409 tag_has_write_policy`.
4. **Confirmación según el riesgo.** Bajo: casilla de confirmación. Medio: volver a escribir el valor. Alto: además lo aprueba otra persona (Supervisor o Ingeniería) en 5 minutos; si no, vence. La base impide que quien pide sea quien aprueba (`CHECK approved_by <> requested_by`).
5. **Nunca se supone éxito.** Estados: `pending_approval`, `queued`, `sent`, `verified`, `rejected`, `mismatch`, `unknown`, `denied`, `expired`. Tras escribir, el nodo lee el tag de verificación cada 0,25 s hasta el tiempo de la política: coincide → `verified`; distinto → `mismatch` con el valor leído; sin lectura → `unknown`. Una escritura sin respuesta en 5 s es `unknown`, no éxito. Al reiniciar, lo que estaba en cola se deniega (`restart_before_send`) y lo enviado sin resultado queda `unknown` (`restart_during_command`).
6. **Un comando por tag e idempotencia.** El navegador genera un UUID por diálogo; repetirlo devuelve el mismo comando (200) en lugar de crear otro (201). Un índice único parcial deja un solo comando en curso por tag. Un comando terminado es inmutable y no se borra. Cada comando guarda la versión de la política.
7. **Rol Operador.** Nuevo rol local que pide los comandos que su política permite. Consulta nunca escribe ni ve botones activos. Los widgets «Consigna» y «Botón» solo abren el diálogo; sin política, sin rol o sin canal en vivo se muestran deshabilitados con el motivo.

### Envío al MES

8. **Outbox con secuencia.** Cada evento local (alarmas, resultados de comando, salud de dispositivos, cambios de configuración; no muestras) es una fila de `outbox` cuyo `id` es la secuencia del nodo. Lleva `idempotency_id` y una huella SHA-256 del JSON canónico de `idempotency_id`, `type`, `occurred_at` y `payload` (claves ordenadas, sin espacios, UTF-8). Nodo y MES calculan la misma huella; las dos suites prueban el mismo vector.
9. **Lotes y acuse contiguo.** El nodo envía por HTTPS lotes de hasta 500 eventos en orden. El MES guarda cada evento una sola vez (`UNIQUE(node, idempotency_id)` y `UNIQUE(node, sequence)`) y responde por evento (`stored`, `duplicate`, `conflict`, `invalid`) y con `ack`, la secuencia más alta recibida sin huecos. El nodo marca entregado solo lo que el MES confirmó; si el acuse se pierde, reenvía y el MES responde `duplicate`. Los reintentos esperan de 1 a 300 s con variación aleatoria. Un evento entregado no cambia de estado (trigger) y se purga a los 90 días.
10. **Token por nodo.** Se usa el `EdgeNodeDefinition` del Sprint 04. El MES genera un token que se muestra una vez y guarda solo su SHA-256 y un prefijo; generar otro revoca el anterior; revocar es definitivo. El nodo lo lee de `HMI_MES_TOKEN` y la dirección de `HMI_MES_URL` en cada envío (no queda en disco). `http` solo se acepta en 127.0.0.1. En producción la ruta solo responde desde `INTERNAL_NETWORKS` y tiene su propio límite (`EDGE_SYNC_THROTTLE_RATE`). Cada token inválido se audita (`edge.auth_failed`).
11. **Conflictos a mano.** Mismo identificador con otra huella, o una secuencia ya usada por otro evento, abre un `EdgeConflict` que no se resuelve solo. Una persona con `edge.resolve_conflicts` en la planta lo acepta o descarta con motivo; queda auditado. PostgreSQL lo garantiza además de la API: los eventos no se modifican, un conflicto resuelto no cambia, el acuse nunca baja y un token solo cambia para revocarse o registrar su último uso.
12. **Permisos por planta.** `edge.view_sync` (Supervisor, Auditor y administradores), `edge.manage_tokens` y `edge.resolve_conflicts` (administradores de planta y corporativo) se asignan con `RoleAssignment` y su alcance. La página «Sincronización edge» muestra por nodo la última conexión, acuse, huecos, eventos, duplicados, conflictos y el prefijo del token.

## Consecuencias

- Un comando queda trazado de punta a punta: quién lo pidió, quién lo aprobó, con qué política, qué se escribió y qué se leyó de vuelta; el resultado llega al MES como evento `command.result`.
- El nodo opera sin MES: la cola crece en SQLite y se vacía al volver la red, sin duplicar.
- La migración v4→v5 de SQLite es automática al arrancar. En el MES se agregan las migraciones `edge 0001–0002` y `audit 0015`, y `seed_edge_roles` asigna los permisos.
- Quedan fuera: comandos desde el MES, configuración versionada enviada del MES al nodo, envío de muestras y notificaciones externas (backlog).
