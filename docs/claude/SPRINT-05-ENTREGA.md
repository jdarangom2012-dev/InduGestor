# Sprint 05: entrega de Claude

Recetas, fórmulas y control de versiones. Rama `claude/sprint-05-recetas`, creada sobre la rama del PR 8 (cambiar rol, que a su vez parte del PR 7 del Sprint 04) más la documentación aprobada del Sprint 05 (`6cae3e4`). El PR apunta a `main`; mientras los PR 7 y 8 no se fusionen, su diff incluye también esos cambios.

**Declaraciones.**

- El PR no se fusionó; espera la revisión arquitectónica.
- No cambian el logo, el login, el modelo de usuario ni la arquitectura. No se modificó HMI Lite.
- No hay PLC, OPC UA, Modbus, simuladores, direcciones, registros, NodeId, credenciales ni tokens.
- No se implementó el importador (Sprint 06) ni nada del backlog A7 (`RecipeOutput`, grupos de sustitución, sustitutos, coproductos).
- Los permisos usan `RoleAssignment` y el alcance existente; unidades y conversiones son las del Sprint 03.
- Las decisiones A0 y A6 de `SPRINT-05.md` se aplicaron tal como se aprobaron. Las interpretaciones propias están en la sección 3.

## 1. Resumen funcional

- **Tipos de receta** por empresa, con política: regla de suma (`equal_base` con tolerancia en %, o `none`), materiales repetidos permitidos o no, y control dual (activo por defecto).
- **Recetas** por producto y tipo. Código, empresa, producto y tipo son inmutables (también en PostgreSQL).
- **Versiones** con cabecera (cantidad base = lote nominal, unidad, rendimiento esperado informativo, rango opcional de escalado, vigencia), componentes, parámetros de proceso y adjuntos.
- **Flujo**: borrador → en revisión → aprobada | rechazada; aprobada → obsoleta. Una rechazada o aprobada no cambia más: se corrige o se modifica **clonándola**.
- **Aprobación**: control dual, copia de la política del tipo, hash canónico SHA-256 (esquema 1, contenido exacto de A5.1) y decisión registrada. Vigencias aprobadas solapadas se rechazan (409 `effective_overlap`).
- **Escalado** proporcional con 6 decimales y redondeo por línea; el residuo nunca se reparte solo: lo absorbe la línea de balance explícita (dentro de su tolerancia) o, sin ella, un residuo mayor que la tolerancia bloquea (409 `rounding_residual_out_of_tolerance`).
- **Comparador** de dos versiones: cabecera, líneas por número, totales por material en la unidad base, parámetros por código y adjuntos por SHA-256. Solo informa.
- **Versiones elegibles** de un producto en una fecha (aprobadas, vigentes, de recetas activas).
- **Pantallas**: Recetas (lista y ficha con versiones), Tipos de receta, Versión (cabecera, componentes, parámetros, adjuntos, flujo, decisiones, escalado), Comparar y Versiones elegibles.

## 2. Evidencia por criterio

| Criterio | Evidencia |
| --- | --- |
| Flujo completo: crear, enviar, rechazar, clonar, aprobar, hash, obsoleta, auditoría | `test_recipes_api.py::test_full_flow_reject_clone_approve` y E2E |
| Control dual (crear, editar o enviar impide aprobar o rechazar) | `test_dual_control_blocks_author` |
| Inmutabilidad fuera de borrador por API | `test_full_flow_reject_clone_approve` (409 `version_not_draft`) y E2E |
| Inmutabilidad en PostgreSQL con SQL directo (cabecera, vigencia, hash, hijos, borrado) | `test_recipes_integrity.py`: `test_approved_version_is_immutable_in_the_database`, `test_obsolete_is_the_only_change_allowed`, `test_transitions_follow_the_state_machine`, `test_versions_are_born_as_drafts` |
| Decisiones solo de inserción | `test_decisions_are_append_only` |
| Vigencias aprobadas sin solape (EXCLUDE gist) | `test_overlapping_approved_versions_are_excluded`, `test_effective_overlap_is_rejected` (API) |
| Elegibles por fecha, límites incluidos | `test_closed_ranges_do_not_overlap`, `test_full_flow_reject_clone_approve` y E2E |
| Transiciones inválidas | `test_invalid_transitions` |
| Materiales repetidos según política, líneas distinguibles | `test_repeated_materials_follow_policy`, `test_line_constraints` |
| Reglas de línea (unidad convertible, tolerancias, balance único, sin float) | `test_line_rules` |
| Hash canónico: documento exacto, excluye vigencia, número, estado y actores; cualquier dato productivo lo cambia | `test_hash_matches_canonical_document`, `test_same_content_same_hash_any_change_differs` |
| Escalado 1.000 → 4.000, conversión t y g, residuo con y sin balance, rango, determinismo | `test_recipes_scaling.py` (11 pruebas) y E2E |
| Parámetros y validación | `test_parameters_and_validation` |
| Adjuntos (tipo real, tamaño, duplicado, vinculante en el hash, descarga segura) | `test_attachments` |
| Permisos por rol, 401/403/404, aislamiento entre empresas, 400 neutral en el cuerpo | `test_recipes_access.py` (13 pruebas) |
| Alcance de planta: solo aprobadas y obsoletas de recetas activas; sin escritura | `test_plant_scope_sees_only_published_and_active`, `test_plant_assignment_cannot_write` |
| Rechazos auditados | `test_denials_are_audited` |
| Seeds idempotentes, sin aprobaciones automáticas | `test_recipes_seed.py` |
| Migraciones reversibles y sobre el Sprint 04 | `test_migrations_recipes.py`, `test_migrations_rotational_speed.py` |
| OpenAPI igual a la implementación | `test_openapi.py` |
| Pantallas, filtros en la URL, estados y permisos | `recipes.test.tsx` (13 pruebas) |
| Demostración en navegador real | `e2e/recipes.spec.ts` (3 pasos) |

