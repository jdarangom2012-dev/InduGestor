# Sprint 03: Catálogos de materiales, productos y unidades

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Crear maestros neutrales para cualquier industria, con unidades consistentes, importación controlada y trazabilidad de cambios.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como maestro de datos, registro materiales y productos con códigos corporativos.
- Como formulador, uso unidades compatibles y conversiones aprobadas.
- Como administrador, importo catálogos masivos y corrijo filas rechazadas.
- Como usuario, encuentro rápidamente elementos activos sin perder históricos.

## Funcionalidad y pantallas

- Unidades y dimensiones: masa, volumen, longitud, tiempo, temperatura y unidades discretas.
- Materiales: listado, detalle, clasificación, propiedades y proveedores opcionales.
- Productos: listado, detalle, presentación, vida útil y estado.
- Importador con previsualización, validación por fila y descarga de errores.
- Historial de versiones y cambios del maestro.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- UnitOfMeasure: code, name, symbol, dimension, base_factor, offset, decimals, active.
- MaterialCategory/ProductCategory jerárquicas.
- Material: company, code, name, category, base_uom, material_type, lot_control, expiry_control, active.
- Product: company, code, name, category, base_uom, presentation, shelf_life_days, lot_control, active.
- AlternateCode: owner type/id, system, code, validity.
- CatalogImport: file metadata, totals, status, actor; ImportRowResult con errores.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- /api/v1/units/, material-categories/, product-categories/.
- /api/v1/materials/ y /products/ CRUD, activar/desactivar, historial.
- POST /api/v1/catalog-imports/validate/ y /execute/.
- GET /api/v1/catalog-imports/{id}/errors.csv.
- GET /api/v1/catalog-search/?q=&type=.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- Código único por empresa y tipo.
- Unidad base no cambia después de movimientos; se crea nueva versión o conversión.
- Conversión solo entre unidades de la misma dimensión.
- Baja lógica; referencias históricas conservan nombre y código usados.
- Importar primero valida y luego ejecuta; ejecución completa es transaccional o reporta política parcial explícita.
- Archivos limitados por tamaño, formato y columnas permitidas.

## Permisos y auditoría

- catalog.view, manage, import, export y view_history.
- Solo maestro de datos modifica unidades globales.
- Operadores solo consultan catálogos activos.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Conversiones multiplicativas y con offset.
- Unicidad, normalización y caracteres permitidos.
- Importación válida, duplicada, parcial y archivo malicioso.
- Aislamiento multiempresa.
- Desactivación con dependencias.
- Búsqueda, filtros y paginación con volumen representativo.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Importar 100 materiales con cinco filas erróneas y mostrar corrección.
- Crear unidades kg/g/t y L/mL con conversiones.
- Desactivar producto usado y demostrar preservación histórica.
- Buscar por código alterno.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- Inventario físico, precios, compras y proveedores completos.
- BOM/recetas, que pertenecen al Sprint 05.
- Integración ERP automática.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Aprobar catálogo de dimensiones, tipos y nomenclatura.
2. **Sesión 2:** Implementar unidades, conversiones y categorías.
3. **Sesión 3:** Implementar materiales y códigos alternos.
4. **Sesión 4:** Implementar productos, estados e historial.
5. **Sesión 5:** Implementar importador, interfaz y pruebas de volumen.
6. **Sesión 6:** Demostración de maestros y aceptación.

## Criterio de terminado

- Todas las historias y reglas demostradas.
- Migraciones aplican en base vacía y actualización.
- API y UI usan permisos de backend.
- Pruebas pasan localmente y en CI.
- Documentación, OpenAPI y decisiones actualizadas.
- Revisión arquitectónica sin hallazgos críticos.
- Aceptación expresa del orquestador.

## Entrega de Claude

1. Resumen funcional.
2. Archivos y migraciones modificados.
3. Decisiones y supuestos.
4. Comandos ejecutados y resultados.
5. Evidencia de criterios de aceptación.
6. Riesgos, deuda y trabajo no realizado.

