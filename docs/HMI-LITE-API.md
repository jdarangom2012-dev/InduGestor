# API local de HMI Lite (v1)

Contrato generado: [`openapi/hmi-lite-local-v1.json`](openapi/hmi-lite-local-v1.json). Este documento agrega lo que el esquema no dice: permisos, errores, idempotencia, paginación y auditoría. Arquitectura: [ADR-0006](ADR/0006-hmi-lite-almacenamiento-local.md) y, para los drivers, [ADR-0007](ADR/0007-hmi-lite-contrato-de-drivers.md); pantallas y alarmas: [ADR-0008](ADR/0008-hmi-lite-pantallas-y-alarmas.md). Compatibilidad: [HMI-LITE-COMPATIBILIDAD](HMI-LITE-COMPATIBILIDAD.md).

## Reglas comunes

- **Red.** Todo el servicio responde solo al propio equipo y a las redes de `HMI_ALLOWED_NETWORKS`. Desde otra red, cualquier ruta responde `403 permission_denied`.
- **Sesión.** `/api/local/v1/*` exige la cookie `hmi_session` (HttpOnly, SameSite=Strict) que entrega el inicio de sesión; sin ella responde `401 not_authenticated`. Los métodos que cambian algo exigen además el encabezado `X-CSRF-Token` (`403 csrf_failed`).
- **Roles.** `viewer` (Consulta) lee todo, salvo los datos de conexión: en dispositivos, diagnóstico y auditoría ve `host`, `endpoint` y `username` como `•••`. `supervisor` (Supervisor) lee lo mismo y además reconoce alarmas. `engineering` (Ingeniería) además cambia la configuración, diseña y publica pantallas y gestiona reglas de alarma. Un intento sin permiso responde `403 permission_denied` y queda auditado como denegado (`role_viewer` o `role_supervisor`).
- **Errores.** Siempre `{code, message, fields, correlation_id}`. `X-Correlation-ID` se acepta en la solicitud y se devuelve en la respuesta.
- **Parámetros estrictos.** Un parámetro de consulta desconocido responde `400 validation_error`.
- **Paginación.** `page` (desde 1) y `page_size` (1 a 200, 50 por defecto). Respuesta `{count, page, page_size, results}`. `ordering` acepta solo los campos listados; `-` invierte.
- **Versión de fila.** `PATCH` exige `row_version`; si alguien cambió el registro responde `409 version_conflict`.
- **Referencias.** Una referencia ajena en el cuerpo (por ejemplo `device_id`) responde `400` neutral; un recurso directo inexistente responde `404`.
- **Auditoría.** Cada cambio de configuración guarda actor, origen, acción, entidad, antes y después (con secretos redactados), resultado y `correlation_id`, y deja un evento `config.changed` pendiente en la cola local, en la misma transacción.
- **Secretos.** Un perfil de conexión solo admite referencias `env:NOMBRE` en claves de secreto (`*pass*`, `*secret*`, `*token*`, `*key*`, `*credential*`, `*cert*`) y siempre las devuelve como `***`. Enviar `***` en una edición conserva la referencia guardada.

## Rutas