## 3. Decisiones e interpretaciones

Aplicadas de `SPRINT-05.md` (A0 y A6): sin atributos externos en el componente; solo cantidades proporcionales; porcentaje solo de consulta; balance explícito; `tolerance_mode` por línea; hash exacto de A5.1 sin vigencia; rendimiento informativo; aprobada inmutable; obsoleta controlada; una aprobada por receta y fecha; comparador solo informativo.

Interpretaciones propias, para revisar:

1. **«Devolver» = rechazar.** No hay estado «devuelta»: la rechazada es final y se corrige clonándola. Transiciones: `draft→in_review`, `in_review→approved|rejected`, `approved→obsolete`.
2. **Control dual en el tipo de receta** (activo por defecto), no por empresa, para no cambiar el modelo organizacional. Aplica a aprobar y rechazar; autores = quien creó, quien envió y quien editó.
3. **Solape**: se rechaza con 409; no se cierra sola la vigencia de la versión anterior (hay que marcarla obsoleta o aprobar una vigencia que no se solape).
4. **Permisos de escritura solo corporativos.** Con alcance de planta solo se consulta (aprobadas y obsoletas de recetas activas). El Operario no ve recetas hasta las órdenes (Sprint 06).
5. **Unidades**: la unidad de cada línea debe compartir dimensión con la base de la versión y con la del material; conversiones solo por factor (sin desplazamiento).
6. **Rango de escalado (P9) dentro del hash**, porque limita la producción. Rendimiento en (0, 100].
7. **Adjuntos en PostgreSQL** (bytea, 10 MB, PDF/PNG/JPG/TXT/CSV con verificación de contenido). La abstracción de almacenamiento llega con el Sprint 06.
8. **Ruta de elegibles** bajo el producto: `/api/v1/catalog/products/{id}/eligible-recipe-versions/?date=`; sin fecha, la fecha local de la empresa.
9. **Líneas idénticas** = mismo material, fase y secuencia (restricción única en PostgreSQL).
10. **Usuarios de demostración** `formulador.a` y `aprobador.a` (alcance corporativo en DEMO-A), igual que `seed_assets_demo` crea los suyos. La semilla no aprueba nada.

## 4. Archivos

- Backend: `backend/apps/recipes/` (modelos, `access.py`, `services.py`, `validation.py`, `scaling.py`, `hashing.py`, `compare.py`, `serializers.py`, `views.py`, `urls.py`, `audit.py`, seeds) y migraciones `recipes.0001_initial`, `recipes.0002_integrity`, `audit.0008_recipes_actions`. Cambios pequeños en `config/settings.py`, `config/urls.py`, `security/authz.py`, `accounts/serializers.py` y `audit/models.py`.
- Frontend: `src/api/recipes.ts`, `src/pages/recipes/*` y registro en `router.ts`, `App.tsx`, `Sidebar.tsx` y capacidades.
- Pruebas: `backend/tests/test_recipes_*.py`, `recipes_support.py`, `frontend/src/pages/recipes/recipes.test.tsx`, `frontend/e2e/recipes.spec.ts`.
- Documentación: `docs/openapi/openapi-v1.yaml` (0.6.0), `docs/INSTALL.md`, este archivo. CI: semilla de recetas antes del E2E.

## 5. Integridad en PostgreSQL

- Llaves compuestas de misma empresa: producto, tipo, versión, material, tipo de equipo, adjunto y decisión.
- `rcp_ver_no_overlap`: `EXCLUDE USING gist (recipe_id =, daterange(effective_from, effective_to, '[]') &&) WHERE status = 'approved'`.
- Disparadores: `recipes_version_guard` (nace en borrador, transiciones válidas, contenido congelado fuera de borrador, hash y aprobación congelados, solo se borra un borrador), `recipes_child_guard` (componentes, parámetros y adjuntos solo cambian en borrador), `recipes_decision_guard` (decisiones solo de inserción) y `recipes_identity_guard` (identidad de tipo y receta).
- Checks: cantidades > 0, tolerancias por modo, una sola línea de balance, rangos de parámetros, vigencia, rango de escalado, aprobada con hash y obsoleta con actor.

## 6. Matriz de permisos

| Rol | view | compare | create / edit_draft / submit | approve / obsolete | manage_types |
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
| `pytest` (suite completa, 6 bases con `--create-db`) | 537 correctas, 3 omitidas; la única falla (reversión de `catalog.0005`) se corrigió con la dependencia de `recipes.0001` y las 12 pruebas de migración pasan |
| `ruff check .` y `ruff format --check .` | Sin errores |
| `python manage.py makemigrations --check --dry-run` | Sin cambios |
| `npm run typecheck`, `npm test`, `npm run build` | Sin errores; Vitest 97/97 |
| `npm run e2e` (todas las especificaciones, base desechable) | 17/17, incluidas las 3 de recetas |
| `python scripts/check_secrets.py` | Sin secretos |
| Contrato OpenAPI (`test_openapi.py` y referencias) | Correcto, 0.6.0 |

## 8. Riesgos y deuda

- El diff del PR incluye los PR 7 y 8 hasta que se fusionen.
- Adjuntos en la base: aceptable con 20 por versión y 10 MB; migrar a almacenamiento abstraído en el Sprint 06.
- Sin pantalla de historial de auditoría por receta (la auditoría queda registrada y se consulta en Seguridad › Auditoría).
- El rendimiento con recetas de 500 líneas no se midió con carga.
