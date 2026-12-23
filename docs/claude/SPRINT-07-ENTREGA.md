# Sprint 07: entrega de Claude

Ejecución manual de órdenes, lotes y terminal táctil de planta. La rama es `claude/sprint-07`, creada desde `main` (`1ffe4a8`). Sigue `docs/sprints/SPRINT-07.md` con los ajustes del ADR-0005 (baches por ciclo).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- La ejecución es solo `manual_terminal`. Una línea con destino `existing_scada` o `hmi_lite` es de solo consulta y responde 409 `execution_owned_externally` a cualquier acción. Nada se conecta a PLC, OPC UA, Modbus, SCADA, HMI Lite ni simuladores.
- La bandeja de salida (outbox) del Sprint 06 no cambia: ni estados, ni transmisión, ni acuses.
- No cambian el logo, el login, el modelo de usuario, HMI Lite ni el Sprint 06 (salvo el bloqueo de rutas con ejecución abierta, que el sprint exige).
- No se guardan IP, puertos, direcciones PLC, registros, NodeId, credenciales, tokens ni certificados.
- Los permisos usan `RoleAssignment` y el alcance existente. Una referencia ajena en el cuerpo responde 400 neutral; un recurso directo fuera del alcance responde 404.
- No hay worker, SSE ni modo fuera de línea. La terminal vuelve a consultar su estado cada 15 s.
- Pruebas, seeds y E2E usan datos ficticios.

## 1. Resumen funcional

**Ejecución (`ProductionRun`)**
- Estados: en curso → en pausa ↔ en curso → terminada o abortada. Terminada y abortada son finales e inmutables.
- El primer inicio exige la orden `released`; los siguientes, `in_progress` con cantidad pendiente. El inicio pasa la orden a `in_progress` en la misma transacción.
- Una sola ejecución abierta por línea y por orden (índices parciales únicos).
- El inicio congela un snapshot inmutable: orden, producto, receta (versión y hash), requerimientos, turno, modo de línea, baches y operadores.
- La orden termina cuando la cantidad buena neta alcanza la planeada. Abortar pasa la orden a `held`; desde ahí el planificador la reanuda (a `planned`) o la cancela.

**Lotes (`Batch`)**
- Uno por ejecución. Código `LOT-00001` con consecutivo por planta (se crea al primer uso). Con reinicio anual el código lleva el año (`LOT-2027-00001`) para no repetirse.
- Código externo solo si la política de la empresa lo permite; único por empresa y planta sin distinguir mayúsculas.
- Fecha de fabricación: la fecha local de inicio, o una corrección supervisada con motivo. Vencimiento opcional. Calidad inicial `pending`; este sprint no la cambia.

**Declaraciones**
- Buena, rechazo y reproceso en la unidad de la orden. Una unidad de la misma dimensión se convierte; otra dimensión responde 409 `uom_not_convertible`.
- No se editan ni se borran (SQL lo impide). Un error se corrige con una compensación que referencia la original, conserva su bache y no puede dejar un acumulado negativo (409 `negative_total`).
- Sobreproducción por encima de la tolerancia: 409 `overproduction_exceeded`.

**Baches (ADR-0005)**
- `LineExecutionConfig` define la línea como continua o por baches con un equipo principal de la línea.
- `planned_cycles = ceil(cantidad / capacidad)`, con la capacidad del equipo convertida a la unidad de la orden. Sin capacidad: 409 `cycle_capacity_missing`; otra dimensión: 409 `cycle_capacity_incompatible_uom`.
- En líneas por baches `cycle_no` es obligatorio y está entre 1 y `planned_cycles`; en continuas se rechaza. Lo exige la API y también PostgreSQL.

**Turnos y relevo**
- El turno de un instante sale de los turnos activos de la planta en su zona horaria. Un turno que cruza la medianoche pertenece a la fecha en que empieza.
- Sin turno vigente: 409 `no_active_shift`, salvo que un supervisor elija el turno con motivo.
- Cambio de turno durante una ejecución: el estado muestra el relevo pendiente al instante y la siguiente acción lo registra. Hasta el relevo, declarar, cerrar, reanudar, corregir y cambiar operadores responden 409 `handover_required`. Pausar, abortar y consultar siguen disponibles. Un hueco sin turno no es un cambio.

