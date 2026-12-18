# Sprint 03: entrega de Claude

Catálogos de materiales, productos y unidades. Rama `claude/sprint-03-catalogos-1797389248`, creada desde `main` (`50660d7`, sprints 00, 01 y 02 aceptados).

**Declaraciones.**
- El PR no se fusiona.
- No cambian el logo, la identidad visual, el login, el modelo de usuario ni la arquitectura.
- No se implementan inventarios, proveedores, compras, precios, recetas o BOM, órdenes, ERP, PLC ni HMI Lite.
- Los permisos usan `Role`, `RoleAssignment`, el alcance y la vigencia del Sprint 02; no se creó otro sistema.

## 1. Resumen funcional

- **Unidades globales.**
  - Hay 6 dimensiones (tabla) y 15 unidades iniciales.
  - Una sola unidad base por dimensión.
  - Conversión exclusivamente con `Decimal`, con la fórmula oficial `base = valor × factor + offset`, inversa incluida.
  - Respeta el mínimo físico (cero absoluto) y redondea mitad hacia arriba a los decimales de la unidad destino.
- **Categorías de materiales y de productos** (dos árboles por empresa):
  - el padre es de la misma empresa (llave foránea compuesta);
  - sin ciclos y con profundidad máxima, garantizados por un disparador de PostgreSQL;
  - códigos únicos por empresa sin distinguir mayúsculas.
- **Materiales y productos.**
  - Pertenecen a una empresa.
  - Unidad base bloqueada una vez creados.
  - Políticas de lote y de vencimiento, con vida útil obligatoria si hay vencimiento.
  - Los productos tienen presentación (descripción, cantidad y unidad van juntas).
  - Estados con motivo e historial.
- **Códigos alternos** con llaves foráneas reales a material o a producto (sin `GenericForeignKey`) y vigencia. PostgreSQL impide los solapes con una restricción de exclusión (`btree_gist`).
- **Búsqueda unificada** por código, nombre o código alterno vigente, limitada a la empresa y a 50 resultados.
- **Importación CSV.**
  - La validación previa no escribe nada en los maestros.
  - El archivo de errores se puede descargar.
  - La ejecución es atómica e idempotente ante solicitudes duplicadas, y detecta cambios ocurridos después de la validación.
- **Exportación CSV** de materiales y productos (rutas confirmadas por Juan el 2026-12-16), con las columnas del importador para ida y vuelta.
- **Administración y consulta.** El alcance corporativo administra. El alcance de planta consulta solo los registros activos de su empresa.
- **Auditoría inmutable** con actor, empresa, cambios, motivo y `correlation_id` para cada mutación, importación, exportación y rechazo sensible.
- **React:**
  - siete pantallas bajo Maestros › Catálogos;
  - filtros en la URL y paginación del servidor;
  - estados de carga, vacío, error y sin permiso;
  - conversor, árbol de categorías, ficha con códigos alternos e historial, importador y búsqueda.

## 2. Evidencia por historia y criterio

| Criterio (SPRINT-03) | Evidencia |
| --- | --- |
| Unidades globales, conversión `Decimal`, factor y offset, una base por dimensión | `test_catalog_data.py` (conversiones parametrizadas, rechazos, restricciones de unidad) y E2E (kg→g, L→mL, °F→°C, dimensión incompatible) |
| Categorías de la misma empresa, sin ciclos ni exceso de profundidad | `test_catalog_data.py` (ciclo y profundidad por SQL, padre de otra empresa por llave compuesta, ciclo concurrente con hilos), `test_catalog_api.py` (409) y E2E |
| Códigos únicos sin distinguir mayúsculas | Índices `Lower()` únicos; pruebas de datos y de API (409) |
| Códigos alternos con llaves foráneas reales, vigencia y sin solapes | `test_catalog_data.py` (restricción de exclusión, SQL crudo no la evita), `test_catalog_api.py` |
| Restricciones en PostgreSQL y no solo en la API | `test_catalog_data.py` inserta con `bulk_create` y SQL directo |
| Validación previa sin escrituras; ejecución atómica e idempotente | `test_catalog_import.py` (5 errores y 0 escrituras, ejecución concurrente en 3 hilos, conflicto por datos cambiados, hash) y E2E (100 filas) |
| Aislamiento multiempresa | `test_catalog_api.py` e `test_catalog_import.py` (404 en lista, detalle, historial, búsqueda, importación, filas, errores y exportación) y E2E (búsqueda `SECRETO-B` sin resultados) |
| Administración corporativa y consulta desde planta | `test_catalog_api.py` (403 auditado) y E2E de `planta.a` |
| Auditoría con actor, empresa, cambios, motivo y correlación | `test_catalog_api.py` (`correlation_id` `req-mat-1`), `test_catalog_import.py` (`req-import-01`) y E2E (Seguridad › Auditoría) |
| React con filtros en la URL, paginación del servidor y estados | `catalog.test.tsx` y E2E |
| OpenAPI sincronizado | `test_openapi.py` (todas las rutas y métodos documentados) |
| Volumen sin N+1 | `test_catalog_volume.py` (sección 12) |

