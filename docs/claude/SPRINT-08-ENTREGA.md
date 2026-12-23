# Sprint 08: entrega de Claude

Consumo de materiales, inventario operativo y trazabilidad. La rama es `claude/sprint-08`, creada desde `main` (`53d873a`). Sigue `docs/sprints/SPRINT-08.md`, incluidas las secciones «Ajustes de importación de órdenes» y «Origen de los consumos», y los ajustes del ADR-0005.

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Nada se conecta a PLC, OPC UA, Modbus, SCADA, HMI Lite ni simuladores. Los consumos automáticos (`hmi_lite`, `existing_scada`) tienen su contrato en el servicio, pero ningún adaptador los envía todavía.
- Las ubicaciones son lógicas. No se guardan IP, puertos, direcciones PLC, registros, NodeId, tags, credenciales, tokens ni certificados.
- No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de salida.
- Los permisos usan `RoleAssignment` y el alcance existente. Una referencia ajena en el cuerpo responde 400 neutral; un recurso directo fuera del alcance responde 404.
- Pruebas, seeds y E2E usan datos ficticios. Los archivos reales AORD/AMAT no entran al repositorio.

## 1. Resumen funcional

**Terceros (catálogo)**
- `ThirdParty` por empresa: código, nombre, persona natural o jurídica, identificación tributaria y país ISO. Sin contactos ni credenciales.
- Sirven como propietario de un lote (maquila). Permiso nuevo `catalog.manage_third_parties`, de nivel empresa.

**Ubicaciones y recipientes**
- `StorageLocation` por planta, de tres tipos: bodega, línea y proceso.
- Una ubicación de línea o de proceso pertenece a una línea activa de la planta. Una de proceso puede tener un recipiente: un equipo con `storage_capacity` y su unidad (campos nuevos de `Equipment`).
- El nivel de una tolva, silo o tanque es su saldo; la capacidad se valida al entrar material.
- Material asignado opcional; si es exclusivo, la ubicación rechaza otro material (409 `location_material_mismatch`).
- `TransferRoute` opcional entre ubicaciones. Solo se exige si la política de la planta lo pide (`require_routes`).
- `StationType` por empresa para clasificar los consumos por estación (dosificación, adición manual, etc.).

**Lotes**
- `InventoryLot` por empresa: material o producto, código, propietario opcional, vencimiento y estado (disponible, cuarentena, bloqueado, vencido, consumido).
- Un mismo código para el mismo material y propietario reutiliza el lote. Con otro propietario responde 409 `lot_owner_mismatch`.
- Si el material controla vencimiento, la fecha es obligatoria.
- La identidad del lote (empresa, material o producto, código, propietario) no cambia y el lote no se borra; lo impide PostgreSQL.
- Un lote producido nace del `Batch` de ejecución (entrada de producción) y enlaza la genealogía hacia adelante.

**Saldos y movimientos**
- `InventoryBalance` por ubicación y lote, en la unidad base del material, con 6 decimales. Solo cambia mediante un movimiento: un trigger de PostgreSQL lo actualiza y rechaza cualquier escritura directa.
- `InventoryMovement` es de solo inserción. Tipos: recepción, entrada de producción, entrega a línea, traslado, devolución, consumo, ajuste positivo, ajuste negativo y contramovimiento.
- Reglas de origen y destino: la entrega va de bodega a línea o proceso; la devolución, de línea o proceso a bodega; el traslado, entre cualquier par.
- Los ajustes exigen motivo (10 a 500 caracteres) y el permiso `inventory.adjust`.
- Saldo negativo: rechazado (409 `insufficient_balance`), salvo en ubicaciones de línea cuando la política de la planta lo permite.
- Corregir es revertir: el contramovimiento referencia el original, exige motivo y no se repite (409 `already_reversed`). Un consumo se revierte desde su consumo (409 `consumption_reversal_required`).
- Cantidades en cualquier unidad convertible a la base del material; otra dimensión responde 400 en el campo de la unidad.

