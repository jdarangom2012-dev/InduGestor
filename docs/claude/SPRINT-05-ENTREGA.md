# Sprint 05: entrega de Claude

Recetas, fórmulas y control de versiones. Rama `claude/sprint-05-recetas-main`, creada desde `main` (`4473439`, que ya incluye el Sprint 04 y la documentación aprobada del Sprint 05). Solo contiene el trabajo de recetas; no depende del PR 8 (cambiar rol), que se trata por separado.

**Declaraciones.**

- El PR no se fusionó. La primera revisión arquitectónica pidió cinco correcciones y una mejora menor (sección 9); la segunda, sacar el control dual del hash (sección 10). Espera la revisión final.
- No cambian el logo, el login, el modelo de usuario ni la arquitectura. No se modificó HMI Lite.
- No hay PLC, OPC UA, Modbus, simuladores, direcciones, registros, NodeId, credenciales ni tokens.
- No se implementó el importador (Sprint 06) ni nada del backlog A7 (`RecipeOutput`, grupos de sustitución, sustitutos, coproductos).
- Los permisos usan `RoleAssignment` y el alcance existente; unidades y conversiones son las del Sprint 03.
- Las decisiones A0 y A6 de `SPRINT-05.md` se aplicaron tal como se aprobaron. Las interpretaciones propias están en la sección 3.

## 1. Resumen funcional

- **Tipos de receta** por empresa, con política: regla de suma (`equal_base` con tolerancia en %, o `none`) y materiales repetidos permitidos o no.
- **Política de la empresa** (`/recipe-policies/{empresa}/`): control dual único por empresa, activo por defecto, administrable solo con `recipes.manage_policy` corporativo, con motivo y auditoría.
- **Recetas** por producto y tipo. Código, empresa, producto y tipo son inmutables (también en PostgreSQL).
- **Versiones** con cabecera (cantidad base = lote nominal, unidad, rendimiento esperado informativo, rango opcional de escalado, vigencia), componentes, parámetros de proceso y adjuntos.
- **Flujo**: borrador → en revisión → aprobada | rechazada; en revisión → borrador (**devolver**, con motivo); aprobada → obsoleta. Devolver no es final: la versión conserva su número y se corrige. Una rechazada o aprobada no cambia más: se corrige o se modifica **clonándola**.
- **Aprobación**: control dual de la empresa (el valor aplicado queda en la versión y en la auditoría, fuera del hash), copia de la política productiva del tipo, hash canónico SHA-256 (esquema 1, contenido exacto de A5.1) y decisión registrada. Vigencias aprobadas solapadas se rechazan (409 `effective_overlap`).
- **Escalado** proporcional con 6 decimales y redondeo por línea; el residuo nunca se reparte solo: lo absorbe la línea de balance explícita (dentro de su tolerancia) o, sin ella, un residuo mayor que la tolerancia bloquea (409 `rounding_residual_out_of_tolerance`).
- **Comparador** de dos versiones: cabecera, líneas por número, totales por material en la unidad base, parámetros por código y adjuntos por SHA-256. Solo informa.
- **Versiones elegibles** de un producto en una fecha (aprobadas, vigentes, de recetas activas).
- **Pantallas**: Recetas (lista y ficha con versiones), Tipos de receta, Versión (cabecera, componentes, parámetros, adjuntos, flujo, decisiones, escalado), Comparar y Versiones elegibles.

## 2. Evidencia por criterio