**Idempotencia**
- Toda acción mutable de ejecución exige `Idempotency-Key`. Sin ella: 400 `idempotency_key_required`.
- Misma clave y mismo cuerpo: se devuelve la respuesta guardada con `Idempotent-Replayed: true`. Mismo usuario y clave con otro cuerpo: 409 `idempotency_conflict`. La clave es por usuario y operación, y vence a las 24 h.
- La terminal genera la clave al abrir cada diálogo y la conserva si la red falla, así que reintentar no duplica.

**Eventos y auditoría**
- Cada ejecución tiene eventos con secuencia monotónica asignada bajo bloqueo. `device_time` es informativo y nunca ordena.
- Los payloads tienen esquema versionado y lista cerrada de claves por tipo.
- Cada acción deja también un registro en la auditoría (`execution.*`); los rechazos por permiso quedan como `execution.denied`.

**Frontend**
- **Terminal de línea** (`#/produccion`): selector de línea, estado, turno, cola de órdenes liberadas y botones táctiles grandes (Declarar, Pausar/Reanudar, Cerrar lote, Relevo, Operadores, Abortar). Indicador de control externo, aviso de relevo pendiente y aviso de conexión: sin conexión no se ofrece ninguna acción y nada se guarda en el equipo.
- **Detalle de ejecución** (`#/produccion/ejecucion`): resumen, declaraciones con compensaciones y línea de tiempo por secuencia. Corrección para supervisores.
- **Lotes** (`#/produccion/lotes`).
- **Progreso de carga de órdenes**: porcentaje real solo durante la transferencia HTTP, después pasos «Validando» y «Analizando» sin porcentaje. Si una recarga pierde la respuesta, la pantalla busca el lote por planta, archivos (SHA-256, o nombre y tamaño sin contexto seguro) y fecha; si existe lo abre y si no permite reintentar.

## 2. Evidencia por prueba obligatoria

| Prueba del sprint | Dónde |
|---|---|
| Doble inicio concurrente; una ejecución por línea y por orden | `test_execution_concurrency.py::test_two_starts_on_same_line` |
| Idempotencia: repetición, otro cuerpo, otro usuario, expiración y simultánea | `test_execution_api.py::test_idempotent_replay_and_conflict`, `test_idempotency_key_expires`, `test_execution_concurrency.py::test_same_idempotency_key_twice_at_once`, `test_start_requires_idempotency_key` |
| Pausa/reanudación; cierre con pausa abierta | `test_pause_resume_and_complete` |
| Relevo pendiente (los 5 puntos) | `test_execution_rules.py::test_shift_change_requires_handover` |
| Turnos: normal, medianoche, hueco, cambio durante el lote; sin turno | `test_midnight_shift_belongs_to_start_date`, `test_gap_without_shift_is_not_a_change`, `test_no_active_shift_and_supervisor_choice` |
| Declaraciones y compensaciones; negativas o en cero rechazadas | `test_declare_and_compensate` |
| Unidades convertibles, dimensión incompatible, tolerancias | `test_unit_conversion_and_dimension`, `test_overproduction_tolerance`, `test_short_close_within_tolerance`, `test_quantities_never_float` |
| Baches: cálculo, faltante, unidad incompatible, `planned_cycles` inmutable, `cycle_no` por API y SQL, línea continua, corrección conserva el bache, cierre corto con baches sin declarar | `test_cycles_*`, `test_sql_cycles_rules`, `test_continuous_line_rejects_cycle_no*`, `test_short_close_with_undeclared_cycles` |
| Punto de extensión de inicio | `test_start_restriction_extension_point` |
| Varios lotes por orden y consecutivo concurrente | `test_two_batches_for_one_order`, `test_short_close_rules_and_second_run`, `test_batch_numbers_unique_under_concurrency` |
| Secuencia de eventos bajo concurrencia | `test_two_declarations_keep_totals`, `test_device_time_never_orders_events` |
| Aborto → `held` → reanudar o cancelar | `test_abort_holds_order_then_resume_and_cancel` |
| Terminal bloqueada en `existing_scada`/`hmi_lite` | `test_scada_line_is_read_only`, E2E «línea con control externo» |
| Cambio de destino con ejecución abierta (API y SQL) | `test_route_change_blocked_with_open_run`, `test_sql_route_trigger_blocks_with_open_run`, `test_line_config_locked_with_open_run` |
| Integridad por SQL directo | `test_sql_cannot_break_execution_history`, `test_sql_one_open_pause`, `test_sql_run_must_match_order_line`, `test_sql_cycles_rules` |
| Permisos negativos y alcance | `test_start_rejections`, `test_operators_assigned_only_can_operate`, `test_other_company_sees_nothing` |
| Progreso de importación | `orders.test.tsx` «Progreso de carga» (porcentaje y `progressbar`, fase sin porcentaje, `aria-live`); la reconciliación está en `uploadImport`/`reconcileUpload` |
| Terminal: idempotencia al reintentar, decimales, relevo, sin conexión, control externo | `execution.test.tsx` (6) |
| Demostración en navegador real | `e2e/execution.spec.ts` (3 pasos) |