**Consumo de materiales**
- `MaterialConsumption` enlaza ejecución, lote producido, línea del requerimiento (del snapshot), lote consumido, ubicación, bache y tipo de estación. Genera su movimiento de consumo y su vínculo de genealogía en la misma transacción.
- Origen según el destino de ejecución de la línea:
  - `manual_terminal`: lo registra el operario en la terminal mientras la ejecución está abierta. Una ejecución cerrada responde 409 `run_closed`.
  - `hmi_lite` o `existing_scada`: la terminal no registra; un consumo manual responde 409 `execution_owned_externally`. Si la política lo pide (`validate_automatic`), el consumo automático queda pendiente de validación por un supervisor.
- Ubicación por defecto: la del requerimiento, luego la de proceso de la línea que tenga asignado ese material y, al final, la ubicación de línea.
- Excepciones: lote en cuarentena o bloqueado, vencido, o de otro propietario que el lote producido. Exigen el permiso `inventory.approve_consumption` y un motivo; sin ellos responde 409 `exception_required` con la lista de excepciones.
- El operario escanea el código impreso del lote. `GET /inventory-lots/scan/` responde 400 neutral si no existe o no está a su alcance.
- Corrección: el contraconsumo devuelve el material a su ubicación, exige motivo y no se repite.

**Conciliación teórico-real**
- Teórico = cantidad del requerimiento (convertida a la base) × producido (buena + rechazo + reproceso) / cantidad planeada de la orden.
- Por línea de requerimiento: teórico, real, diferencia, lotes usados y si el lote difiere del previsto por el ERP. Más los materiales consumidos fuera de la receta.
- Por bache y por tipo de estación cuando existen.
- Estado según la tolerancia de la planta (`consumption_tolerance`): dentro, faltante, exceso, sin consumo o no planeado.

**Trazabilidad**
- Hacia atrás desde un lote producido y hacia adelante desde un lote de material, hasta 12 niveles y 500 nodos (si se alcanza el límite, `truncated`).
- Los vínculos en plantas fuera del alcance del usuario no se muestran; se cuentan en `hidden`.
- Exportación CSV con el permiso `inventory.export_traceability`.

**Importación de órdenes (ajustes del sprint)**
- Destinos opcionales del perfil: lote del ERP, baches del ERP, código de receta (con equivalencia de tipo `recipe`), ubicación de destino (equivalencia `storage_location`), y por línea lote previsto, fase y ubicación.
- El lote del ERP se usa como código del lote producido al iniciar. Un código repetido en la planta responde 409 `duplicate_batch_code`.
- Una receta de otro producto o un código sin equivalencia es un error de la fila.
- Al liberar, un componente sin ubicación de proceso en la línea es una advertencia; bloquea solo si la política lo pide (409 `component_without_location`).

**Frontend**
- Materiales: saldos, movimientos (con reversión), ubicaciones (con nivel y capacidad), lotes (con cambio de estado) y trazabilidad (búsqueda, genealogía y exportación).
- Terminal: botón «Consumo» con lectura del lote. Detalle de ejecución: consumos, validación, corrección y conciliación.
- Catálogo: terceros. Detalle de orden: datos del ERP, lote previsto, fase y advertencias de ubicación. Equivalencias: tipos receta y ubicación.

## 2. Evidencia por prueba obligatoria