## 3. Decisiones y desviaciones

Se preguntó una sola cosa, que Juan ya respondió. Las demás reglas se publicaron en el hilo antes de implementar:

1. **Exportación.** El sprint define el permiso `export_catalog` y el evento `catalog.exported`, pero ninguna ruta. Juan confirmó `GET /catalog/materials/export/` y `GET /catalog/products/export/`. Usan los mismos filtros de la lista y las columnas del importador, con un máximo de 10.000 filas (`CATALOG_EXPORT_MAX_ROWS`), 10 por minuto y auditoría.
2. **Permisos de los roles base.** Se otorgan con `seed_catalog_roles`, un comando explícito e idempotente; las migraciones no tocan roles.
   - Administrador corporativo: los 8 permisos.
   - Administrador de planta y Auditor: consulta e historial.
   - Administrador, Supervisor, Calidad y Operario: consulta.
3. **Visibilidad.** Una asignación de planta ve solo los registros activos. Una asignación corporativa ve también los inactivos.
4. **Vencimiento de importaciones.** Una importación validada vence a las 24 horas (`CATALOG_IMPORT_TTL_HOURS`).
5. **Búsqueda.** Devuelve como máximo 50 resultados, con un indicador `truncated`.
6. **Solapes de códigos alternos.** Una restricción de exclusión con `btree_gist`, habilitada por migración, los impide.
7. **Dimensiones.** Son una tabla, para agregar otras más adelante como datos.
8. **Reversión segura.** Revertir `catalog.0003_initial_units` se detiene con un mensaje si existen materiales o productos, para no perder datos.

No hay otras desviaciones del documento.

## 4. Archivos y módulos

- **Backend (`backend/apps/catalog/`):**
  - Modelo y reglas: `models.py`, `conversion.py`, `access.py`, `audit.py`, `validators.py`, `dependencies.py`, `services.py`.
  - API: `serializers.py`, `views.py`, `search.py`, `import_views.py`, `urls.py`.
  - Importación: `imports/parser.py`, `imports/validator.py`, `imports/service.py`.
  - Administración: `admin.py` (Jazzmin de solo lectura).
  - Comandos: `management/commands/seed_catalog_roles.py` y `seed_catalog_demo.py`.
  - Migraciones: `0001_initial`, `0002_integrity`, `0003_initial_units`.
- **Backend modificado:**
  - `config/settings.py`: aplicación, `CATALOG_IMPORT_TTL_HOURS`, `CATALOG_EXPORT_MAX_ROWS`, límite `catalog_export`.
  - `config/urls.py`.
  - `apps/audit/models.py`: 24 acciones, con la migración `audit.0004`.
  - `apps/security/authz.py`: permisos de catálogo a nivel de empresa.
  - `apps/accounts/serializers.py`: capacidades de catálogo.
- **Pruebas del backend:**
  - Nuevas: `tests/catalog_support.py`, `test_catalog_api.py`, `test_catalog_data.py`, `test_catalog_import.py`, `test_catalog_seed.py`, `test_catalog_volume.py`, `test_migrations_sprint03.py`.
  - Ajustada: `test_openapi.py`, para normalizar las rutas anidadas del router.