## 3. Decisiones e interpretaciones para revisar

1. **Permisos**: `execution.operate_line`, `supervise`, `correct_declaration`, `abort`, `view_timeline`, `assign_operators` y `manage_reasons` del documento, más `execution.manage_policy` (tolerancias y lote externo). Causas y política son corporativas. El modo de la línea (continua o por baches) se administra con `orders.manage_planning`, igual que los destinos.
2. **Supervisor**: opera sin estar asignado. Un operador solo opera ejecuciones donde está asignado.
3. **Detección del cambio de turno**: sin worker, se detecta al consultar (solo lectura) y se registra en la siguiente acción bajo bloqueo. Si esa acción queda bloqueada por el relevo, el evento se registra con el relevo.
4. **Corrección**: usa el mismo endpoint `declare` con `corrects` y `reason`, y exige `execution.correct_declaration`.
5. **Idempotencia**: solo se guardan las respuestas exitosas. Un error no consume la clave y se puede reintentar.
6. **Causas de rechazo y reproceso**: opcionales. La causa de pausa y la de aborto son obligatorias; el comentario, cuando la causa lo exige.
7. **Declarar y cerrar** exigen la ejecución en curso (con pausa: 409 `pause_open`). Las correcciones se permiten mientras la ejecución está abierta.
8. **`LineExecutionConfig`** vive en la app de ejecución y la capacidad por ciclo en el equipo (`Equipment.cycle_capacity` y `cycle_capacity_uom`), para no hacer depender la organización de los recursos.
9. **Operadores en payloads y snapshot**: por `public_id`, nunca por el PK interno.
10. **Seed `seed_execution_demo`** (fuera de producción): permisos de ejecución en los roles, causas ficticias en DEMO-A y el usuario `supervisor.a` con la contraseña de `DEMO_USER_PASSWORD`. Los turnos de demostración rigen desde 2027-01-01; hasta entonces el inicio necesita que el supervisor elija el turno.

## 4. Archivos

**Backend**
- `backend/apps/execution/`: modelos, `access.py`, `shifts.py`, `events.py`, `idempotency.py`, `audit.py`, `services.py`, `serializers.py`, `views.py`, `urls.py`, seeds `seed_execution_roles` y `seed_execution_demo`.
- Migraciones: `execution.0001_initial`, `execution.0002_integrity`, `assets.0007_equipment_cycle_capacity`, `audit.0011_execution_actions`.
- Cambios puntuales: capacidad por ciclo en equipos (`assets`), bloqueo de rutas en `orders/services.py`, capacidades en `/auth/me`, `execution` en `INSTALLED_APPS`, permisos corporativos en `security/authz.py`.

**Frontend**
- `src/api/execution.ts`, `src/pages/execution/` (terminal, detalle, lotes y pruebas), cabecera opcional en `api()`, progreso y reconciliación de carga en `src/api/orders.ts` y `src/pages/orders/Imports.tsx`.

**Contrato y E2E**
- `docs/openapi/openapi-v1.yaml`: 22 rutas nuevas, el parámetro `Idempotency-Key` y la capacidad por ciclo del equipo.
- `frontend/e2e/execution.spec.ts`, `e2e/local.mjs` y la CI cargan `seed_execution_demo`.

## 5. Integridad en PostgreSQL