| Ruta | Rol | Errores propios | Idempotencia y auditoría |
| --- | --- | --- | --- |
| `GET /health` | sin sesión, red permitida | — | — |
| `GET /ready` | sin sesión, red permitida | `503` si falta la base, la configuración o el ciclo | — |
| `GET /metrics` | sin sesión, red permitida | — | Formato de exposición de Prometheus |
| `POST /auth/login` | — | `400 invalid_credentials` (mismo mensaje si el usuario no existe), `429 too_many_attempts` tras 5 fallos en 5 min | Audita éxito y fallo, nunca la contraseña |
| `POST /auth/logout`, `GET /auth/me` | cualquiera | `401` | — |
| `GET /node` · `PATCH /node` | Consulta · Ingeniería | — | Renombrar se audita |
| `GET /diagnostics` | Consulta | — | Salud de dispositivos, grupos de lectura y totales |
| `GET /devices` | Consulta | — | Filtros `q`, `driver`, `enabled`; orden `code`, `name`, `updated_at` |
| `POST /devices` | Ingeniería | `409 code_taken`; `400` si el driver no es `simulator`, `modbus_tcp` u `opcua`, o el perfil no es válido | Repetir con el mismo código responde 409 sin duplicar |
| `GET/PATCH/DELETE /devices/{id}` | Consulta / Ingeniería | `404`; `409 version_conflict`; `409 device_has_tags` al borrar | El código y el driver no cambian |
| `POST /devices/{id}/enable` · `/disable` | Ingeniería | `404` | Idempotente: repetirlo no cambia ni audita de nuevo |
| `POST /devices/{id}/test` | Ingeniería | `404` | Usa un driver aparte; no toca el ciclo en marcha. Se audita |
| `POST /devices/test-connection` | Ingeniería | `400` perfil no válido | Prueba un perfil antes de guardarlo (con `device_id`, conserva los secretos guardados). Responde `{ok, detail, latency_ms, server_certificate_sha256}`. Se audita sin datos de conexión |
| `POST /devices/{id}/browse` | Ingeniería | `404`; `400` si no es OPC UA; `409 device_unavailable` | Un nivel desde `node_id` (o Objects), hasta 500 nodos y 10 s; sugiere el tipo de cada variable. Se audita |
| `POST /devices/{id}/trust-certificate` | Ingeniería | `404`, `409 version_conflict`, `400` huella no válida | Guarda la huella SHA-256 aceptada; si el servidor presenta otra, la conexión se bloquea con `server_certificate_changed` |
| `GET /devices/{id}/diagnostics` | Consulta | `404` | Estado, latencia p50/p95, peticiones y plan de lectura, calidades, reconexiones y últimos 50 eventos |
| `GET /drivers` · `GET /drivers/{id}` | Consulta | `404` driver desconocido | Ficha: versión, capacidades, tipos, campos del perfil, probado contra y límites |
| `GET /tags` | Consulta | — | Filtros `q`, `device`, `enabled`, `data_type`; orden `code`, `name`, `poll_interval_ms`, `updated_at` |
| `POST /tags` | Ingeniería | `409 code_taken`, `409 tag_limit` (20.000 por nodo), `400` dirección o rangos | El código es único en el nodo |
| `POST /tags/bulk` | Ingeniería | Igual que `POST /tags`; máximo 1.000 | Transaccional: se crean todos o ninguno |
| `POST /tags/validate-address` | Ingeniería | `400` driver desconocido | Devuelve `{valid, error, normalized}` sin guardar |
| `POST /tags/import` | Ingeniería | `400` dispositivo ajeno, formato o archivo mayor de 1 MB o 1.000 filas | CSV (`;` o `,`, según el encabezado) o JSON. `dry_run` (por defecto `true`) valida todo sin guardar y reporta errores por fila, códigos existentes y repetidos. Con `dry_run: false` importa todo o nada (`201`), audita `tag.imported` y deja un `config.changed` |
| `GET/PATCH/DELETE /tags/{id}` | Consulta / Ingeniería | `404`, `409 version_conflict`, `409 tag_in_use` si una regla o pantalla lo usa (al borrar o cambiar el tipo) | Borrar conserva las muestras hasta la retención |
| `GET /values/latest` | Consulta | `400` calidad desconocida | Filtros `device`, `quality` (incluye `no_data`), `q`, `tags` |
| `GET /values/stream` | Consulta | — | Server-Sent Events `values`: primero todo y luego los cambios, cada segundo; hasta 500 tags; `limit` corta tras N eventos |
| `GET /samples?tag=` | Consulta | `400` sin tag o fechas no válidas | `from`, `to` (ISO 8601), `limit` hasta 5.000 |
| `GET/POST /simulator/scenarios`, `GET/PATCH/DELETE /simulator/scenarios/{id}` | Consulta / Ingeniería | `409 code_taken`, `409 scenario_in_use`, `400` fallas no válidas | Auditados |
| `POST /simulator/preview` | Consulta | `400` patrón no válido | No guarda nada |
| `GET /events` | Consulta | — | Cola local; filtros `state`, `type`; incluye `pending` |
| `GET /audit` | Consulta | — | Filtros `action`, `entity`, `result` |
| `GET /widget-types` | Consulta | — | Catálogo de widgets: enlaces y tipos aceptados, propiedades, tamaño mínimo, tonos y pictogramas |
| `GET /screens` | Consulta | — | Ingeniería ve todas; los demás roles solo las publicadas. Filtro `q` |
| `POST /screens` | Ingeniería | `409 code_taken` | Crea la pantalla con un borrador vacío (versión 1). Auditado |
| `GET /screens/{id}` · `PATCH /screens/{id}` | Ingeniería | `404`, `409 version_conflict` | Detalle con borrador, publicada y versiones |
| `DELETE /screens/{id}?row_version=` | Ingeniería | `409 screen_published` | Solo si nunca se publicó |
| `PUT /screens/{id}/draft` | Ingeniería | `400` layout no válido (errores por ruta, p. ej. `widgets.3.bindings.tag`), `409 no_draft` | Un layout inválido no se guarda |
| `POST /screens/validate` | Ingeniería | — | `{valid, errors}` sin guardar |
| `POST /screens/{id}/draft` · `/draft/discard` | Ingeniería | `409 draft_exists`, `409 only_version` | Borrador nuevo desde la publicada; descartar no toca la publicada |
| `POST /screens/{id}/publish` | Ingeniería | `400` layout inválido o vacío, `409 no_draft` | Retira la publicada anterior. La publicada es inmutable (también en la base) |
| `POST /screens/{id}/rollback` | Ingeniería | `400` versión no válida, `409 already_published` | Publica una copia de la versión indicada con número nuevo |
| `POST /screens/{id}/retire` · `/clone` | Ingeniería | `409 not_published`, `409 code_taken` | Retirar conserva el historial; clonar copia el último layout |
| `GET /screens/{id}/published` | Consulta | `409 not_published` | Lo que ve el modo operador |
| `GET /alarms/rules` · `GET /alarms/rules/{id}` | Consulta | `404` | — |
| `POST /alarms/rules` · `PATCH` · `DELETE /alarms/rules/{id}` | Ingeniería | `400` tipo de tag incompatible, umbral, retardo (0–3.600 s); `409 code_taken`, `409 rule_limit` (2.000) | Cambiar, deshabilitar o borrar una regla con alarma viva registra un evento `disabled` |
| `GET /alarms/active` | Consulta | — | `{summary, results}`: alarmas que no están en normal o sin dato confiable |
| `POST /alarms/{rule_id}/acknowledge` | Ingeniería, Supervisor | `400` comentario de 3 a 500 caracteres, `409 nothing_to_acknowledge` | Evento inmutable con actor y comentario; auditado |
| `GET /alarms/events` | Consulta | `400` filtro no válido | Historial de 90 días; filtros `rule`, `kind`, `severity`, `from`, `to`; paginado |
| `GET /trends?tags=&from=&to=&resolution=` | Consulta | `400` 1 a 8 tags numéricos, rango hasta la retención, `resolution` `auto` o 1–86.400 s | Tramos `{t, min, max, avg, last, count, bad}`, máximo 1.000 por tag, e `initial` (último valor antes del rango) |
| `GET /live?tags=&alarms=` | Consulta | `400` más de 500 tags | Server-Sent Events `values` y `alarms`, con `retry: 3000`; al reconectar llega todo de nuevo |