- **Frontend:**
  - Nuevos: `src/api/catalog.ts` y `src/pages/catalog/` (`common.tsx`, `Units.tsx`, `Categories.tsx`, `Items.tsx`, `Imports.tsx`, `Search.tsx`, `catalog.test.tsx`).
  - Modificados: `router.ts`, `App.tsx`, `Sidebar.tsx`, `AuthProvider.tsx`, `ConfirmDialog.tsx` (`minReason`), `api/security.ts` (acciones de auditoría), `pages/security/common.tsx` y `security.test.tsx`.
  - E2E: `e2e/catalog.spec.ts` (nuevo) y `e2e/node-env.d.ts`.
- **CI y documentos:**
  - `.github/workflows/ci.yml` agrega `seed_catalog_demo` al job E2E.
  - `docs/openapi/openapi-v1.yaml` pasa a la versión 0.4.0, con 42 rutas de catálogo.
  - Actualizados: `INSTALL.md`, `SECURITY.md` (T20 a T22) y `API-AUTH.md`.

## 5. Modelos, restricciones, índices y migraciones

- **Unidades y dimensiones.** `Dimension` (código, nombre, mínimo físico) y `UnitOfMeasure` (código global único sin distinguir mayúsculas, factor mayor que 0, offset, decimales de 0 a 12). Un índice único parcial garantiza una sola base activa por dimensión.
- **Categorías.** `MaterialCategory` y `ProductCategory`:
  - `UNIQUE (company, Lower(code))`;
  - llave foránea compuesta `(company, parent)` → `(company, id)`;
  - CHECK `not_own_parent`;
  - disparador `cat_*_no_cycle` y `cat_*_max_depth`, que serializa con bloqueo para impedir ciclos concurrentes.
- **Materiales y productos.** `Material` y `Product`:
  - `UNIQUE (company, Lower(code))`;
  - llave foránea compuesta a la categoría de la misma empresa;
  - CHECK de vida útil obligatoria con vencimiento;
  - CHECK de presentación completa en productos (cantidad y unidad juntas, cantidad mayor que 0);
  - índices por empresa con estado, categoría, unidad y tipo, y por nombre.
- **Códigos alternos.** `AlternateCode` tiene dos llaves foráneas reales y un CHECK de exactamente un dueño coherente con `catalog_type`, más llaves compuestas de empresa. Una restricción de exclusión `gist` impide que se solapen las vigencias de un mismo sistema y código en la empresa.
- **Importación.** `CatalogImport` guarda el hash SHA-256, el estado, los conteos y el vencimiento. `CatalogImportRow` guarda el resultado de cada fila.
- **Migraciones.**
  - `catalog.0001` a `0003` y `audit.0004`.
  - Verificadas en una base vacía (la suite usa `--create-db`) y en la actualización desde el Sprint 02 (`test_migrations_sprint03.py`), que conserva datos y roles, agrega las 15 unidades y `btree_gist`.
  - Son reversibles: la reversión se detiene si hay datos y, una vez eliminados, revierte y vuelve a aplicar.

## 6. Matriz de permisos

| Permiso | Alcance mínimo | Corp. | Planta | Auditor | Adm./Sup./Cal./Op. |
| --- | --- | --- | --- | --- | --- |
| `view_catalog` | planta (solo activos) o empresa | ✓ | ✓ | ✓ | ✓ |
| `view_history` | empresa o planta | ✓ | ✓ | ✓ | — |
| `manage_units` (unidades globales) | empresa | ✓ | — | — | — |
| `manage_categories` | empresa | ✓ | — | — | — |
| `manage_materials` | empresa | ✓ | — | — | — |
| `manage_products` | empresa | ✓ | — | — | — |
| `import_catalog` (y el `manage_*` del tipo) | empresa | ✓ | — | — | — |
| `export_catalog` | empresa | ✓ | — | — | — |

Fuera de alcance responde 404. Visible pero sin permiso responde 403, auditado como `catalog.denied`. El superusuario tiene todo.

## 7. API, filtros y OpenAPI