- FK compuestas por empresa y planta entre ejecución, lote, orden, línea y declaración.
- `exe_run_guard`: una ejecución nace en curso con la orden `in_progress` y línea, planta y área de la orden; solo transiciones válidas; final inmutable; datos de inicio y snapshot inmutables; la secuencia de eventos no retrocede; nunca se borra.
- Índices parciales únicos: una ejecución abierta por línea y por orden; una pausa abierta por ejecución; un operador activo por ejecución y usuario.
- Declaraciones y eventos de solo inserción. Una corrección referencia una declaración normal de la misma ejecución y conserva su bache. `cycle_no` en rango en líneas por baches y nulo en continuas.
- Evento con `seq = max + 1` por ejecución.
- Lote inmutable salvo calidad. Configuración de línea con equipo de la misma línea.
- `exe_route_guard` sobre `orders_executionroute`: con una ejecución abierta en la línea o planta afectada no se crea, cambia ni borra un destino.

## 6. Matriz de permisos

| Rol | Ejecución |
| --- | --- |
| Administrador corporativo | Todo, incluidas causas y política |
| Supervisor | Operar, supervisar, corregir, abortar, asignar operadores y consultar |
| Operario | Operar sus ejecuciones asignadas y consultar |
| Administrador de planta | Consultar y asignar operadores |
| Calidad, Auditor | Consultar |
| Planificador | Modo de la línea (con `orders.manage_planning`) |

## 7. Comandos y resultados

Local en Windows con PostgreSQL 16 (Docker), desde bases vacías (`--create-db` aplica todas las migraciones desde cero):

- `pytest` completo: **702 aprobadas, 3 omitidas y 0 fallos** (45 min). Después se agregaron 8 pruebas de ejecución (baches por SQL, extensión de inicio, pausa abierta, relación de línea, varios lotes y consecutivo concurrente); los archivos de ejecución completos se volvieron a correr en verde.
  - En el camino fallaron y se corrigieron: el redondeo de `fixed()` con enteros de la política, el orden de validación (una ejecución cerrada responde `run_closed` antes que el permiso), el modo de línea para el planificador sin permisos de ejecución y nombres de restricción esperados en dos pruebas.
- `ruff check` y `ruff format --check`: sin observaciones. `makemigrations --check`: sin cambios. `check_secrets.py`: sin secretos.
- OpenAPI: 248 rutas; el YAML carga y todas las referencias existen; `test_openapi.py` verde.
- Frontend: `tsc` limpio, Vitest **115/115** en 12 archivos, `npm run build` correcto.
- E2E en Chrome real (`npm run e2e:local -- e2e/execution.spec.ts`): **3/3** (preparación, ciclo completo de lote en la terminal y línea con control externo).

## 8. Riesgos y deuda

- Sin worker, el cambio de turno se ve al consultar y se registra con la siguiente acción. Si nadie actúa, el evento llega con el relevo.
- La terminal consulta cada 15 s. Con muchas terminales conviene SSE o WebSocket en un sprint posterior.
- Las claves de idempotencia vencidas no se purgan todavía; propuesta para el backlog: un comando programado de limpieza.
- Calidad, consumos, genealogía y la recepción de eventos del SCADA o HMI Lite quedan fuera de alcance, como dice el sprint.

## 9. Revisión arquitectónica (Claude)

Revisé el cambio como arquitecto contra el sprint, el ADR-0005 y las reglas permanentes del proyecto.

**Cumple**
- Integridad crítica en PostgreSQL además de la API: transiciones, inmutabilidad, solo inserción, secuencia de eventos, rangos de bache y bloqueo de rutas. Las pruebas por SQL directo lo comprueban.
- Concurrencia: los inicios se serializan por los índices parciales únicos y el bloqueo de la orden; las acciones sobre una ejecución, por `SELECT … FOR UPDATE` de la ejecución y luego de la orden. Ese orden (ejecución → orden) es el mismo en todos los caminos, así que no hay ciclos de bloqueo con las acciones del planificador, que solo bloquean la orden.
- Idempotencia dentro de la misma transacción que la acción: una solicitud simultánea con la misma clave espera el índice único y luego repite la respuesta; si la primera falla, la clave queda libre.
- Alcance: consultas filtradas por `RoleAssignment`; 404 fuera del alcance y 400 neutral para referencias ajenas.
- Nada toca la outbox, HMI Lite, el logo ni el login. No hay datos de conexión industrial.

**Riesgos aceptados** (sección 8): detección perezosa del cambio de turno, sondeo cada 15 s y purga de claves vencidas pendiente.

**Veredicto**: técnicamente listo. No es una autorización para fusionar; eso lo decide Juan.
