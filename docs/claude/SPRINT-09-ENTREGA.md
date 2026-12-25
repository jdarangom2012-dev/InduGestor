# Sprint 09: entrega de Claude

Calidad en proceso y liberación. La rama es `claude/sprint-09`, creada desde `main` (`3078f78`). Sigue `docs/sprints/SPRINT-09.md`, incluida la sección «Decisiones de producto» aprobada por Juan el 2026-12-23, y los ajustes del ADR-0005.

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Nada se conecta a PLC, OPC UA, Modbus, SCADA, HMI Lite ni simuladores. Los resultados se registran a mano; no hay lectura automática de instrumentos.
- No se guardan IP, puertos, direcciones PLC, registros, NodeId, tags, credenciales, tokens ni certificados.
- No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de salida.
- Los permisos usan `RoleAssignment` y el alcance existente. Una referencia ajena en el cuerpo responde 400 neutral; un recurso directo fuera del alcance responde 404.
- Pruebas, seeds y E2E usan datos ficticios.

## 1. Resumen funcional

**Planes de calidad**
- `QualityPlan` por empresa, producto y etapa (en proceso o producto terminado). Un plan activo por producto y etapa; código único por empresa.
- `QualityPlanVersion` con el ciclo borrador → enviada → aprobada → obsoleta, y devolución de enviada a borrador. Una sola versión abierta por plan. Al aprobar, la aprobada anterior pasa a obsoleta.
- La versión fija la frecuencia de muestreo (por lote, cada N baches, cada X minutos o manual), la vigencia y la huella SHA-256 de su contenido.
- `QualityParameter`: numérico (objetivo, mínimo y máximo inclusivos o exclusivos, unidad), sí o no (valor esperado), texto, o lista de opciones (2 a 30, al menos una conforme). Cada parámetro puede ser obligatorio y crítico. Hasta 100 por versión.
- Diseña `quality.design_plan` (Calidad); aprueba, devuelve y declara obsoleta `quality.approve_plan` (Jefe de calidad y Administrador corporativo).

**Inspecciones**
- `Inspection` sobre un lote producido (`Batch`), con la ejecución del lote cuando existe. Copia la versión aprobada vigente del plan (`plan_snapshot`), así que un cambio posterior del plan no altera inspecciones pasadas.
- `InspectionResult`: uno por parámetro y muestra. La conformidad la calcula el servidor con aritmética decimal (6 decimales). Un valor fuera de límites es no conforme automáticamente.
- Un parámetro crítico no conforme bloquea el lote de inmediato con una decisión automática. Uno no crítico deja la muestra en revisión humana.
- `InspectionEvidence`: PDF, JPG y PNG hasta 10 MB, hasta 10 por inspección, guardados en el almacenamiento del servidor. Se valida la firma real del archivo, no la extensión. La descarga sale con `nosniff`, `attachment` y CSP restrictiva.
- Completar exige los parámetros obligatorios. La inspección completada es inmutable.

**Decisiones sobre el lote**
- `QualityDecision` de solo inserción: liberado, bloqueado o liberado con condición. Guarda el estado anterior, el motivo, si fue automática y si usó el permiso especial.
- Liberar exige la ejecución cerrada y, por cada etapa con plan aprobado, que la última inspección completada exista y no sea no conforme, y que no haya inspecciones abiertas. Una muestra nueva conforme no libera sola: alguien de calidad decide.
- Bloquear exige motivo. Liberar con condición exige motivo y `quality.override_block`.
- `expected_status` evita que dos personas decidan sobre el mismo estado a la vez (409 `quality_status_changed`).

**Inventario**
- El lote de inventario de un lote producido nace en cuarentena mientras el lote espera decisión. Liberado (o con condición) pasa a disponible; bloqueado, a bloqueado.
- `QualityPolicy` por planta: `allow_pending_consumption` (por defecto no) deja disponible el lote pendiente.
- El estado de un lote producido ya no se cambia desde inventario (409 `quality_controlled`); solo con una decisión de calidad.