Base `/api/v1/catalog/`:

| Recurso | Operaciones |
| --- | --- |
| `dimensions/` | Lista |
| `units/` | Lista, detalle, crear, editar, `activate/`, `deactivate/`, `history/`, `convert/` |
| `material-categories/` y `product-categories/` | Lista, detalle, crear, editar, estado, `history/`, `tree/?company=` |
| `materials/` y `products/` | Lista, detalle, crear, editar, estado, `history/`, `alternate-codes/` (GET y POST) y `export/` |
| `alternate-codes/{id}/` | Detalle, editar, `deactivate/`, `history/` |
| `search/` | `company`, `q`, `type`, `include_inactive` |
| `imports/` | `validate/`, `{id}/`, `rows/`, `execute/`, `errors.csv` |

Filtros de las listas:
- `company`, `search`, `is_active`, `category`, `base_uom`, `lot_control`, `expiry_control` y `material_type`;
- `ordering` según una lista blanca;
- `page` y `page_size`.

Un parámetro desconocido responde 400. Los errores mantienen el contrato `code`, `message`, `fields` y `correlation_id`, con `X-Request-ID` en todas las respuestas.

OpenAPI 0.4.0: 157 operaciones, sin referencias rotas ni `operationId` duplicados. `test_openapi.py` lo compara con el enrutador.

## 8. Pantallas y estados

Todas las pantallas están en Maestros › Catálogos, con rutas `/#/catalogos/...`:

| Pantalla | Contenido |
| --- | --- |
| Unidades y conversor | Lista filtrable, conversor (resultado del servidor), alta y edición, activar o desactivar con motivo, historial |
| Categorías de materiales y de productos | Árbol accesible (`role=tree`), detalle lateral, subcategoría, edición con padre, rechazo de ciclo visible |
| Materiales y productos | Filtros en la URL (`buscar`, `estado`, `tipo`, `categoria`, `unidad`, `lote`, `vencimiento`, `pagina`, `orden`), ficha con presentación, códigos alternos e historial, alta y edición, desactivar con motivo de al menos 10 caracteres, exportar CSV |
| Importaciones | Validar archivo, resumen, filas con filtro, descargar errores, ejecutar, estados vencida o ejecutada |
| Búsqueda | Por código, nombre o código alterno; indica en qué campo coincide |

Cada pantalla maneja carga, vacío, error, sin permiso y la empresa del contexto organizacional o de la URL. Los botones dependen de `capabilities`, pero el servidor valida cada acción.

## 9. Importación y seguridad

- **Límites y rechazos.**
  - Solo UTF-8, con BOM opcional.
  - Máximo 5 MiB, 10.000 filas y 32 KiB por línea (413).
  - Se rechazan binarios por firma, bytes nulos, caracteres de control y otras codificaciones (415).
  - Encabezados desconocidos, faltantes o duplicados responden 400.
- **Validación.** Revisa toda la fila, incluidos los duplicados dentro del archivo, los registros inactivos, la unidad base bloqueada y los solapes de códigos alternos. No escribe en los maestros: solo guarda `CatalogImport` y el resultado de cada fila.
- **Ejecución.**
  - Toma bloqueos de fila.
  - Si la importación ya se ejecutó, devuelve el mismo resultado (`replayed`).
  - Verifica el hash del archivo y vuelve a planificar comparando cada fila. Si algo cambió desde la validación, responde 409 `stale_validation`.
  - Escribe con `bulk_create` y `bulk_update` en una sola transacción.
  - Cualquier error revierte todo y marca la importación como fallida.
- **Descargas.** El CSV de errores y las exportaciones llevan BOM, `nosniff` y `no-store`, y neutralizan las fórmulas con un apóstrofo.
- Los permisos y el aislamiento se aplican en validar, consultar, ejecutar y descargar.

## 10. Auditoría

Hay 24 acciones `catalog.*`:
- creación, edición, activación y desactivación de unidades, categorías, materiales y productos;
- creación, edición y desactivación de códigos alternos;
- `import_validated`, `import_executed` e `import_failed` (un archivo rechazado queda como `import_failed`);
- `exported`;
- `denied`.

