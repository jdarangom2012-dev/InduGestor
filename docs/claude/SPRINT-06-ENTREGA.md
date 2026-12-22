# Sprint 06: entrega de Claude

Órdenes de producción, numeración, planeación y una importación configurable de órdenes del ERP. La rama es `claude/sprint-06-ordenes`, creada desde `main` (`839a361`). Sigue `docs/sprints/SPRINT-06.md`, `docs/design/SPRINT-06-IMPORTACION-ERP.md` y `docs/adr/ADR-0004`.

**Declaraciones**

- El PR no se fusionó. Espera la revisión arquitectónica de Codex.
- No hay conectores productivos. Nada se conecta a SAP, SQL Server, Oracle, InTouch, HMI Lite ni PLC. No hay drivers ODBC ni lectura de bases externas. Tampoco hay workers de integración ni transmisión.
- La bandeja de salida solo registra mensajes `pending` o `cancelled`. Los estados `published`, `acknowledged` y `rejected` no existen en el código ni en la base. La interfaz muestra únicamente «Pendiente de integración; no transmitida» (o «Cancelada»). No hay ningún botón que transmita.
- No cambian el logo, el login, el modelo de usuario ni la arquitectura. HMI Lite no se modificó. No se guardan IP, puertos, direcciones, registros, NodeId, credenciales, tokens ni certificados.
- Los permisos usan `RoleAssignment` y el alcance existente:
  - Una referencia ajena en el cuerpo responde 400 neutral.
  - Un recurso directo fuera del alcance responde 404.
- Los datos reales del cliente (AORD/AMAT) no están en el repositorio. Pruebas, seeds y E2E usan datos inventados con la misma forma.

## 1. Resumen funcional

**Órdenes**
- Creación manual con número de la secuencia activa: la de la planta y, si no hay, la de la empresa.
- Estados: borrador → planeada (planificar) → liberada. Retener lleva a retenida y reanudar devuelve a planeada. Cancelar es definitivo.
- `in_progress` y `completed` existen en el modelo, pero no tienen API en este sprint.
- **Requerimientos**:
  - Orden manual: la receta aprobada se escala a la cantidad.
  - Orden importada: se usan los componentes recibidos del ERP y se calcula la desviación contra la receta.
- **Liberar** exige línea, fechas, receta aprobada y vigente en el inicio, desviación resuelta y ningún conflicto bloqueante. Congela el contenido. Si la línea o la planta tiene destino de ejecución (`existing_scada` o `hmi_lite`, solo informativo), deja el mensaje canónico 1.0 en la bandeja de salida.
- **Dividir** crea órdenes hijas con requerimientos proporcionales. El resto queda en la original.

**Secuencias**
- Ciclo: borrador → activa → retirada. Una secuencia usada es inmutable; para cambiarla se retira y se clona.
- Activar y retirar bloquean la empresa y verifican colisiones. Si un número ya emitido se repetiría, la respuesta es 409 `sequence_collision` y no cambia nada.
- Los números históricos no cambian.

**Planeación**
- Conflictos por rango: solapes en la misma línea (solo informan), ventanas no disponibles y capacidad por hora.
- Una restricción puede marcarse como bloqueante para liberar.
- La cola por línea ordena por prioridad e inicio.

**Importación**
- **Perfiles**: declarativos y versionados (esquema 1). Validan con errores por ruta y no admiten código, expresiones libres ni regex peligrosas.
- **Formatos**: TXT delimitado, TXT de ancho fijo, CSV, JSON y XML. El XML rechaza DTD, entidades y profundidad excesiva.
- **Disposición**: cabecera y detalle en archivos separados (emparejados por nombre) o un único archivo.
- **Carga**:
  - Los originales se guardan cifrados con AES-256-GCM, con su SHA-256.
  - El análisis es síncrono, con límites de tamaño, filas y tiempo, y no escribe órdenes.
  - Resultado: vista previa con conteos, comparación por orden (nueva, sin cambios, cambiada, conflicto), componentes y mensajes con archivo, fila y campo.