**Bandeja de pendientes**
- Se calcula al consultar (`/quality/pending/?plant=`): muestras debidas según la frecuencia del plan y lotes terminados que esperan decisión. No hay proceso en segundo plano.

**No conformidades**
- `NonConformance` por planta, con código NC-00001 consecutivo, severidad (menor, mayor, crítica), lote e inspección opcionales.
- Abierta → en tratamiento → cerrada, o abierta → cerrada con disposición. Disposición: reproceso, desecho, uso con condición o devolución al proveedor. Cerrada es definitiva.

**Reglas de secuencia y limpiezas**
- `SequenceRule` por empresa y, opcionalmente, por línea. Origen: la receta o un material de la ejecución anterior en la línea; destino: la receta que se va a iniciar.
- Acción `block`: el inicio responde 409 `sequence_restricted`. Acción `require_cleaning`: 409 `cleaning_required` si no hay una limpieza registrada en la línea después de la última ejecución, o si venció la vigencia opcional en horas.
- Las reglas no se editan ni se borran: un mismo código crea la versión siguiente y desactiva la anterior.
- `CleaningRecord` de solo inserción: línea, tipo, inicio, fin, responsable y observación.
- La restricción se registra en el gancho de inicio del Sprint 07. El resultado de la evaluación queda en la foto de la ejecución y en el evento `RUN_STARTED` (`start_checks`). La cola de planificación muestra un aviso por orden (`sequence_warnings`).

**Pantallas**
- Menú «Calidad»: Pendientes, Inspecciones, Planes, No conformidades, Secuencias y Limpiezas.
- Inspección: captura por parámetro con límites a la vista, carga de evidencias y completar.
- Calidad del lote: estado, requisitos que faltan para liberar, inspecciones, historial de decisiones y no conformidades; acciones bloquear, liberar y liberar con condición.
- Plan: pestañas por versión, editor de parámetros en borrador y acciones del ciclo.
- Cola de planificación: columna de aviso de secuencia.

## 2. Evidencia por prueba obligatoria

| Prueba del sprint | Dónde |
| --- | --- |
| Evaluación de límites y precisión decimal | `test_quality.py::test_numeric_limits_inclusive_and_exclusive`, `test_numeric_precision_and_format_rejected`, `test_boolean_option_and_text_results` |
| Ciclo del plan, permisos y aprobación que deja obsoleta la anterior | `test_plan_lifecycle_and_approval_permission`, `test_second_approval_obsoletes_previous` |
| Versión aprobada inmutable también en PostgreSQL | `test_approved_version_is_immutable_in_postgresql` |
| Bloqueo automático por resultado crítico y liberación con historial | `test_demo_block_by_critical_result_then_release_with_history`, E2E `quality.spec.ts` |
| Liberar exige resultados completos; liberación condicional con permiso | `test_release_requires_complete_results`, `test_conditional_release_needs_reason_and_special_permission` |
| Decisión con estado desactualizado y cambio directo del estado rechazados | `test_stale_decision_and_direct_status_change_rejected` |
| Lote de inventario sigue el estado de calidad | `test_produced_lot_follows_quality_status` |
| Validación de evidencias (tipo real, tamaño, duplicado) | `test_evidence_validates_real_type_and_downloads_safely` |
| Alcance: 404 directo, 400 neutral en el cuerpo | `test_scope_and_neutral_references` |
| Sin plan aprobado y bandeja de pendientes | `test_no_approved_plan_and_pending_inbox` |
| Ciclo de no conformidades | `test_nonconformance_lifecycle` |
| Reglas por receta y por material, limpieza con vigencia y alcance de línea, versiones | `test_rule_by_recipe_blocks_start`, `test_rule_by_material_requires_cleaning_then_snapshot`, `test_cleaning_expires_and_rule_scope_by_line`, `test_rules_are_versioned_never_deleted`, `test_cleaning_record_is_insert_only` |
| Pantallas y permisos en la interfaz | `frontend/src/pages/quality/quality.test.tsx` (6 pruebas) |
| Contrato OpenAPI cubre todas las rutas | `test_openapi.py` |