Cada evento guarda el actor, la empresa, la entidad, los cambios (antes y después), el motivo, el resultado, la IP y el `correlation_id` del `X-Request-ID`. El historial de cada registro se lee de esta auditoría, que es inmutable y no permite restaurar versiones. Las lecturas normales no se auditan.

## 11. Pruebas con comandos y cantidades

| Verificación | Comando | Resultado |
| --- | --- | --- |
| Backend completo | `python -m pytest -q --create-db tests/` | **356 passed, 2 skipped** (las 2 omitidas son las de volumen, que requieren `CATALOG_VOLUME=1`) |
| Catálogo | `test_catalog_api` 16, `test_catalog_data` 25, `test_catalog_import` 16, `test_catalog_seed` 3, `test_migrations_sprint03` 2 | 62 en verde |
| Volumen | `CATALOG_VOLUME=1 python -m pytest -q -s tests/test_catalog_volume.py` | 2 passed |
| Ruff | `ruff check apps tests config`; `ruff format --check` | Sin hallazgos; 146 archivos con formato |
| Migraciones pendientes | `manage.py makemigrations --check --dry-run` | No changes detected |
| Frontend | `npm run typecheck`; `npx vitest run`; `npm run build` | Sin errores; **61 passed** (8 archivos, 6 del catálogo); compilación correcta |
| E2E completo, sin reintentos | `npx playwright test --retries=0` | **6 passed** (2 del catálogo, 1 de organización y 3 de seguridad) |
| Secretos | `python scripts/check_secrets.py` | Sin secretos (326 archivos) |
| Compose | `docker compose --profile app config` y `build` | Configuración válida; imágenes backend y frontend construidas |

El proyecto no tiene ESLint; el lint del frontend es `tsc`, igual que en los sprints anteriores.

## 12. Medición de volumen y consultas

Se usaron datos sintéticos sobre PostgreSQL 18 local: 10.000 materiales, 5.000 productos, 1.000 códigos alternos y una importación de 10.000 filas con 1.000 códigos alternos. Las consultas incluyen la sesión y la autorización (unas 7 fijas por solicitud).

| Operación | Consultas | Tiempo local |
| --- | --- | --- |
| Lista de materiales (página de 100) | 10 | 316 ms |
| Lista de productos (página de 100) | 10 | 87 ms |
| Lista filtrada (búsqueda, categoría y orden) | 10 | 56 ms |
| Búsqueda unificada por código alterno | 11 | 70 ms |
| Códigos alternos de un producto | 11 | 43 ms |
| Exportación de 10.000 materiales | 11 | 1,7 s |
| Exportación de 5.000 productos | 11 | 0,9 s |
| Validación de 10.000 filas | 28 | 2,3 s |
| Ejecución de 10.000 filas | 57 | 18,8 s |

Las consultas no crecen con el volumen, así que no hay N+1. Los códigos alternos de la exportación se leen en una sola consulta. La paginación es del servidor, con un máximo de 100 por página, y la búsqueda está limitada a 50 resultados. La interfaz no hace sondeo periódico. Los tiempos son de un equipo de desarrollo y no son una promesa para el CI.

## 13. Instalación, migración y seed

```
python manage.py migrate
python manage.py seed_catalog_roles                 # permisos de catálogo para los roles base
DEMO_USER_PASSWORD=... python manage.py seed_organization_demo
python manage.py seed_catalog_demo --csv-dir ./tmp  # opcional: escribe los CSV de 100 filas
```

- **Variables nuevas:**
  - `CATALOG_IMPORT_TTL_HOURS` (24): vencimiento de las importaciones validadas.
  - `CATALOG_EXPORT_MAX_ROWS` (10000): máximo de filas por exportación.
- **Comandos.** `seed_catalog_demo` es idempotente, se niega en producción y no contiene contraseñas.
- **Reversión.** Revertir el catálogo exige eliminar antes los materiales y productos.

## 14. Resultado de los 14 pasos

El guion se automatizó en `e2e/catalog.spec.ts` (Chrome) sobre `seed_organization_demo` y `seed_catalog_demo`. Se ejecutó en verde dentro del E2E completo sin reintentos.

