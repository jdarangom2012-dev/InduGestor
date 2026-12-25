# Sprint 10: entrega de Claude

Paros, estados y cálculo OEE. La rama es `claude/sprint-10`, creada desde `main` (`b703de9`). Sigue `docs/sprints/SPRINT-10.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-25.

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Nada se conecta a PLC, OPC UA, Modbus, SCADA, HMI Lite ni simuladores. Los estados automáticos tienen solo el contrato de entrada (`record_state` y `close_state`), sin adaptador ni endpoint de escritura.
- No se guardan IP, puertos, direcciones PLC, registros, NodeId, tags, credenciales, tokens ni certificados.
- No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de salida. El código de ejecución del Sprint 07 no cambia: las pausas se convierten en paros con un disparador de PostgreSQL.
- Los permisos usan `RoleAssignment` y el alcance existente. Una referencia ajena en el cuerpo responde 400 neutral; un recurso directo fuera del alcance responde 404.
- Pruebas, seeds y E2E usan datos ficticios.

## 1. Resumen funcional

**Catálogo de causas** (app `downtime`)
- `DowntimeReason` por empresa en hasta 3 niveles. El nivel lo calcula PostgreSQL desde el padre; un cuarto nivel se rechaza (409 `max_depth`). Código único por empresa sin distinguir mayúsculas.
- Cada causa es planificada o no planificada y tiene categoría de pérdida (avería, cambio o ajuste, falta de material, personal, calidad, microparo, otra). Puede limitarse a tipos de equipo.
- No se borra: se desactiva, y no si tiene subcausas activas (409 `has_active_children`). El código y el padre no cambian.
- `PauseReasonLink` enlaza cada causa de pausa de la terminal (Sprint 07) con una causa del catálogo.

**Paros**
- `DowntimeEvent` de la línea, con equipo opcional, de tres orígenes:
  - **Pausa de ejecución**: un disparador sobre `execution_runpause` crea el paro al pausar (con la causa enlazada, si la hay) y lo termina al reanudar. Las pausas que ya existían se migraron como paros.
  - **Manual**: con o sin causa y con o sin fin. Dos paros manuales de la misma línea no se solapan (409 `downtime_overlap`, también en PostgreSQL con bloqueo de la línea).
  - **Automático**: lo crea el contrato de estados cuando llega un estado de paro (detenido, falla, ajuste u ocioso).
- Bandeja: los paros sin causa (`status=unclassified`). Clasificar exige una causa activa, sin subcausas activas y aplicable al tipo de equipo.
- Corrección (Supervisor): crea un paro nuevo con motivo (mínimo 10 caracteres) y deja el original inmutable con `superseded_by`. La API y la pantalla muestran el antes y el después.
- `conflict`: un paro que se cruza con otro vigente de otra fuente en la misma línea. No se borra nada.
- `EquipmentStateEvent`: idempotente por fuente, línea e identificador externo. PostgreSQL marca `conflict` si se cruza con otro estado de la misma fuente y equipo.

**Calendario productivo**
- `ProductionCalendar` por planta con versión. `ShiftBreak` (descanso por turno) y `CalendarException` (festivo, sin producción en el día o en un turno, turno extra) guardan `added_in` y `removed_in`: cada cambio sube la versión y cualquier versión anterior se puede consultar.
- Los turnos son los de Organización. Todo se calcula en UTC desde la hora local de la planta, así que un turno de noche en un cambio de horario mide lo que realmente dura.

**OEE** (app `oee`)
- Fórmula `oee-v1` (decisión 5). Los paros se unen antes de restarse, así que un solape no cuenta dos veces. Un paro sin clasificar cuenta como no planificado.
- `IdealRate` por línea y producto, con historial: la nueva cierra la vigente; cambiarla exige motivo. Si falta, se usa la capacidad nominal de la línea cuando su unidad coincide (`kg/h` con declaraciones en `kg`); si no, R = N/A y el producto aparece en `missing_rates`.
- `GET /oee/` calcula en vivo por línea o planta y por turno, día, semana o mes. Devuelve los tiempos y cantidades de cada paso, la fórmula y las fuentes.
- `POST /oee/recalculate/` guarda un `OeeSnapshot` por periodo: versión de fórmula y de calendario, entradas completas y hash SHA-256. El vigente anterior queda reemplazado, no borrado. PostgreSQL impide modificarlos o borrarlos.
- Rol nuevo «Analista de producción» (`production-analyst`).

**Pantallas** (menú «Paros y OEE»)
- Paros: línea de tiempo del día por línea (no planificado, planificado y sin clasificar en colores distintos), bandeja, registrar, clasificar, terminar, corregir y antes y después.
- Causas: árbol, alta de grupos y subcausas, edición y enlace de causas de pausa.
- Calendario: turnos con descansos, excepciones, versiones anteriores.
- OEE: indicadores, desglose de cómo se llega al resultado, tabla por periodo, fórmula y fuentes, guardar snapshot con antes y después.
- Snapshots y velocidades ideales.

## 2. Evidencia por prueba obligatoria

| Prueba obligatoria | Dónde |
| --- | --- |
| Intervalos, zonas horarias y cambio de turno | `test_oee.py::test_interval_arithmetic`, `test_night_shift_and_dst` (turno de noche de 7 h en el cambio de horario de Nueva York), `test_extra_shift_and_no_production` |
| Solapamientos y eventos abiertos | `test_downtime_api.py::test_manual_event_overlap_and_classification`, `test_state_contract_creates_automatic_event_and_flags_conflicts`, `test_open_manual_event_and_end`, `test_oee.py::test_open_stop_is_provisional`, `test_downtime_concurrency.py::test_two_overlapping_manual_stops_at_once` |
| Fórmulas con casos conocidos | `test_oee.py::test_known_case` (D 85,71 %, R 83,33 %, C 90 %, OEE 64,29 %), `test_rework_is_not_good`, `test_nominal_capacity_fallback_and_over_100`, `test_plant_sums_lines_not_percentages` |
| Periodos sin producción | `test_oee.py::test_no_production_and_missing_rate_give_na`, `test_calendar_versions_and_exceptions` (festivo: N/A) |
| Corrección y reproducibilidad | `test_downtime_api.py::test_correction_creates_new_record_and_keeps_original`, `test_oee.py::test_recalculate_snapshot_before_and_after` (mismo hash sin cambios; hash nuevo tras corregir), `test_correction_counts_at_original_time` |
| Rendimiento de agregación | `test_oee.py::test_aggregation_performance` (un mes, 3 líneas, 270 paros, por semana, menos de 10 s) |
| Permisos negativos | `test_reason_catalog_permissions_and_scope`, `test_scope_and_permissions`, `test_oee_permissions`, `test_calendar_versions_and_exceptions` |
| Inmutabilidad en PostgreSQL | `test_reason_identity_is_immutable_in_postgres`, `test_events_are_never_deleted`, snapshots en `test_recalculate_snapshot_before_and_after` |
| Concurrencia | `test_downtime_concurrency.py` (solape, doble clasificación, doble recálculo con un solo vigente) |
| Frontend | `src/pages/downtime/downtime.test.tsx` (6 pruebas) |
| E2E | `frontend/e2e/downtime.spec.ts` (3 pruebas) |

## 3. Decisiones e interpretaciones para revisar

- **Día del tablero.** Los paros y el calendario usan la zona horaria de la planta. El día del tablero se toma en la zona del navegador; si Juan prefiere el día local de la planta, es un ajuste de pantalla.
- **Paros sin clasificar.** Cuentan como no planificados hasta que se clasifiquen, para no inflar la disponibilidad.
- **Cantidades por hora de registro.** La declaración cuenta en el periodo en que se registró; su corrección, en el periodo de la declaración original. No se reparte una declaración entre periodos.
- **Respaldo de capacidad nominal.** Solo si `capacity_unit` de la línea es el código de la unidad de la declaración (con o sin `/h`). No convierte capacidades por ciclo.
- **Calendario del pasado.** El cálculo usa la versión vigente del calendario. El snapshot guarda con qué versión se calculó; las versiones anteriores siguen consultables.

## 4. Archivos

- Backend: `backend/apps/downtime/` (modelos, integridad, acceso, auditoría, calendario, servicios, API, `seed_downtime_roles`, `seed_downtime_demo`) y `backend/apps/oee/` (modelos, integridad, rol, motor, servicios, API).
- Cambios en: `apps/audit` (acciones y migración 0014), `apps/security/authz.py`, `apps/accounts/serializers.py` (capacidades), `config/settings.py`, `config/urls.py`.
- Pruebas: `tests/downtime_support.py`, `tests/test_downtime_api.py`, `tests/test_oee.py`, `tests/test_downtime_concurrency.py`.
- Frontend: `src/api/downtime.ts`, `src/pages/downtime/`, rutas, menú y capacidades.
- E2E y CI: `frontend/e2e/downtime.spec.ts`, `frontend/e2e/local.mjs`, `.github/workflows/ci.yml`.
- Contrato: `docs/openapi/openapi-v1.yaml` (0.8.0).

## 5. Integridad en PostgreSQL

- FK compuestas con la empresa y la planta en causas, enlaces, estados, paros, calendario, descansos, excepciones, velocidades y snapshots.
- Causas: sin borrado; empresa, padre y código inmutables; nivel calculado con un máximo de 3.
- Paros: sin borrado; un paro reemplazado no cambia; el origen y el inicio no cambian; la causa y el fin solo pasan de vacío a valor; línea de la planta, equipo de la línea y ejecución de la línea; paros manuales sin solape con bloqueo de la línea.
- Pausas: el disparador crea y termina los paros de pausa.
- Calendario: planta inmutable, versión que solo sube, filas de solo inserción salvo marcar el retiro una vez; el turno debe ser de la planta.
- Velocidades: sin borrado; solo se cierra la vigencia una vez; una vigente por línea y producto.
- Snapshots: solo inserción; el reemplazado debe ser del mismo periodo, alcance y granularidad.

## 6. Matriz de permisos

| Permiso | Operario | Supervisor | Admin. planta | Analista | Admin. corp. | Auditor |
| --- | --- | --- | --- | --- | --- | --- |
| `downtime.view` | Sí | Sí | Sí | Sí | Sí | Sí |
| `downtime.classify` | Sí | Sí | | | Sí | |
| `downtime.correct` | | Sí | | | Sí | |
| `downtime.manage_calendar` | | | Sí | | Sí | |
| `downtime.manage_reasons` (empresa) | | | | | Sí | |
| `oee.view` | | Sí | Sí | Sí | Sí | Sí |
| `oee.manage_rates` | | | Sí | | Sí | |
| `oee.recalculate` | | | | Sí | Sí | |

Auditoría: causa creada o modificada, enlace de pausa, paro registrado, terminado, clasificado y corregido, estado recibido, calendario modificado, velocidad modificada, OEE recalculado y cada intento denegado (`downtime.denied`, `oee.denied`).

## 7. Comandos y resultados

Backend en PostgreSQL 18 (Docker), Python 3.14 y Django 6.1:

- `ruff check .` y `ruff format --check .`: sin observaciones. `manage.py check` sin problemas y `makemigrations --check`: sin cambios.
- Suite completa en 4 partes paralelas, cada una con su base: **801 pasaron y 3 se omitieron** (las omisiones son las de siempre).
- Agregadas después de lanzar la suite y corridas aparte: `test_downtime_concurrency.py` (3) y `test_oee.py::test_aggregation_performance`: **4 pasaron**.
- `tests/test_openapi.py`: 4 pasaron con las rutas nuevas documentadas.

Frontend:

- `tsc --noEmit`: sin errores. `npm run build`: correcto.
- Vitest: **132 pasaron** (6 nuevas).
- E2E en Chrome con base propia (`npm run e2e:local`): **31 de 31**. En la primera corrida completa, una prueba de recursos (Sprint 04) se venció por la carga de la suite del backend corriendo a la vez; repetida sola, `assets.spec.ts` pasó 7 de 7. `downtime.spec.ts`: 3 de 3.

## 8. Riesgos y deuda

- El cálculo OEE es en vivo y recorre los paros y declaraciones del rango. Con la prueba de un mes y 3 líneas responde en pocos segundos; para años o decenas de líneas habría que agregar por periodo (backlog).
- El contrato de estados automáticos no tiene adaptador: llegará con HMI Lite en su sprint.
- El calendario no tiene plantillas ni copia entre plantas (backlog).
- MTBF, MTTR y Pareto de causas quedan fuera de alcance; los datos ya los permiten.

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Capas.** Dos apps nuevas con el patrón del proyecto: acceso cacheado por solicitud, servicios con `Conflict(code)`, vistas con parámetros estrictos, idempotencia en las acciones sobre paros y auditoría de denegados. `oee` depende de `downtime`; ninguna de las dos modifica ejecución, inventario, calidad ni órdenes.
- **Fuente de verdad.** Los paros de pausa los crea PostgreSQL a partir de las pausas del Sprint 07, así que no hay doble escritura ni cambios en la terminal. El OEE no guarda totales en vivo: se calcula desde paros, calendario y declaraciones, y el snapshot guarda las entradas para reproducirlo.
- **Inmutabilidad.** Corregir crea un registro nuevo; los snapshots son de solo inserción; el calendario se versiona sin borrar filas. Todo garantizado también por PostgreSQL.
- **Sin reglas inventadas.** Las fórmulas, los N/A, el tratamiento de los paros sin clasificar y el respaldo de capacidad nominal son los aprobados; lo que interpreté está en la sección 3.
- **Tiempo.** Todas las horas se manejan en UTC con conversión desde la zona de la planta, porque Python resta dos horas con la misma zona como horas de reloj y un turno de noche en un cambio de horario mediría mal. Hay prueba para eso.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.

## 10. Guion de demostración

Con los seeds de demostración (`seed_downtime_demo` crea el catálogo de causas, enlaza las pausas MANT y MAT, un descanso de 30 minutos en cada turno de la Planta Norte y el usuario `analista.a`):

1. `planta.a` abre Paros y OEE → Calendario: ve los turnos con su descanso y agrega un festivo; el calendario sube de versión y la versión anterior sigue visible.
2. `planta.a` registra en Velocidades ideales la velocidad de MASA-001 en L-02.
3. `supervisor.a` produce en L-02, pausa con la causa MANT (el paro llega clasificado como rodamiento) y reanuda; registra un paro manual sin causa en L-03, que queda en la bandeja.
4. `supervisor.a` lo clasifica desde la bandeja y luego lo corrige con motivo: el antes y el después quedan visibles.
5. `analista.a` abre OEE: ve disponibilidad, rendimiento, calidad, el desglose y la fórmula; guarda un snapshot y compara con el cálculo manual.

La prueba E2E `frontend/e2e/downtime.spec.ts` recorre el registro, la clasificación, la corrección, el festivo y el snapshot en navegador real.