- **Confirmación**:
  - Usa un permiso distinto al de cargar.
  - Bloquea el lote y revalida contra los datos actuales.
  - Modo atómico (todo o nada) o parcial (escribe las válidas y rechaza el resto).
  - Es idempotente.
- **Otros**: reproceso, cancelación, vencimiento, purga de originales y reporte CSV con fórmulas neutralizadas.
- **Duplicados**: un archivo ya importado da 409 `duplicate_file`, salvo que sea reproceso o que el perfil permita recargarlo con motivo.

**Pantallas** (pestañas de Órdenes)
- Tablero con filtros en la URL y vista de calendario por día.
- Nueva orden y detalle con acciones según permisos, desviación, materiales, mensaje de ejecución e historial.
- Cola por línea, Conflictos y Secuencias.
- Importaciones: asistente de carga y vista previa del lote con confirmación.
- Perfiles y versiones: editor JSON con validación, aprobación y política de la empresa.
- Equivalencias.

## 2. Evidencia por criterio

| Criterio | Evidencia |
| --- | --- |
| Orden manual de punta a punta (crear, planificar, liberar, cola) | `test_full_lifecycle_with_outbox`, `test_manual_order_numbering_and_scaled_requirements`, `e2e/orders.spec.ts` |
| Mismo `order_no` en dos plantas (válido) y en la misma (PostgreSQL lo rechaza) | `test_order_no_unique_per_plant_but_not_across_plants`, `test_same_order_no_same_plant_rejected_by_postgresql` |
| Secuencia de empresa sin repetidos entre plantas | `test_company_sequence_does_not_repeat_between_plants` |
| Cambio de secuencia sin colisión; números históricos conservados | `test_plant_to_company_transition_without_collision` |
| 409 por colisión, sin cambios | `test_collision_returns_409_and_changes_nothing` |
| Secuencia usada inmutable (API y SQL directo) | `test_used_sequence_is_immutable` |
| Dos activaciones concurrentes dejan una sola efectiva | `test_two_activations_leave_one_effective_sequence` |
| Consecutivo concurrente sin repetir | `test_concurrent_numbering_never_repeats` |
| Máquina de estados y transiciones inválidas (API y PostgreSQL) | `test_invalid_transitions`, `test_released_order_is_immutable_in_the_database` |
| Receta vigente y aprobada para liberar; receta de otro producto; sin secuencia | `test_release_requires_effective_recipe`, `test_release_requires_recipe_and_dates`, `test_recipe_of_another_product_rejected`, `test_no_sequence_is_409` |
| Conflictos: solape informativo, ventana bloqueante, capacidad, cola | `test_overlap_informs_and_blocking_window_blocks_release`, `test_capacity_constraint` |
| Desviación de orden importada: bloquea hasta aceptarla con motivo | `test_imported_deviation_blocks_until_accepted` |
| Bandeja de salida solo `pending`/`cancelled`, un solo pendiente, inmutable | `test_outbox_only_pending_or_cancelled`, `test_release_without_route_creates_no_message` |
| AORD/AMAT ficticio: vista previa, confirmación, idempotencia, duplicado, reproceso, reporte | `test_upload_preview_confirm_and_reprocess` y E2E |
| Errores atómicos: suma, producto o material desconocido, detalle huérfano | `test_errors_block_atomic_batch` |
| Cada formato (TXT fijo, CSV con encabezados, JSON de otra empresa, XML) | `test_fixed_width_single_file_with_record_types`, `test_csv_flat_rows_repeat_header_fields`, `test_json_profile_of_another_company`, `test_xml_nested_orders` |
| XML con DTD, entidades o demasiada profundidad; binarios y tamaño | `test_xml_rejects_dtd_entities_and_depth`, `test_binary_and_oversized_files_rejected` |
| Perfil inseguro o desconocido rechazado; versión aprobada inmutable | `test_definition_rejects_unsafe_or_unknown`, `test_definition_rejects_free_expressions`, `test_approved_version_is_immutable` |
| Modo parcial; líneas duplicadas y la misma posición en otro lote | `test_partial_mode_imports_valid_orders`, `test_duplicate_lines_and_same_position_other_lot` |
| Reenvío cambiado actualiza un borrador y es conflicto si ya está planeada | `test_changed_resend_updates_draft_and_conflicts_when_planned` |
| Confirmaciones concurrentes sin duplicar órdenes (la segunda espera los bloqueos y omite las órdenes idénticas) | `test_concurrent_confirmations_do_not_duplicate_orders` |
| Confirmación con maestros bloqueados: una desactivación espera o se ve, en los dos órdenes | `test_deactivation_waits_for_running_confirmation`, `test_confirmation_waits_and_sees_committed_deactivation` (producto, material, unidad, línea) |
| Se confirman los códigos resueltos en la vista previa | `test_confirmation_uses_codes_resolved_in_preview` |
| Relaciones entre empresas o lotes rechazadas por PostgreSQL (create, bulk_create, update, SQL) | `test_postgresql_rejects_foreign_relations` (57 casos) |
| Las 0003 se aplican sobre datos creados con el esquema de `main` | `test_composite_relations_apply_over_existing_data` |
| Cupos de análisis por empresa (409 sin espera, aislamiento, liberación tras error) y frecuencia por usuario (429) | `test_imports_upload_limits.py` |
| Clave de importación inválida impide arrancar | `test_clave_de_importacion_invalida_impide_arrancar` |
| Cifrado de originales | `test_originals_are_encrypted` |
| Aislamiento y permisos (operario 403, empresa B 400/404) | `test_scope_and_permissions`, `test_pairing_and_permissions`, `test_json_profile_of_another_company` |
| Seeds idempotentes; la demostración se importa de punta a punta | `test_demo_is_idempotent_and_imports_end_to_end`, `test_demo_requires_previous_seeds_and_is_blocked_in_production` |
| Migraciones reversibles | `test_orders_and_imports_migrations_are_reversible` |
| División conserva totales | `test_split_preserves_totals` |
| OpenAPI igual a la implementación | `test_openapi.py` |
| Pantallas, filtros, permisos y confirmaciones | `orders.test.tsx` (9 pruebas) |
| Demostración en navegador real | `e2e/orders.spec.ts` (3 pasos) |