| # | Paso | Cómo se demuestra | Resultado |
| --- | --- | --- | --- |
| 1 | Entrar como administrador corporativo | Login de `corporativo.a` | ✓ |
| 2 | La planta consulta pero no modifica | `planta.a` ve HAR-001, sin Nuevo, Editar, Exportar ni Importaciones; la ruta de importaciones dice «Sin permiso». La API responde 403 auditado en `test_catalog_api` | ✓ |
| 3 | Conversiones de masa, volumen y temperatura | 1 kg = 1000.000 g; 2.5 L = 2500.000 mL; 32 °F = 0.00 °C; kg→L se rechaza por dimensión | ✓ |
| 4 | Crear ambos árboles | El E2E crea raíz e hija en materiales. El árbol de productos `GAL › GAL-DUL` lo crea el seed y la API lo prueba (`test_catalog_api`) | ✓ |
| 5 | Intentar un ciclo y ver el rechazo | Mover la raíz bajo su hija muestra el error «propia rama» (409 `category_cycle`) | ✓ |
| 6 | Material con vencimiento | Sin vida útil se rechaza; con 120 días se guarda y la lista muestra «Vence (120 d)» | ✓ |
| 7 | Producto con presentación | La ficha muestra «Caja: 24 ud» | ✓ |
| 8 | Código alterno y búsqueda | Se agrega un EAN; la búsqueda lo encuentra con «Coincide en código alterno» | ✓ |
| 9 | CSV de 100 materiales con 5 errores y cero escrituras | «Hay 5 filas con errores»; la lista de esos códigos queda vacía | ✓ |
| 10 | Descargar errores, corregir y revalidar | Se descarga `errores-importacion-*.csv` y el archivo corregido valida sin errores | ✓ |
| 11 | Ejecutar 100 filas atómicamente | «Ejecutar 100 filas», luego «Importación ejecutada», «Creadas 100» y la lista muestra 100 | ✓ |
| 12 | Desactivar un producto con motivo y conservar el historial | Un motivo corto se rechaza; luego el historial muestra «Producto desactivado» con el motivo | ✓ |
| 13 | Intentar acceder a otra empresa | Buscar `SECRETO-B` (de DEMO-B) da «Sin coincidencias»; la API responde 404 en detalle, lista, importación y exportación (`test_catalog_api`, `test_catalog_import`) | ✓ |
| 14 | Auditoría con actor, cambios, empresa y correlación | Seguridad › Auditoría filtrada por `catalog.product_deactivated` muestra el evento; las pruebas verifican actor, empresa, cambios y `correlation_id` | ✓ |

## 15. Riesgos, deuda y trabajo no realizado

- **Tiempo de ejecución.** Ejecutar 10.000 filas tarda unos 19 s en local dentro de una sola transacción con bloqueos. La solicitud es síncrona, como pide el sprint. Si se necesitan archivos mayores, convendría una tarea en segundo plano.
- **Pruebas de volumen fuera del CI.** Se activan con `CATALOG_VOLUME=1`, para no alargar el CI.
- **E2E local.** La contraseña del superusuario local `e2e` se había desincronizado de mi archivo de credenciales (fuera de Git) y se restableció. No afecta al CI, que crea sus usuarios en cada ejecución.
- **Fuera de alcance, sin implementar** (propuestas para el backlog):
  - proveedores y clientes;
  - precios;
  - inventarios y lotes;
  - recetas o BOM;
  - empaques multinivel;
  - XLSX;
  - importación parcial;
  - restauración de versiones;
  - ERP, PLC y HMI Lite.
- **Preguntas abiertas:** ninguna. La pregunta 1 (exportación) fue respondida. Las reglas 2 a 8 de la sección 3 quedan para la revisión arquitectónica.

## 16. Commit final y enlace al PR

- Commits de la rama: `2cb94f1`, `388f3af` y `0ddf37c` (más este enlace).
- PR hacia `main`, sin fusionar: https://github.com/jdarangom2012-dev/InduGestor/pull/6