## 3. Decisiones e interpretaciones para revisar

- **Muestras tardías.** Una muestra en proceso se puede registrar también después de cerrar la ejecución. La bandeja solo la pide mientras la ejecución está abierta.
- **Liberación con ejecución abierta.** Liberar exige la ejecución cerrada (`run_open`); bloquear no, para poder detener un lote en curso.
- **Lotes sin plan.** Si el producto no tiene plan aprobado en ninguna etapa, el lote sigue pendiente hasta que calidad lo libere a mano; no se libera solo. Esto evita inventar una regla productiva.
- **Lotes producidos antes del sprint.** La migración no cambia su estado de inventario; solo los lotes nuevos nacen en cuarentena.
- **Evidencias.** Se guardan con el almacenamiento por defecto de Django (`MEDIA_ROOT`). En producción conviene un volumen persistente o almacenamiento de objetos; queda en backlog.

## 4. Archivos

- `backend/apps/quality/`: modelos, migraciones `0001_initial`, `0002_integrity`, `0003_quality_manager_role`, acceso, servicios, serializadores, vistas, rutas y comandos `seed_quality_roles` y `seed_quality_demo`.
- `backend/apps/execution/`: la restricción de inicio puede devolver datos (`start_checks`) que quedan en la foto y en el evento `RUN_STARTED`.
- `backend/apps/inventory/services.py`: estado inicial del lote producido y 409 `quality_controlled`.
- `backend/apps/orders/views.py`: `sequence_warnings` en la cola.
- `backend/apps/audit/`: acciones de calidad (migración `0013_quality_actions`).
- `backend/apps/security/authz.py`, `config/settings`, `config/urls.py`, `apps/accounts/serializers.py`: registro de la app y capacidades.
- `frontend/src/api/quality.ts`, `frontend/src/pages/quality/*`, rutas, menú y capacidades.
- `frontend/e2e/quality.spec.ts`, `frontend/e2e/local.mjs`, `.github/workflows/ci.yml`.
- `docs/openapi/openapi-v1.yaml`, `docs/sprints/SPRINT-09.md`.

## 5. Integridad en PostgreSQL

- FK compuestas `(x_id, company_id)` en todas las relaciones entre tablas de empresa.
- Disparadores: plan sin borrado y con identidad fija; versión congelada desde el envío y con transiciones válidas; parámetros solo en borrador; inspección sin borrado, con lote de la planta, ejecución del lote y versión aprobada del producto y la etapa, y completada inmutable; resultados y evidencias de solo inserción, y resultado nuevo solo con la inspección abierta; decisión de solo inserción que bloquea la fila del lote y compara el estado anterior; el estado de calidad del lote solo cambia desde el disparador de decisiones, que también actualiza los lotes de inventario; no conformidad con transiciones válidas y cerrada definitiva; regla de secuencia sin borrado y solo desactivable; limpieza de solo inserción con la línea de la planta.
- Índices únicos parciales: un plan activo por producto y etapa, una versión abierta por plan, una regla activa por código.

## 6. Matriz de permisos