## 3. Decisiones e interpretaciones para revisar

1. **Permisos**:
   - `import_profiles.*` del documento se implementa como `imports.view_profiles`, `imports.manage_profiles` e `imports.approve_profiles`.
   - `code_mappings.manage` es `imports.manage_code_mappings` y `order_sequences.manage` es `orders.manage_sequences`.
   - Se agregaron `orders.manage_planning` (restricciones y destinos) e `imports.manage_policy`.
   - Administrar secuencias, perfiles, equivalencias y política es solo corporativo.
   - Aceptar una desviación exige `orders.release`.
2. **Rol «Planificador»** (sistema, por planta o empresa): órdenes completas salvo secuencias, más cargar, confirmar y ver perfiles. El Administrador corporativo recibe todo. El resto de roles solo consulta.
3. **Planificar** es la acción `validate`: borrador → planeada.
4. **Retener y reanudar**:
   - Retener cancela el mensaje pendiente.
   - Reanudar vuelve a planeada; hay que liberar de nuevo, y eso crea un mensaje nuevo.
5. **Órdenes importadas**:
   - Reciben un número interno de la secuencia y conservan `source_system` y `external_no`.
   - No se les enlaza receta automáticamente.
   - Al enlazarla se calcula la desviación, pero sus componentes no se reemplazan.
