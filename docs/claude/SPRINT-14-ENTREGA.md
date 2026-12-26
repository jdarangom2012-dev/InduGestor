# Sprint 14: entrega de Claude

Escritura segura en el PLC desde HMI Lite y sincronización offline del nodo con el MES. La rama es `claude/sprint-14`, creada desde `main` (`1392bad`). Sigue `docs/sprints/SPRINT-14.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-26, y el nuevo [ADR-0009](../ADR/0009-escritura-segura-y-sincronizacion-edge.md), que modifica el punto 4 del ADR-0007.

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Este sprint levanta, solo dentro de las 10 decisiones aprobadas, dos reglas que regían hasta ahora: HMI Lite ya escribe en equipos (con política publicada y desde la consola local) y la bandeja de salida ya se envía al MES. El MES sigue sin comandar equipos y sin guardar IP, puertos, direcciones PLC, NodeId ni credenciales de planta.
- Pruebas y demostración escriben solo en el simulador y en los servidores simulados de `127.0.0.1`. No me conecté a ningún equipo ni red de planta.
- La demostración del MES usó una base aparte, `indugestor_demo_s14`, en el PostgreSQL de Docker del proyecto. La base `indugestor` de Juan no se tocó ni se migró.
- No cambian el logo, el login, el modelo de usuario, el Sprint 06 ni la arquitectura. Datos ficticios en pruebas, seeds y demostración; las contraseñas y el token de la demostración se generaron en el scratchpad y no están en Git.

## 1. Resumen funcional

**HMI Lite (nodo)**

- **Escritura en drivers.** Simulador, Modbus TCP (bobinas y registros de retención) y OPC UA (atributo `Value`) declaran `write`. Un rechazo del equipo (excepción Modbus, código OPC UA, enclavamiento) se informa como «Rechazado por el equipo».
- **Políticas de escritura** por tag, versionadas e inmutables al publicarse: roles, rango o lista de valores, riesgo, espera, tag de verificación, tiempo y tolerancia. Sin política publicada el tag es de solo lectura.
- **Comandos** con confirmación según el riesgo (bajo: casilla; medio: reescribir el valor; alto: además aprobación de otra persona en 5 minutos), un comando en curso por tag, idempotencia por UUID del navegador y verificación por lectura de vuelta. Nueve estados; nunca se supone éxito.
- **Rol Operador.** Pide los comandos que su política permite. Supervisor además aprueba; Ingeniería además gestiona políticas y reintenta el envío.
- **Consola:** páginas «Comandos», «Políticas de escritura» y «Cola y envío al MES»; widgets «Consigna» y «Botón» que abren el diálogo de comando y se deshabilitan con el motivo (sin política, sin rol, sin conexión o comando en curso).
- **Envío al MES:** lotes de hasta 500 eventos (alarmas, resultados de comando, salud de dispositivos, cambios de configuración) con secuencia, identificador y huella SHA-256; entregado solo con acuse del MES; reintentos de 1 a 300 s con variación; purga a los 90 días. Se configura con `HMI_MES_URL` y `HMI_MES_TOKEN`.

**MES**

- App `edge`: token por nodo (se muestra una vez, se guarda su hash, se rota o revoca), recepción idempotente con acuse contiguo, conflictos que se resuelven a mano con motivo, retención de 90 días (`purge_edge_events`).
- Página **«Sincronización edge»** en Recursos industriales: por nodo, último envío (al día o atrasado), acuse, eventos por encima del acuse, eventos, duplicados ignorados, conflictos abiertos y prefijo del token; generar, rotar y revocar token; comparar y resolver conflictos; últimos eventos.

## 2. Evidencia por prueba obligatoria

| Prueba del sprint | Dónde |
| --- | --- |
| Rangos, enums, cooldown y permisos | `hmi-lite/tests/test_commands.py` (políticas, fuera de rango, lista, espera, rol fuera de la política, Consulta), `console/src/commands.test.tsx` |
| Doble clic / doble entrega | `test_doble_clic_no_duplica_y_un_comando_por_tag`; `test_envio_en_orden_y_exactamente_una_vez`; `backend/tests/test_edge_sync.py` (duplicado y acuse) |
| PLC rechaza, timeout y verificación distinta | `test_rechazo_del_plc_se_muestra_como_rechazo`, `test_valor_distinto_y_desconocido_nunca_suponen_exito`, `test_escritura_sin_respuesta_queda_desconocida`, `test_drivers_write.py` (Modbus con enclavamiento y OPC UA de solo lectura) |
| Corte de red durante envío/acuse | `test_corte_de_red_en_el_envio_y_en_el_acuse`, `test_errores_del_mes_esperan_y_no_marcan_entregado` |
| Reinicio con outbox pendiente | `test_reinicio_con_cola_pendiente`, `test_reinicio_cierra_comandos_sin_resultado` y la demostración (sección 10) |
| Orden, idempotencia y conflictos | `test_lotes_de_500_y_conflicto`; en el MES: orden, huecos, huella alterada, tamaño, campos desconocidos, conflictos y su resolución, integridad en PostgreSQL |

La huella SHA-256 se prueba con el mismo vector en las dos suites (`test_huella_igual_a_la_del_mes` y `VECTOR_SHA256` del MES).

## 3. Decisiones e interpretaciones para revisar

1. **Acuse por token, no por URL de nodo.** El documento del sprint sugería `/edge/{node}/ack`; uso `GET /api/v1/edge/ack/` y el nodo se identifica por su token, para que un token no pueda leer el estado de otro nodo.
2. **Conflicto aceptado.** «Aceptar» deja constancia de que la versión recibida es válida junto al evento guardado; no reemplaza el evento (los eventos son inmutables en PostgreSQL).
3. **Tolerancia y verificación.** Si la política no indica tag de verificación, se verifica leyendo el mismo tag.
4. **Escritura sin respuesta en 5 s** queda «Resultado desconocido» (`write_timeout`), nunca como éxito ni como rechazo.
5. **Reinicio.** Lo que estaba en cola se deniega (`restart_before_send`) para no escribir un valor viejo al volver; lo enviado sin resultado queda desconocido.
6. **Eventos sin muestras.** Por la decisión 8, las muestras no viajan al MES.

## 4. Archivos, migraciones, endpoints y configuración

- **HMI Lite:** `commands.py`, `commands_api.py`, `sync.py` (nuevos); `store.py` (esquema v5), `drivers/*` (escritura), `simservers.py` (funciones 5, 6 y 16; enclavamiento 900–999), `screens.py` (widgets `setpoint` y `button`), `runtime.py`, `api.py`, `security.py`, `seed.py` (`seed_commands`), `cli.py`. Consola: `hmi/CommandDialog.tsx`, `pages/Commands.tsx`, `pages/Policies.tsx`, `pages/Queue.tsx`, `hmi/widgets.tsx`, `pages/Operate.tsx`, `api.ts`, `App.tsx`.
- **MES:** `backend/apps/edge/` (modelos, acceso, servicios, vistas, URLs, `seed_edge_roles`, `purge_edge_events`), migraciones `edge 0001_initial`, `edge 0002_integrity` y `audit 0015_edge_actions`; `config/settings.py` (`apps.edge`, `EDGE_SYNC_THROTTLE_RATE`), `config/urls.py`, `accounts/serializers.py` (capacidades `view_edge_sync`, `manage_edge_tokens`, `resolve_edge_conflicts`). Frontend: `pages/assets/EdgeSync.tsx` y la ruta `/recursos/sincronizacion`.
- **Endpoints del MES:** `POST /edge/events/batch/`, `GET /edge/ack/` (token de nodo); `GET /edge/sync/`, `POST /edge/nodes/{id}/token/`, `POST /edge/nodes/{id}/token/revoke/`, `GET /edge/events/`, `GET /edge/conflicts/`, `GET /edge/conflicts/{id}/`, `POST /edge/conflicts/{id}/resolve/` (sesión). Documentados en `docs/openapi/openapi-v1.yaml`.
- **Endpoints de HMI Lite:** `/write-policies` (CRUD, `publish`, `retire`), `/writable-tags`, `/commands` (crear, listar, detalle, `approve`, `cancel`), `/sync/outbox`, `/sync/retry`. Contrato regenerado (61 rutas) y `docs/HMI-LITE-API.md`.
- **Configuración nueva:** nodo `HMI_MES_URL`, `HMI_MES_TOKEN`; MES `EDGE_SYNC_THROTTLE_RATE` (300/min por defecto). Tras desplegar: `migrate` y `seed_edge_roles`; programar `purge_edge_events` diario.

## 5. Integridad

- **SQLite (nodo, v5):** una política borrador y una publicada por tag; publicada solo pasa a retirada; solo se borran borradores; tag con política no se borra; un comando en curso por tag; comandos terminados inmutables y sin borrado; `approved_by <> requested_by`; evento entregado sin cambio de estado y borrable solo por la purga.
- **PostgreSQL (MES):** FK compuestas nodo-planta; `UNIQUE(node, idempotency_id)` y `UNIQUE(node, sequence)`; triggers: eventos sin UPDATE, conflicto resuelto inmutable, token sin borrado y solo revocable, acuse que nunca baja.

## 6. Permisos

| Acción | Quién |
| --- | --- |
| Ver «Sincronización edge» (`edge.view_sync`) | Supervisor, Auditor, Administrador de planta, Administrador corporativo, en su planta |
| Generar, rotar o revocar token (`edge.manage_tokens`) | Administrador de planta, Administrador corporativo |
| Resolver conflictos (`edge.resolve_conflicts`) | Administrador de planta, Administrador corporativo |
| Pedir comandos en el nodo | Operador, Supervisor, Ingeniería, si la política lo incluye |
| Aprobar riesgo alto | Supervisor o Ingeniería distinto de quien pidió |
| Gestionar políticas y reintentar envío | Ingeniería |

Un nodo de otra planta responde `404`; sin permiso, `403` auditado (`edge.denied`); token inválido, `401` auditado (`edge.auth_failed`).

## 7. Comandos y resultados

```powershell
cd hmi-lite; .venv\Scripts\python.exe -m ruff check .; .venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --ignore=tests/test_load_drivers.py   # 144 aprobadas
cd console; npx tsc --noEmit -p .; npx vitest run; npm run build                                  # 16 aprobadas
cd backend; .venv\Scripts\python.exe -m pytest -q tests/test_edge_sync.py tests/test_openapi.py   # 13 aprobadas
cd frontend; npx tsc --noEmit -p .; npx vitest run                                                # 137 aprobadas
```

La suite completa del MES se ejecuta también en CI (ver el PR).

## 8. Riesgos y deuda

- **Seguridad funcional:** la política, la confirmación y la verificación reducen errores de operación, pero no sustituyen enclavamientos ni seguridad certificada en el PLC (fuera de alcance).
- **Reloj del nodo:** la ventana de aprobación de 5 minutos depende del reloj del equipo del nodo.
- **Conflictos:** se resuelven a mano; con un nodo reinstalado con la misma secuencia pueden aparecer muchos. Propuesta: rotar el token al reinstalar (la reinstalación arranca otra secuencia).
- **Backlog propuesto:** configuración versionada enviada del MES al nodo; envío de muestras agregadas; notificaciones de conflicto; widget de botón con confirmación por pulsación sostenida en pantallas táctiles.
- Una prueba de la consola (`hmi.test.tsx`, modo operador) falló una vez en 8 ejecuciones locales justo después de compilar; las 7 siguientes pasaron. Se vigila en CI.

## 9. Revisión arquitectónica (Claude)

Ver el cuerpo del PR.

## 10. Guion de demostración

Entorno: servidores simulados (`sim-servers`), nodo HMI Lite en `127.0.0.1:8814` con `seed-demo --drivers`, MES en `127.0.0.1:8024` sobre la base `indugestor_demo_s14` con `seed_organization_demo`, `seed_assets_demo`, `seed_assets_roles` y `seed_edge_roles`. Resultado real de la ejecución:

1. **Token:** `planta.a` genera el token de `EDGE-01` en «Sincronización edge»; se guarda en `HMI_MES_TOKEN` del nodo.
2. **Comando permitido:** Operador pide consigna 42,5 % (riesgo bajo) → `201 queued` → **Verificado**, leído de vuelta 42,5. Repetir el mismo identificador devuelve el mismo comando (`200`).
3. **Fuera de rango:** 150 → `400` «Fuera de rango: debe estar entre 0 y 100».
4. **Sin permiso:** Consulta → `403`; Operador en la política de riesgo alto que no lo incluye → `403`.
5. **Riesgo medio:** sin reescribir el valor → `400`; bien escrito → Verificado.
6. **Riesgo alto:** Supervisor pide 1.200 rpm → espera aprobación; autoaprobarse → `409 same_person`; `jefe2` aprueba → Verificado.
7. **Enclavamiento:** el PLC simulado rechaza el registro 900 → Rechazado (`modbus_exception_4`).
8. **Corte de red:** se apaga el MES; se generan 4 resultados de comando; la cola muestra 4 pendientes y `network_error`.
9. **Reinicio con cola:** se reinicia el nodo con el MES apagado; la cola sigue (7 pendientes con nuevas alarmas).
10. **Reconexión:** se enciende el MES; la cola queda en 0 y el MES muestra acuse 41 = secuencia máxima, 0 huecos, 0 duplicados y 8 resultados de comando (cada uno una sola vez).
11. **Conflicto:** se reenvía el evento #33 con otro valor → `conflict`; aparece en la página y se compara antes de resolverlo.

Capturas: operación con consigna y botones, diálogo, comando verificado, comandos, políticas, cola, página «Sincronización edge» y conflicto (adjuntas en el hilo).