| Requisito | Prueba |
|---|---|
| Recepción, entrega y saldo | `test_receive_issue_and_balance` |
| Lote reutilizado y conversión de unidad | `test_same_lot_code_is_reused_and_unit_converts` |
| Saldo negativo según política | `test_negative_balance_rejected_unless_line_allowed`, `test_sql_rejects_negative_balance_without_service` |
| Material exclusivo y capacidad del recipiente | `test_exclusive_location_rejects_other_material`, `test_vessel_capacity_is_enforced` |
| Rutas exigidas por política | `test_routes_required_by_policy` |
| Ajuste con motivo y permiso | `test_adjust_requires_reason_and_permission` |
| Contramovimiento único | `test_reverse_movement_and_no_double_reverse` |
| Idempotencia | `test_idempotent_replay_does_not_duplicate` |
| Alcance 404 y referencia 400 neutral | `test_scope_404_and_neutral_body_reference`, `test_sql_rejects_foreign_company_lot` |
| Permisos de ubicaciones | `test_location_crud_requires_manage_permission` |
| Consumo, saldo, genealogía y conciliación | `test_consume_updates_balance_genealogy_and_reconciliation` |
| Lectura del lote | `test_consume_by_scanned_lot_code` |
| Excepciones autorizadas | `test_blocked_lot_needs_authorized_exception`, `test_mixed_owner_is_an_exception` |
| Corrección de consumo | `test_reverse_consumption_restores_stock` |
| Origen del consumo | `test_external_line_rejects_manual_consumption`, `test_automatic_consumption_waits_for_validation`, `test_closed_run_rejects_manual_consumption` |
| Trazabilidad | `test_backward_and_forward_traceability` |
| Integridad en SQL | `test_balance_only_changes_through_movements`, `test_consumption_is_insert_only_and_lot_identity_fixed` |
| Destinos opcionales de importación | `test_optional_targets_are_imported_and_snapshotted`, `test_repeated_erp_batch_code_is_an_error`, `test_recipe_of_other_product_is_an_error`, `test_unknown_recipe_code_is_an_error` |
| Pantallas | `src/pages/inventory/inventory.test.tsx` (saldos, sin permiso, genealogía, consumo con lectura y lote desconocido) |
| Navegador real | `e2e/inventory.spec.ts` (recepción y entrega en pantalla, consumo en la terminal, conciliación y genealogía) |

## 3. Decisiones e interpretaciones para revisar

1. **Política de saldos.** No se admiten negativos por defecto; solo en ubicaciones de línea si la planta lo activa. Saldos en la unidad base con 6 decimales. Juan la aprobó el 22 de diciembre de 2026.
2. **Teórico de la conciliación.** Se escala por lo producido (buena + rechazo + reproceso), no por lo planeado. Así una ejecución parcial no aparece con faltante.
3. **Lote del ERP repetido.** Si el código del ERP ya existe como lote en la planta, iniciar responde 409 `duplicate_batch_code` en vez de generar otro código.
4. **Ubicación por defecto del consumo.** Requerimiento → proceso de la línea con ese material → ubicación de línea. Si ninguna aplica, responde 400 en `location`.
5. **Lote mixto.** Consumir un lote de un tercero en un lote producido de otro propietario es una excepción autorizable, no un bloqueo absoluto.
6. **Políticas, tipos de estación y rutas** se configuran por API (documentada en OpenAPI). No les hice pantalla en este sprint para no ampliar el alcance.

## 4. Archivos

- `backend/apps/inventory/` (nuevo): modelos, migraciones `0001_initial` y `0002_integrity`, acceso, auditoría, servicios, serializadores, vistas, URLs y `seed_inventory_roles`.
- `backend/apps/catalog/`: `ThirdParty` (migración `0006_third_parties`), servicios, vistas y permiso.
- `backend/apps/assets/`: capacidad de almacenamiento del equipo (migración `0008`).
- `backend/apps/imports/` y `backend/apps/orders/`: tipos de equivalencia `recipe` y `storage_location`, destinos opcionales y advertencias al liberar (migraciones `imports 0004`, `orders 0004`).
- `backend/apps/execution/`: lote del ERP como código, baches del ERP y requerimientos ampliados en el snapshot.
- `backend/apps/audit/`, `security/authz.py`, `accounts/serializers.py`, `config/`: acciones de auditoría, permisos asignables y capacidades.
- `backend/tests/`: `test_inventory_api.py`, `test_imports_optional_targets.py`, `inventory_support.py`.
- `docs/openapi/openapi-v1.yaml`: rutas y esquemas nuevos.
- `frontend/src/api/inventory.ts`, `frontend/src/pages/inventory/`, `frontend/src/pages/catalog/ThirdParties.tsx` y ajustes en terminal, ejecución, órdenes, equivalencias, rutas y capacidades.
- `frontend/e2e/inventory.spec.ts`, `frontend/e2e/local.mjs` y `.github/workflows/ci.yml` (seed de roles de inventario para la E2E).

## 5. Integridad en PostgreSQL