| Criterio | Evidencia |
| --- | --- |
| Flujo completo: crear, enviar, rechazar, clonar, aprobar, hash, obsoleta, auditoría | `test_recipes_api.py::test_full_flow_reject_clone_approve` y E2E |
| Control dual (crear, editar o enviar impide aprobar, devolver o rechazar) | `test_dual_control_blocks_author`, `test_dual_control_also_blocks_return` |
| Devolver a borrador: motivo, decisión `return`, auditoría, permisos, reenvío con el mismo número | `test_return_to_draft_is_not_final`, `test_review_returns_to_draft_by_sql`, `recipes.test.tsx` y E2E |
| Rechazada sigue siendo final y se clona | `test_rejected_stays_final_and_is_cloned` |
| Política de la empresa: valor por defecto, solo corporativo, motivo, auditoría, aislamiento | `test_company_policy`, `recipes.test.tsx` |
| En revisión no se escriben política, hash ni aprobación por SQL directo | `test_review_cannot_write_approval_fields` |
| Escritura de hijos frente a envío (bloqueo de la versión) | `test_child_write_waits_for_submit_and_sees_review`, `test_submit_waits_for_child_write` |
| Clonación frente a edición (bloqueo y recarga de la fuente) | `test_clone_waits_for_edit_and_copies_committed_content` |
| Tamaño total de adjuntos por versión | `test_attachments_total_size_is_limited` |
| Inmutabilidad fuera de borrador por API | `test_full_flow_reject_clone_approve` (409 `version_not_draft`) y E2E |
| Inmutabilidad en PostgreSQL con SQL directo (cabecera, vigencia, hash, hijos, borrado) | `test_recipes_integrity.py`: `test_approved_version_is_immutable_in_the_database`, `test_obsolete_is_the_only_change_allowed`, `test_transitions_follow_the_state_machine`, `test_versions_are_born_as_drafts` |
| Decisiones solo de inserción | `test_decisions_are_append_only` |
| Vigencias aprobadas sin solape (EXCLUDE gist) | `test_overlapping_approved_versions_are_excluded`, `test_effective_overlap_is_rejected` (API) |
| Elegibles por fecha, límites incluidos | `test_closed_ranges_do_not_overlap`, `test_full_flow_reject_clone_approve` y E2E |
| Transiciones inválidas | `test_invalid_transitions` |
| Materiales repetidos según política, líneas distinguibles | `test_repeated_materials_follow_policy`, `test_line_constraints` |
| Reglas de línea (unidad convertible, tolerancias, balance único, sin float) | `test_line_rules` |
| Hash canónico: documento exacto, excluye vigencia, número, estado, actores y control dual; cualquier dato o política productiva lo cambia | `test_hash_matches_canonical_document`, `test_same_content_same_hash_any_change_differs`, `test_dual_control_is_governance_not_content`, `test_productive_policy_changes_the_hash` |
| Escalado 1.000 → 4.000, conversión t y g, residuo con y sin balance, rango, determinismo | `test_recipes_scaling.py` (11 pruebas) y E2E |
| Parámetros y validación | `test_parameters_and_validation` |
| Adjuntos (tipo real, tamaño, duplicado, vinculante en el hash, descarga segura) | `test_attachments` |
| Permisos por rol, 401/403/404, aislamiento entre empresas, 400 neutral en el cuerpo | `test_recipes_access.py` (13 pruebas) |
| Alcance de planta: solo aprobadas y obsoletas de recetas activas; sin escritura | `test_plant_scope_sees_only_published_and_active`, `test_plant_assignment_cannot_write` |
| Rechazos auditados | `test_denials_are_audited` |
| Seeds idempotentes, sin aprobaciones automáticas | `test_recipes_seed.py` |
| Migraciones reversibles y sobre el Sprint 04 | `test_migrations_recipes.py`, `test_migrations_rotational_speed.py` |
| OpenAPI igual a la implementación | `test_openapi.py` |
| Pantallas, filtros en la URL, estados y permisos | `recipes.test.tsx` (17 pruebas) |
| Demostración en navegador real | `e2e/recipes.spec.ts` (3 pasos) |

## 3. Decisiones e interpretaciones

Aplicadas de `SPRINT-05.md` (A0 y A6): sin atributos externos en el componente; solo cantidades proporcionales; porcentaje solo de consulta; balance explícito; `tolerance_mode` por línea; hash exacto de A5.1 sin vigencia; rendimiento informativo; aprobada inmutable; obsoleta controlada; una aprobada por receta y fecha; comparador solo informativo.

Interpretaciones propias, para revisar:

1. **Devolver a borrador** (corregido en la revisión): acción propia, distinta de rechazar. `in_review → draft` con motivo obligatorio y decisión `return`; usa `recipes.approve` y el control dual, igual que aprobar y rechazar. Conserva número, contenido y los datos del envío anterior (el historial queda en las decisiones). `rejected` sigue siendo final y se corrige clonando.
2. **Control dual por empresa** (corregido en la revisión): `RecipePolicy`, una por empresa, dentro de la app de recetas; sin registro rige el valor por defecto (activo). La administra solo `recipes.manage_policy` corporativo (nuevo permiso, solo del Administrador corporativo), con motivo y auditoría `recipes.policy_updated`. Al migrar, cada empresa con tipos recibe una política que exige control dual si alguno de sus tipos lo exigía (lo más estricto); al revertir, cada tipo toma el valor de su empresa. El control dual es gobernanza y no entra en el hash (sección 10). Aplica a aprobar, devolver y rechazar; autores = quien creó, quien envió y quien editó.
3. **Solape**: se rechaza con 409; no se cierra sola la vigencia de la versión anterior (hay que marcarla obsoleta o aprobar una vigencia que no se solape).
4. **Permisos de escritura solo corporativos.** Con alcance de planta solo se consulta (aprobadas y obsoletas de recetas activas). El Operario no ve recetas hasta las órdenes (Sprint 06).
5. **Unidades**: la unidad de cada línea debe compartir dimensión con la base de la versión y con la del material; conversiones solo por factor (sin desplazamiento).
6. **Rango de escalado (P9) dentro del hash**, porque limita la producción. Rendimiento en (0, 100].
7. **Adjuntos en PostgreSQL** (bytea, 10 MB por archivo, 20 por versión y 50 MB en total, PDF/PNG/JPG/TXT/CSV con verificación de contenido). La abstracción de almacenamiento llega con el Sprint 06.
8. **Ruta de elegibles** bajo el producto: `/api/v1/catalog/products/{id}/eligible-recipe-versions/?date=`; sin fecha, la fecha local de la empresa.
9. **Líneas idénticas** = mismo material, fase y secuencia (restricción única en PostgreSQL).
10. **Usuarios de demostración** `formulador.a` y `aprobador.a` (alcance corporativo en DEMO-A), igual que `seed_assets_demo` crea los suyos. La semilla no aprueba nada.