6. **Hash de contenido de la orden**: excluye la fila de origen, así un reenvío idéntico desde otra fila es «sin cambios».
7. **Duplicado de archivo**: el SHA-256 se compara solo con lotes en vista previa o completados. Un lote con errores, cancelado o vencido no bloquea.
8. **Análisis síncrono** dentro de los límites del perfil y de `ORDER_IMPORT_MAX_*`. No hay worker en este sprint. Control de concurrencia (revisión 1):
   - **Cupos por empresa**: `ORDER_IMPORT_MAX_CONCURRENT`, 2 por omisión. Cada análisis toma un bloqueo consultivo de transacción con `pg_try_advisory_xact_lock`, que no espera.
   - **Sin cupo**: responde 409 `import_in_progress` al instante.
   - **Liberación**: el cupo se libera al terminar la transacción, también si el análisis falla.
   - **Aislamiento**: los cupos de una empresa no afectan a otra.
   - **Frecuencia por usuario**: `import_upload`, 10/min (`IMPORT_UPLOAD_THROTTLE_RATE`). Al superarla responde 429; consultar no cuenta.
   - **Fuera de la transacción**: los archivos se leen, se validan y se les calcula el SHA-256 antes de abrirla, así que durante la lectura no hay bloqueos ni conexión ocupada.
9. **Rutas del perfil**:
   - En XML son relativas a la raíz, y `@atributo` lee un atributo.
   - Por omisión, producto y material se resuelven con los códigos alternos del catálogo. Unidad, planta, línea y tipo de orden se resuelven con equivalencias.
   - Un CSV de un solo archivo agrupa las filas por `external_no`.
   - Una fila es un registro; no se admiten campos entre comillas con saltos de línea.
10. **Control dual de importación** (política de la empresa, desactivado por omisión): quien cargó y confirma recibe 409 `dual_control_required`.
11. **Clave de cifrado**:
    - `IMPORT_FILES_KEY` es obligatoria en producción. Se valida al arrancar: una clave que no esté en Base64 o que no tenga 32 bytes impide iniciar en cualquier entorno.
    - Cambiar la clave deja ilegibles los originales ya guardados. Ver la deuda en la sección 8.
    - En desarrollo y pruebas se deriva de `SECRET_KEY`.
    - El AAD liga cada archivo a su empresa y su hash.
12. **Seed `seed_orders_demo`** (solo fuera de producción):
    - Crea la secuencia `OPM-` de la planta de L-01, códigos alternos `ERP-DEMO` y el perfil `AORD-DEMO` en borrador.
    - Crea el usuario `planificador.a`, con contraseña de `DEMO_USER_PASSWORD`.
    - No aprueba nada ni crea destinos ni órdenes.
13. **Bloqueos `FOR UPDATE`** limitados a la tabla propia (`of=self`). Corrige la activación de secuencias, que fallaba con la planta nula del alcance empresa.
14. **Confirmación frente a cambios de maestros** (revisión 1):
    - Antes de escribir, la confirmación bloquea con `FOR UPDATE` los maestros que usa el lote, en orden fijo: planta, áreas, líneas, unidades, productos y materiales, cada grupo por clave. La organización también bloquea la planta antes que sus líneas, y el catálogo bloquea una fila por operación, así que no hay ciclos.
    - Con los maestros bloqueados, revalida:
      - Planta activa.
      - Producto y materiales activos y de la empresa.
      - Unidades activas y de la misma dimensión que la unidad base del producto o material.
      - Línea activa, de la planta y con su área activa.
    - Usa los identificadores resueltos en la vista previa: una equivalencia o un código alterno que cambie después no se vuelve a aplicar.
    - Prueba: `test_imports_confirm_locks.py`, con 9 casos (producto, material, unidad y línea en los dos órdenes posibles, y los códigos resueltos).
15. **Límite de inicios de sesión en las E2E**: la CI falló por el límite de 20 inicios de sesión por minuto e IP. Ahora el límite es configurable (`LOGIN_THROTTLE_RATE`), solo la CI y `e2e/local.mjs` lo suben, y el valor por omisión sigue siendo 20/min.

## 4. Archivos