- Claves compuestas `(id, company_id)` o `(id, plant_id)` para que lote, ubicación, movimiento y consumo no mezclen empresas ni plantas.
- Saldo: solo lo escribe el trigger de movimientos (`inv_balance_direct`); negativo rechazado salvo en ubicación de línea con `allow_negative` (`inv_negative_balance`).
- Movimientos, consumos, validaciones y genealogía: solo inserción.
- Lote: sin borrado e identidad inmutable.
- Movimiento: planta de la ejecución, coherencia del contramovimiento, destino activo y material exclusivo.
- Consumo: ejecución y lote producido coherentes, material del lote, movimiento correspondiente, ejecución abierta para el manual, bache en rango y lote utilizable o excepción aprobada.
- Genealogía: sin autovínculo del lote producido y coherente con su consumo (negativa para la corrección).

## 6. Matriz de permisos

| Rol | Ver | Mover | Ajustar | Ubicaciones | Política | Consumir | Aprobar | Trazar | Exportar |
|---|---|---|---|---|---|---|---|---|---|
| Administrador corporativo | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Supervisor | ✓ | ✓ | ✓ | | | ✓ | ✓ | ✓ | |
| Operario | ✓ | | | | | ✓ | | | |
| Administrador de planta | ✓ | ✓ | ✓ | ✓ | ✓ | | | ✓ | |
| Calidad | ✓ | | ✓ | | | | | ✓ | ✓ |
| Auditor | ✓ | | | | | | | ✓ | |

Tipos de estación (`inventory.manage_station_types`) y terceros (`catalog.manage_third_parties`) son permisos de nivel empresa del administrador corporativo.

## 7. Comandos y resultados

| Comando | Resultado |
|---|---|
| `ruff check .` y `ruff format --check .` | sin hallazgos |
| `pytest tests` (suite completa del backend) | 738 pasan y 3 omitidas (las 2 fallas de la primera corrida eran pruebas de órdenes que no conocían las columnas nuevas; se ajustaron y pasan) |
| `manage.py makemigrations --check` | sin cambios |
| `npx tsc --noEmit -p .` | sin errores |
| `npx vitest run` | 120 pruebas pasan (5 nuevas) |
| `npm run build` | correcto |
| `npm run e2e:local -- e2e/inventory.spec.ts e2e/execution.spec.ts` | 6 pasan |

## 8. Riesgos y deuda

- Los consumos automáticos no tienen todavía adaptador; su llegada desde HMI Lite o SCADA es un sprint aparte.
- Sin pantalla para políticas, tipos de estación ni rutas (solo API).
- La genealogía se calcula en consultas recursivas desde Python con límites fijos; para volúmenes grandes convendrá una consulta recursiva en SQL o una tabla de cierre.
- Sin prueba de concurrencia en dos conexiones reales; la protección son los bloqueos `SELECT … FOR UPDATE` de ubicaciones y el trigger de saldo negativo.

## 9. Revisión arquitectónica (Claude)

**Veredicto: técnicamente listo para revisión de Juan.** No lo fusiono sin «autorizo fusionar el PR N».

- **Capas.** El app `inventory` sigue el patrón del proyecto: acceso, servicios con `Conflict(code)`, vistas con parámetros estrictos y auditoría de denegados. Las demás apps solo lo usan a través de `component_location_issues` (importación diferida) y de las capacidades.
- **Fuente de verdad.** El saldo no se escribe desde Python: lo deriva PostgreSQL de los movimientos. Si el servicio tuviera un error, la base sigue rechazando saldos negativos, escrituras directas y mezclas de empresa.
- **Inmutabilidad.** Movimientos, consumos, validaciones y genealogía son de solo inserción; las correcciones son registros nuevos que referencian el original. Esto cumple la auditoría sin tablas de historial adicionales.
- **Origen de los consumos.** La terminal solo escribe en líneas `manual_terminal`. Para las externas queda el contrato de servicio (`source`) y la validación opcional, sin abrir conexiones.
- **Alcance.** Lecturas filtradas por plantas visibles; referencias ajenas en el cuerpo 400 neutral; recursos directos 404; trazabilidad oculta lo que está fuera del alcance.
- **Riesgos aceptados.** Los de la sección 8. Ninguno bloquea la fusión.