| Permiso | Admin. corporativo | Jefe de calidad | Calidad | Supervisor | Operario | Admin. de planta | Auditor |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `quality.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `quality.design_plan` | ✓ | ✓ | ✓ | | | | |
| `quality.approve_plan` | ✓ | ✓ | | | | | |
| `quality.inspect` | ✓ | ✓ | ✓ | | | | |
| `quality.decide` | ✓ | ✓ | ✓ | | | | |
| `quality.override_block` | ✓ | ✓ | | | | | |
| `quality.manage_sequence_rules` | ✓ | ✓ | | | | | |
| `quality.record_cleaning` | ✓ | ✓ | | ✓ | ✓ | | |
| `quality.manage_policy` | ✓ | ✓ | | | | ✓ | |

El rol «Jefe de calidad» es nuevo (rol de sistema, código `quality-manager`).

## 7. Comandos y resultados

| Comando | Resultado |
| --- | --- |
| `ruff check .` y `ruff format --check .` | Sin hallazgos; 344 archivos formateados |
| `manage.py check` y `makemigrations --check --dry-run` | Sin problemas; sin migraciones pendientes |
| `pytest` completo (PostgreSQL 18 de Docker, en 4 bloques) | 772 pasan, 3 omitidas, 0 fallas |
| `pytest tests/test_quality.py` | 24 pasan (también en PostgreSQL 16) |
| `npx tsc --noEmit`, `npx vitest run`, `npm run build` | Sin errores; 126 pruebas pasan; build correcto |
| E2E completas (`npm run e2e:local`, Chrome) | 28 pasan, incluidas las 3 de `quality.spec.ts` |

## 8. Riesgos y deuda

- Las evidencias viven en el disco del servidor; falta definir respaldo y almacenamiento persistente para producción.
- La bandeja calcula al consultar; con muchas ejecuciones abiertas por planta puede volverse lenta. Se puede paginar o materializar más adelante.
- La regla por material mira los consumos registrados de la ejecución anterior; si la planta no registra consumos, solo aplican las reglas por receta.
- **Backlog:** inspección de materia prima en la recepción; antivirus de evidencias; certificado de análisis imprimible; gráficos de control estadístico; lectura automática de instrumentos.

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Capas.** El app `quality` sigue el patrón del proyecto: acceso, servicios con `Conflict(code)`, vistas con parámetros estrictos y auditoría de denegados. Ejecución, inventario y órdenes solo lo usan con importaciones diferidas (`lot_status_for_batch`, `sequence_warnings`) y por el gancho de restricción de inicio que ya existía desde el Sprint 07.
- **Fuente de verdad.** El estado de calidad del lote no se escribe desde Python: lo cambia el disparador de decisiones, que también ajusta el lote de inventario. Una escritura directa o una decisión con el estado anterior desactualizado la rechaza PostgreSQL.
- **Inmutabilidad.** Decisiones, resultados, evidencias y limpiezas son de solo inserción; la versión aprobada del plan, la inspección completada y la no conformidad cerrada no cambian. La inspección guarda su propia copia del plan.
- **Sin reglas inventadas.** La liberación nunca es automática, y lo que falta para liberar se muestra en pantalla. La frecuencia de muestreo, los límites y la criticidad vienen del plan que aprueba calidad.
- **Alcance.** Los planes y las reglas son de la empresa, como las recetas: se diseñan con alcance corporativo y se consultan con cualquier permiso de calidad en la empresa. Inspecciones, decisiones, no conformidades y limpiezas son de la planta. Una referencia ajena en el cuerpo responde 400 neutral y un recurso directo, 404.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.

## 10. Guion de demostración

Con los seeds de demostración (`seed_quality_demo` crea `calidad.a`, Calidad con alcance en DEMO-A, y `jefe.calidad.a`, Jefe de calidad):

1. `calidad.a` crea en Calidad → Planes el plan de producto terminado de MASA-001 con el parámetro crítico HUM (10 a 12 %), lo guarda y lo envía.
2. `jefe.calidad.a` lo aprueba; la versión queda inmutable.
3. `supervisor.a` produce un lote de MASA-001 en L-02 y lo cierra. El lote de inventario nace en cuarentena y aparece en Calidad → Pendientes.
4. `calidad.a` toma una muestra con HUM 12,5: el lote queda bloqueado al instante por una decisión automática.
5. Toma una muestra nueva con HUM 11: el lote sigue bloqueado.
6. Libera el lote con motivo. El historial muestra las dos decisiones y el lote de inventario pasa a disponible.

La prueba E2E `frontend/e2e/quality.spec.ts` recorre los pasos 2 a 6 en navegador real.