## Direcciones por driver

- **Simulador:** el patrón, por ejemplo `sine(offset=50, amplitude=10, period=30)`.
- **Modbus TCP:** `área:posición[:tipo[:registros]][:orden]`. Áreas `co`, `di`, `ir`, `hr`; posición desde 0; tipos `bool`, `int16`, `uint16`, `int32`, `uint32`, `float32`, `float64`, `string:N`; orden `ABCD`, `BADC`, `CDAB` o `DCBA` (si falta, se usa el del dispositivo). La API guarda la forma normalizada.
- **OPC UA:** NodeId `ns=2;s=Linea1.Temperatura`, `ns=2;i=1001` o `nsu=urn:planta;s=Temp`. Con `nsu` el índice se resuelve al conectar. En CSV con `;`, la dirección va entre comillas.

## Motivos de error de los drivers

`connect_failed`, `connect_timeout`, `connection_lost`, `read_timeout`, `secret_env_missing`, `server_certificate_untrusted`, `server_certificate_changed`, `security_not_offered`, `auth_failed`, `invalid_address`, `namespace_unknown`, `invalid_value` (NaN o infinito), `type_mismatch` y `modbus_exception_N`. La consola los traduce a texto de planta.

## Calidad del dato

`good` lectura correcta · `uncertain` primer valor tras reconectar (`first_value_after_reconnect`) o fuera del rango del tag (`out_of_range`) · `bad` falla de lectura con su motivo · `stale` más de 3 ciclos sin lectura (`no_update`), tag o dispositivo deshabilitado (`disabled`) o último valor anterior a un reinicio (`restored_after_restart`).