## 4. Archivos

- Backend: `backend/apps/recipes/` (modelos, `access.py`, `services.py`, `validation.py`, `scaling.py`, `hashing.py`, `compare.py`, `serializers.py`, `views.py`, `urls.py`, `audit.py`, seeds) y migraciones `recipes.0001_initial`, `recipes.0002_integrity`, `recipes.0003_review_return_policy`, `recipes.0004_dual_control_out_of_hash`, `audit.0008_recipes_actions` y `audit.0009_recipes_return_policy`. Cambios pequeños en `config/settings.py`, `config/urls.py`, `security/authz.py`, `accounts/serializers.py` y `audit/models.py`.
- Frontend: `src/api/recipes.ts`, `src/pages/recipes/*` y registro en `router.ts`, `App.tsx`, `Sidebar.tsx` y capacidades.
- Pruebas: `backend/tests/test_recipes_*.py`, `recipes_support.py`, `frontend/src/pages/recipes/recipes.test.tsx`, `frontend/e2e/recipes.spec.ts`.
- Documentación: `docs/openapi/openapi-v1.yaml` (0.6.1), `docs/INSTALL.md`, este archivo. CI: semilla de recetas antes del E2E.

## 5. Integridad en PostgreSQL

- Llaves compuestas de misma empresa: producto, tipo, versión, material, tipo de equipo, adjunto y decisión.
- `rcp_ver_no_overlap`: `EXCLUDE USING gist (recipe_id =, daterange(effective_from, effective_to, '[]') &&) WHERE status = 'approved'`.
- Disparadores: `recipes_version_guard` (nace en borrador, transiciones válidas incluida la devolución, contenido congelado fuera de borrador, política copiada, hash y aprobación escritos solo en la transición a aprobada y congelados después, solo se borra un borrador), `recipes_child_guard` (componentes, parámetros y adjuntos solo cambian en borrador; lee el estado con `FOR SHARE`, así no compite con un envío o una aprobación en curso), `recipes_decision_guard` (decisiones solo de inserción) y `recipes_identity_guard` (identidad de tipo y receta).
- Checks: cantidades > 0, tolerancias por modo, una sola línea de balance, rangos de parámetros, vigencia, rango de escalado, aprobada con hash y obsoleta con actor.

## 6. Matriz de permisos

| Rol | view | compare | create / edit_draft / submit | approve (aprobar, devolver, rechazar) / obsolete | manage_types / manage_policy |
| --- | --- | --- | --- | --- | --- |
| Administrador corporativo | ✓ | ✓ | ✓ | ✓ | ✓ |
| Formulador (nuevo) | ✓ | ✓ | ✓ | | |
| Aprobador de recetas (nuevo) | ✓ | ✓ | | ✓ | |
| Calidad, Auditor | ✓ | ✓ | | | |
| Administrador de planta, Supervisor | ✓ | | | | |
| Operario | | | | | |

## 7. Comandos y resultados

| Comando | Resultado |
| --- | --- |
| `pytest` (suite completa, 6 bases con `--create-db`) | 543 correctas, 3 omitidas, 0 fallas tras la segunda revisión (incluye las de migración, concurrencia y hash) |
| `ruff check .` y `ruff format --check .` | Sin errores |
| `python manage.py makemigrations --check --dry-run` | Sin cambios |
| `npm run typecheck`, `npm test`, `npm run build` | Sin errores; Vitest 98/98 |
| `npm run e2e` (todas las especificaciones, base desechable) | 16/16, incluidas las 3 de recetas |
| `python scripts/check_secrets.py` | Sin secretos |
| Contrato OpenAPI (`test_openapi.py` y referencias) | Correcto, 0.6.1 |

## 8. Riesgos y deuda