**Backend**
- `backend/apps/orders/`: modelos, `access.py`, `numbering.py`, `services.py`, `serializers.py`, `views.py`, `urls.py`, `audit.py`, seeds.
- `backend/apps/imports/`: modelos, `definition.py`, `safe_regex.py`, `readers/`, `transforms.py`, `pipeline.py`, `storage.py`, `services.py`, `serializers.py`, `views.py`, `urls.py`, `purge_import_files`.
- Migraciones: `orders.0001`, `orders.0002_integrity`, `orders.0003_composite_relations`, `imports.0001`, `imports.0002_integrity`, `imports.0003_composite_relations` y `audit.0010_orders_imports_actions`.
- Cambios pequeños en `config/settings.py`, `config/urls.py`, `security/authz.py`, `accounts/serializers.py`, `audit/models.py` y `.env.example`.
- Dependencia nueva: `cryptography`.

**Frontend**
- `frontend/src/api/orders.ts` y `frontend/src/pages/orders/`.
- Rutas nuevas en `router.ts` y `App.tsx`; capacidades en `AuthProvider.tsx`.
- El formulario simulado `pages/NewOrder.tsx` se reemplazó por el real.

**Pruebas y CI**
- `backend/tests/test_orders_*.py`, `test_imports_*.py`, `test_migrations_orders.py`.
- `frontend/src/pages/orders/orders.test.tsx` y `frontend/e2e/orders.spec.ts`.
- La CI y `e2e/local.mjs` cargan `seed_orders_demo`.

**Documentación**
- `docs/openapi/openapi-v1.yaml` (0.7.1, 44 rutas nuevas) y este informe.

## 5. Integridad en PostgreSQL

**Órdenes**
- Número único por empresa + planta. Externo único por empresa + sistema + número.
- Claves compuestas con la empresa en producto, receta, planta, padre y secuencia. El lote de importación de la orden también es de su empresa.
- Una secuencia de planta solo numera órdenes de esa planta (disparador `ord_order_sequence_guard`).
- Formato del número, cantidades positivas, prioridad 1–9 y fechas en orden.
- Una orden programada tiene fechas; una liberada tiene línea, fechas y receta.
- Disparadores:
  - Transiciones válidas.
  - Identidad inmutable.
  - Contenido congelado fuera de borrador y planeada.
  - Receta no liberable bloqueada.
  - Línea de la misma planta.
  - Requerimientos editables solo en borrador o planeada.
  - Historial y divisiones de solo inserción.

**Secuencias**
- Una activa por planta y una por empresa.
- Prefijo y relleno válidos; transiciones borrador → activa → retirada.
- Inmutable una vez usada.

**Bandeja de salida**
- Estados `pending` o `cancelled`, con un solo pendiente por orden.
- Contenido inmutable y SHA-256 válido.
- El mensaje es de la misma planta que su orden (`ord_outbox_order_same_plant_fk`).

**Importación**
- Versión de perfil nueva en borrador; aprobada o retirada inmutable; transiciones válidas.
- Mensajes de solo inserción.
- Claves compuestas con la empresa en lotes, archivos, staging, originales cifrados y lotes de reproceso.
- Claves compuestas con el **lote**: un archivo, una orden en staging, un componente o un mensaje no se enlaza con otro lote, aunque sea de la misma empresa.
- La orden existente y la resultante de una orden en staging son de la misma empresa.
- Un clon de versión es del mismo perfil.
- Una equivalencia apunta a una unidad existente, o a una planta o línea de su empresa (disparador `imp_map_target_guard`).
- Las pruebas de `test_orders_imports_relations.py` intentan romper cada relación con `create`, `bulk_create`, `update` y SQL directo: 57 casos, y PostgreSQL los rechaza todos.

## 6. Matriz de permisos

| Rol | Órdenes | Importación |
| --- | --- | --- |
| Administrador corporativo | Todo, incluidas secuencias y planeación | Todo: perfiles, aprobación, equivalencias y política |
| Planificador (planta o empresa) | Crear, editar, planificar, liberar, retener, cancelar, reprogramar, dividir, planeación | Ver, cargar, confirmar y ver perfiles |
| Administrador de planta, Calidad | Ver | Ver lotes |
| Supervisor, Operario | Ver | — |
| Auditor | Ver | Ver lotes y perfiles |

## 7. Comandos y resultados

Ejecución final tras la revisión 1, local en Windows con PostgreSQL 16 (Docker), desde bases vacías (`--create-db`, que aplica todas las migraciones desde cero):

- `pytest` completo, repartido en 6 bases: **667 aprobadas, 3 omitidas y 0 fallos**.
  - En la primera pasada falló `test_concurrent_confirmations_do_not_duplicate_orders`. Esperaba que la segunda confirmación fallara por la clave única. Con los bloqueos de maestros, la segunda espera antes de buscar la orden, ve las órdenes idénticas ya creadas y las omite. Sigue sin duplicar órdenes. Se ajustó la prueba y pasa.
  - Las mismas cifras en la CI (job Backend).
- Migraciones:
  - Desde una base vacía: cubierto por `--create-db`.
  - Desde el esquema de `main` con datos: `test_composite_relations_apply_over_existing_data`.
  - Reversión: `test_migrations_orders.py`, que revierte y vuelve a aplicar.
- `ruff check` y `ruff format --check`: sin observaciones. `makemigrations --check`: sin cambios. `check_secrets.py`: sin secretos.
- OpenAPI 0.7.1: 226 rutas y referencias sin romper.
- Frontend: `tsc` limpio, Vitest 107/107 en 11 archivos, `npm run build` correcto.
- E2E en Chrome real: 19/19.
  - En la primera pasada falló un inicio de sesión de `recipes.spec.ts`: la aplicación conservaba la sesión anterior. Se corrigió como en `orders.spec.ts`, con una recarga completa antes de iniciar sesión, y las 3 pruebas de recetas pasan.
- Contenedores: verificados por el job «Contenedores» de la CI.

## 8. Riesgos y deuda

- El análisis síncrono basta para los límites actuales (10 MB, 50 000 filas, 30 s). Volúmenes mayores necesitan el worker previsto en el ADR-0004.
- La clave derivada de `SECRET_KEY` fuera de producción implica que rotar `SECRET_KEY` deja ilegibles los originales de desarrollo.
- **Deuda antes del primer despliegue productivo**: un llavero de claves por `key_id` (cada original guarda el identificador de su clave) y un procedimiento de rotación que vuelva a cifrar o conserve las claves anteriores. Hoy, cambiar `IMPORT_FILES_KEY` deja ilegibles los originales guardados. Los lotes y órdenes no se pierden; solo se pierde la descarga del original.
- La transmisión, los acuses y la base o esquema de intercambio con el SCADA quedan para el sprint del adaptador. El contrato y la bandeja de salida no deberían cambiar.
- `LOGIN_THROTTLE_RATE` se sube solo en las E2E. En producción conserva 20/min.

## 9. Revisión 1 de Codex

| Hallazgo | Corrección | Prueba |
|---|---|---|
| Revalidación concurrente incompleta al confirmar | Bloqueo `FOR UPDATE` en orden fijo de planta, áreas, líneas, unidades, productos y materiales; se revalidan actividad, empresa, planta y dimensión; se usan los identificadores de la vista previa | `test_imports_confirm_locks.py` (9) |
| Faltan relaciones compuestas | `orders.0003` y `imports.0003`: 14 FK compuestas por empresa, planta, perfil o lote y 2 disparadores | `test_orders_imports_relations.py` (57) y `test_composite_relations_apply_over_existing_data` |
| Análisis síncrono sin control de concurrencia | Cupos por empresa con `pg_try_advisory_xact_lock` (409 `import_in_progress` sin espera), límite por usuario (429), lectura del archivo fuera de la transacción | `test_imports_upload_limits.py` (4) |
| `IMPORT_FILES_KEY` validada tarde | Validación al arrancar (Base64 y 32 bytes); consecuencias de cambiarla y deuda de rotación documentadas | `test_clave_de_importacion_invalida_impide_arrancar` |
| Informe con fallos | Sección 7 con la ejecución final sin fallos | — |