- Adjuntos en la base: aceptable con 20 por versión, 10 MB por archivo y 50 MB en total; migrar a almacenamiento abstraído en el Sprint 06.
- Sin pantalla de historial de auditoría por receta (la auditoría queda registrada y se consulta en Seguridad › Auditoría).
- El rendimiento con recetas de 500 líneas no se midió con carga.

## 9. Revisión arquitectónica del PR 11

| Hallazgo | Corrección | Pruebas |
| --- | --- | --- |
| 1. «Devolver a borrador» distinto de rechazar | Transición `in_review → draft`, motivo obligatorio, decisión `return` (solo inserción), auditoría `recipes.version_returned`, `POST /recipe-versions/{id}/return/`, OpenAPI, botón «Devolver a borrador» con motivo, capacidad `return`. `rejected` sigue final. | `test_return_to_draft_is_not_final`, `test_rejected_stays_final_and_is_cloned`, `test_dual_control_also_blocks_return`, `test_review_returns_to_draft_by_sql`, Vitest y E2E |
| 2. Control dual por empresa | `RecipePolicy` (migración `recipes.0003` con traslado de datos reversible), `GET/PATCH /recipe-policies/{empresa}/`, permiso `recipes.manage_policy` corporativo, panel en Tipos de receta; el campo sale del tipo, su formulario y su OpenAPI. | `test_company_policy`, `test_dual_control_blocks_author`, `test_migrations_recipes.py`, Vitest |
| 3. Disparador de versión en revisión | `recipes_version_guard` rechaza cambiar `policy_snapshot`, `hash_schema`, `content_hash`, `approved_by` y `approved_at` salvo en la transición a aprobada (tampoco al rechazar o devolver). | `test_review_cannot_write_approval_fields` (SQL directo) |
| 4. Hijos frente a envío o aprobación | `recipes_child_guard` lee el estado con `SELECT … FOR SHARE`: la escritura del hijo espera al envío y, confirmado, se rechaza; el envío espera a la escritura en curso. | `test_child_write_waits_for_submit_and_sees_review`, `test_submit_waits_for_child_write` |
| 5. Clonación frente a edición | `clone_version` bloquea (`FOR UPDATE`) y recarga la versión fuente después de bloquear la receta; copia lo confirmado. | `test_clone_waits_for_edit_and_copies_committed_content` |
| Menor: tamaño total de adjuntos | 50 MB por versión además de 10 MB por archivo (409 `attachments_too_large`), con la versión bloqueada. | `test_attachments_total_size_is_limited` |

Las tres pruebas concurrentes son deterministas: una transacción toma el bloqueo y espera; la prueba verifica en `pg_stat_activity` que la otra quedó esperando antes de soltarla. Se comprobó que **fallan sin las correcciones** (sin `FOR SHARE` y sin bloquear la fuente) y pasan con ellas.

## 10. Segunda revisión: el control dual sale del hash

`require_dual_control` es gobernanza, no contenido productivo.

- **En el hash** (sin cambios en la forma, `hash_schema = 1`): la política productiva del tipo, `sum_rule`, `sum_tolerance_percent` y `allow_repeated_materials`. `hashing.productive_policy` toma solo esas claves, así que ninguna otra puede entrar por error.
- **Fuera del hash**: `require_dual_control`. Al aprobar, `policy_snapshot` guarda solo la política productiva y el valor de control dual aplicado queda en `RecipeVersion.dual_control_applied` (obligatorio en aprobadas y obsoletas, protegido por `recipes_version_guard` igual que el hash) y en la auditoría (`details.dual_control` de `recipes.version_approved`, `version_returned` y `version_rejected`). La API sigue mostrando `policy.require_dual_control`: el aplicado en lo aprobado, el vigente de la empresa en lo demás.
- **Migración `recipes.0004`**: agrega el campo y traslada las versiones ya aprobadas de bases de desarrollo (el valor sale de `policy_snapshot` hacia el campo nuevo). Su `content_hash` no se reescribe. Es reversible.

| Prueba pedida | Prueba |
| --- | --- |
| Misma fórmula con doble control activo e inactivo produce el mismo `content_hash` | `test_dual_control_is_governance_not_content` (API, dos aprobaciones con la política cambiada) y `test_same_content_same_hash_any_change_differs` (cálculo directo) |
| Cambiar una política productiva sí cambia el hash | `test_productive_policy_changes_the_hash` (API, tolerancia de suma) y `test_same_content_same_hash_any_change_differs` (las tres claves) |
| La aprobación conserva y audita el valor de doble control aplicado | `test_dual_control_is_governance_not_content` (campo, auditoría y valor intacto tras volver a cambiar la política) |
| Migración y disparador | `test_dual_control_leaves_the_policy_snapshot_and_back`, `test_review_cannot_write_approval_fields` |
