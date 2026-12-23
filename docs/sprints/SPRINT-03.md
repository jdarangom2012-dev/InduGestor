# Sprint 03: Catálogos de materiales, productos y unidades

## 1. Mandato para Claude

Implementar únicamente este documento sobre una rama creada desde el main aceptado después del Sprint 02.

Reglas obligatorias:

- No cambiar logo, identidad visual, login, modelo de usuario ni arquitectura Django/React/PostgreSQL.
- No cambiar la frontera MES/HMI Lite ni agregar acceso de React a base de datos o PLC.
- No implementar inventarios, movimientos, precios, compras, proveedores, recetas, BOM, órdenes ni ERP.
- No crear otro sistema de permisos. Usar Role, RoleAssignment, alcance y vigencia del Sprint 02.
- Reutilizar errores, correlación, paginación, auditoría, contexto y componentes existentes.
- No usar relaciones genéricas que impidan a PostgreSQL garantizar integridad.
- No inventar reglas. Una contradicción no resuelta se registra y bloquea solo esa parte.
- No fusionar el PR. Entregar PR abierto, CI verde, informe y demostración reproducible.

Este documento contiene las decisiones aprobadas. Cambios de arquitectura o alcance requieren ADR aprobado por arquitecto y orquestador.

## 2. Objetivo y resultado

Construir el catálogo corporativo neutral que usarán posteriormente recetas, equipos, órdenes, inventarios, calidad y trazabilidad.

Al finalizar, una empresa podrá:

1. Consultar unidades globales y convertir valores compatibles.
2. Organizar materiales y productos en categorías jerárquicas propias.
3. Crear, editar, consultar, activar y desactivar materiales y productos.
4. Registrar códigos alternos externos con integridad.
5. Importar CSV mediante validación previa y ejecución atómica.
6. Consultar historial inmutable.
7. Buscar por código, nombre o código alterno respetando empresa y permisos.

Debe servir para alimentos, concentrados para animales, químicos, manufactura discreta y procesos generales, sin campos exclusivos de una industria.

## 3. Dependencias y contratos vigentes

- Sprints 00, 01 y 02 aceptados y migrados.
- Sesión Django HttpOnly y CSRF; no introducir JWT.
- Error API: code, message, fields, correlation_id.
- X-Request-ID recibido o generado y devuelto en toda respuesta.
- Paginación: count, page, page_size, total_pages, results; 25 por defecto y máximo 100.
- UUID público; no exponer enteros secuenciales.
- Fechas UTC y Decimal para cantidades.
- Contexto y aislamiento multiempresa del Sprint 01.
- Roles, asignaciones y auditoría inmutable del Sprint 02.
- Diseño aprobado en docs/DESIGN-SYSTEM.md.
- OpenAPI v1 en docs/openapi/openapi-v1.yaml.

Las migraciones funcionarán en base vacía y al actualizar desde Sprint 02, sin borrar datos existentes.

## 4. Decisiones funcionales cerradas

### 4.1 Alcance

- Materiales, productos y categorías pertenecen a una empresa, no a una planta.
- Una asignación corporativa con permiso adecuado permite administrarlos en esa empresa.
- Una asignación de planta con consulta permite ver activos de la empresa de esa planta, pero no administrarlos.
- Un usuario multicompañía solo ve empresas incluidas en asignaciones vigentes.
- El contexto seleccionado filtra; nunca concede autorización.
- Recurso fuera del alcance: 404. Visible sin permiso para la acción: 403.

### 4.2 Unidades globales

- Son globales para la instalación, no se duplican por empresa.
- Crear catálogo inicial mediante migración de datos o comando idempotente documentado.
- Código y símbolo son estables; inicialmente el nombre puede estar en español.
- Solo superusuario o rol corporativo con catalog.manage_units las administra.
- catalog.manage_units será permiso corporativo sin efecto con asignación solo de planta.
- Una unidad utilizada no se elimina ni cambia código, dimensión, factor, offset o condición de base.
- Puede desactivarse si no es base activa. Una inactiva queda en históricos y no se asigna a registros nuevos.

### 4.3 Dimensiones y datos iniciales

| Código | Nombre | Unidad base | Código |
|---|---|---|---|
| mass | Masa | kilogramo | kg |
| volume | Volumen | litro | L |
| length | Longitud | metro | m |
| time | Tiempo | segundo | s |
| temperature | Temperatura | grado Celsius | degC |
| count | Conteo discreto | unidad | ea |

Unidades mínimas:

- Masa: kg, g, t.
- Volumen: L, mL.
- Longitud: m, cm, mm.
- Tiempo: s, min, h.
- Temperatura: degC, K, degF.
- Conteo: ea.

Presión, energía, densidad y concentración quedan fuera; el diseño permitirá agregarlas luego como datos.

### 4.4 Conversión y precisión

Fórmula oficial, pasando por la unidad base:

    valor_base = valor_origen * factor_origen + offset_origen
    valor_destino = (valor_base - offset_destino) / factor_destino

- Usar Decimal, nunca float.
- Solo entre unidades activas de igual dimensión.
- factor mayor que cero; offset puede ser negativo, cero o positivo.
- Exactamente una base por dimensión; base implica factor 1 y offset 0.
- Precisión interna mínima equivalente a 24 dígitos y 12 decimales.
- display_decimals entre 0 y 12 controla solo salida.
- Redondeo ROUND_HALF_UP; no redondear pasos intermedios.
- Rechazar temperatura inferior al cero absoluto.
- Servicio reusable, fuera de la vista HTTP.

Casos mínimos: 1 kg = 1000 g; 1 t = 1000 kg; 1 L = 1000 mL; 0 degC = 273.15 K; 32 degF = 0 degC.

### 4.5 Material y producto

- Material: materia prima, empaque, consumible, semielaborado u otro insumo.
- Producto: resultado fabricado o referencia terminada/semielaborada.
- lot_control y expiry_control son políticas maestras; no crean lotes ni existencias.
- Un semielaborado puede tener registros explícitos como material y producto. No crear herencia polimórfica.

Tipos: raw_material, packaging, consumable, semi_finished, other. No asociar aún reglas de inventario.

### 4.6 Códigos y nombres

- Código obligatorio y recortado, conservando mayúsculas escritas.
- Unicidad sin distinguir mayúsculas.
- Longitud 1 a 50.
- Letras Unicode, números, punto, guion, guion bajo y barra; sin espacios.
- Material único por empresa entre materiales; producto único por empresa entre productos.
- El mismo texto puede existir en ambos dominios.
- Nombre obligatorio 1 a 200; descripción opcional hasta 2.000.
- No convertir automáticamente a mayúsculas.
- UUID, empresa y código no cambian mediante edición normal.

### 4.7 Categorías

- Árboles independientes para materiales y productos.
- Cada categoría pertenece a una empresa.
- Código único case-insensitive por empresa y tipo.
- Padre e hija con misma empresa y tipo.
- Prohibidos autociclo y ciclos indirectos; profundidad máxima 10.
- Inactiva no acepta hijas ni asociaciones nuevas.
- No desactivar con hijas activas.
- Puede desactivarse con elementos relacionados; conserva relaciones.
- Sin DELETE físico. Activar/desactivar exige motivo.

### 4.8 Unidad base del elemento

- Obligatoria y activa al crear.
- Puede cambiar mientras no haya dependencias protegidas.
- Dependencias protegidas futuras: receta aprobada, orden, lote, existencia, movimiento o histórico productivo.
- Códigos alternos, auditoría e importaciones no bloquean por sí solos.
- Implementar comprobación reusable por módulos futuros.
- Nunca convertir cantidades históricas silenciosamente.

### 4.9 Presentación y vida útil

Producto:

- presentation_description opcional, máximo 200.
- presentation_quantity Decimal positivo opcional.
- presentation_uom activa opcional.
- Cantidad y unidad aparecen juntas.
- No crea equivalencia de inventario ni empaque multinivel.

Material y producto:

- shelf_life_days entero positivo opcional, máximo 36.500.
- Con expiry_control verdadero, vida útil obligatoria.
- Con expiry_control falso, vida útil nula.

### 4.10 Estados

- Unidades, categorías, materiales y productos usan is_active.
- No exponer DELETE.
- Activar/desactivar exige reason de 10 a 500 caracteres.
- Inactivos siguen consultables con filtro e historial.
- No pueden seleccionarse en registros nuevos.
- React muestra estado; backend decide acciones.

### 4.11 Códigos alternos

No usar GenericForeignKey ni owner_type/owner_id sin FK.

AlternateCode tendrá FK opcional a material y producto, y restricción que exija exactamente uno.

- Empresa igual a la del propietario, respaldada por integridad fuerte.
- system de 1 a 50; ejemplos ERP, SAP, CLIENTE.
- code de 1 a 100, recortado.
- valid_from opcional; sin valor, vigente desde creación.
- valid_until opcional y posterior a inicio.
- Baja lógica con is_active.
- Sin vigencias activas solapadas para empresa + tipo + sistema + código, case-insensitive.
- El propietario tampoco repite sistema+código en vigencias solapadas.
- Búsqueda ordinaria usa códigos activos y vigentes.
- Toda mutación se audita.

## 5. Modelo de datos requerido

Crear app Django catalog o nombre coherente; no mezclar modelos en organization. Todos usan UUID, timestamps, índices reales y PROTECT salvo regla explícita.

### 5.1 UnitOfMeasure

- id, code(20), name(100), symbol(20).
- dimension, factor, offset=0, display_decimals, is_base, is_active.
- created_at, updated_at, created_by, updated_by; actores nulos solo para carga inicial.

Restricciones PostgreSQL: Lower(code) único, factor positivo, decimales 0..12, base implica factor 1/offset 0 y una base condicional por dimensión.

### 5.2 Categorías

- UUID, company, code(50), name(150), description(1000).
- parent opcional, sort_order no negativo, is_active.
- timestamps y actores.

Agregar unicidad empresa+Lower(code), índices empresa/estado y empresa/padre/orden, y empresa coherente. Validar ciclos en toda ruta de escritura.

### 5.3 Material

- UUID, empresa, código, nombre, descripción.
- categoría opcional de material de la misma empresa.
- unidad base, tipo, lote, vencimiento, vida útil, estado.
- timestamps y actores.

Índices: empresa+código, empresa/estado, empresa/categoría y nombre. Restricción de vida útil.

### 5.4 Product

- UUID, empresa, código, nombre, descripción.
- categoría de producto de la misma empresa y unidad base.
- descripción/cantidad/unidad de presentación.
- lote, vencimiento, vida útil, estado.
- timestamps y actores.

Agregar restricciones equivalentes y coherencia de presentación.

### 5.5 AlternateCode

- UUID, empresa, material opcional, producto opcional.
- sistema, código, inicio/fin, estado.
- timestamps y actores.

Agregar propietario exclusivo, empresa coherente, vigencia válida e índices normalizados. Si evitar solapes exige extensión PostgreSQL, documentarla/probarla; una alternativa debe proteger concurrencia y explicar garantías.

### 5.6 CatalogImport

- UUID, empresa, catalog_type materials/products.
- nombre original saneado, content type, tamaño, SHA-256.
- estado: uploaded, validating, invalid, validated, executing, completed, failed, expired.
- totales de filas, válidas, inválidas, creadas y actualizadas.
- fechas, actor y correlation id.
- failure_code y mensaje seguro; nunca traceback.
- timestamps.

### 5.7 ImportRowResult

- UUID, importación, número de fila, identificador saneado.
- datos normalizados JSON solo con campos permitidos.
- estado: valid, invalid, created, updated, skipped.
- errores JSON con field, code, message.

No guardar secretos, rutas locales ni contenido arbitrario.

## 6. Permisos y alcance

| Permiso | Nivel | Uso |
|---|---|---|
| catalog.view_catalog | empresa/planta | Consultar unidades y activos. |
| catalog.manage_materials | corporativo | Administrar materiales y códigos. |
| catalog.manage_products | corporativo | Administrar productos y códigos. |
| catalog.manage_categories | corporativo | Administrar categorías. |
| catalog.manage_units | corporativo | Administrar unidades globales. |
| catalog.import_catalog | corporativo | Validar y ejecutar importaciones. |
| catalog.export_catalog | corporativo | Exportar catálogos. |
| catalog.view_history | empresa/planta | Consultar historial autorizado. |

- No otorgarlos automáticamente a usuarios existentes.
- Seeds de roles explícitos e idempotentes; migraciones no alteran roles productivos.
- Superusuario tiene acceso total.
- Corporativo solo actúa en sus empresas.
- Planta no modifica catálogos corporativos aunque su rol contenga el permiso.
- Operador consulta activos; historial requiere permiso.
- Backend autoriza; interfaz solo refleja capacidades.

## 7. API REST v1

Todas las rutas bajo /api/v1/catalog/.

### 7.1 Unidades

- GET/POST /units/.
- GET/PATCH /units/{id}/.
- POST /units/{id}/activate/ y /deactivate/.
- GET /units/{id}/history/.
- POST /units/convert/ con value, from_uom, to_uom.

### 7.2 Categorías

- CRUD sin DELETE para /material-categories/ y /product-categories/.
- Acciones activate, deactivate, history.
- GET .../tree/?company={uuid}&include_inactive=false.

### 7.3 Materiales y productos

- CRUD sin DELETE para /materials/ y /products/.
- Acciones activate, deactivate, history.
- Subrecurso documentado para códigos alternos.
- PATCH para edición parcial; PUT completo solo si se prueba.

### 7.4 Importaciones

- POST /imports/validate/: archivo, empresa y tipo; no modifica maestros.
- GET /imports/{id}/: estado y totales.
- GET /imports/{id}/rows/: resultados paginados.
- POST /imports/{id}/execute/: solo validada y sin errores.
- GET /imports/{id}/errors.csv.

Execute usa exactamente el archivo validado, verificado con SHA-256.

### 7.5 Búsqueda

GET /search/?company={uuid}&q={texto}&type=material|product|all&include_inactive=false

- Consulta de 2 a 100 caracteres.
- Busca código, nombre y código alterno vigente.
- Resultado: type, id, code, name, base_uom, is_active, coincidencia.
- Límite documentado; no reemplaza exportación.

### 7.6 Listados

Según aplique: company, search, is_active, category, base_uom, material_type, lot_control, expiry_control, ordering, page, page_size.

Orden permitido: código, nombre, categoría, estado, creación y actualización. Parámetros inválidos responden 400.

### 7.7 Errores y concurrencia

- Formato oficial en 400, 401, 403, 404, 409, 413, 415, 429 y 500.
- Unicidad, estado o dependencia: 409 estable.
- Campo inválido: 400 con fields.
- Archivo grande: 413; formato inválido: 415.
- Operaciones compuestas con transaction.atomic.
- Bloqueo/idempotencia para doble ejecución.
- Concurrencia no crea duplicados ni dos bases por dimensión.
- No exponer traceback, SQL ni rutas internas.

OpenAPI documenta rutas, esquemas, enumeraciones, filtros, permisos y ejemplos. Una prueba detectará rutas sin documentar.

## 8. Importación CSV segura

### 8.1 Formato y límites

- Solo CSV UTF-8 o UTF-8 con BOM, separado por coma.
- Encabezado obligatorio; orden libre, nombres exactos.
- Rechazar columnas desconocidas, obligatorias ausentes y duplicadas.
- Máximo 5 MiB, 10.000 filas y 32 KiB por línea.
- Rechazar vacío, binario, comprimido, NUL y codificación inválida.
- No confiar solo en extensión o Content-Type.
- Sanear nombre; nunca usarlo como ruta.

### 8.2 Materiales

Obligatorias: code, name, base_uom, material_type, lot_control, expiry_control.

Opcionales: description, category_code, shelf_life_days, alternate_system, alternate_code.

### 8.3 Productos

Obligatorias: code, name, base_uom, lot_control, expiry_control.

Opcionales: description, category_code, shelf_life_days, presentation_description, presentation_quantity, presentation_uom, alternate_system, alternate_code.

Booleanos aceptados: true/false y 1/0. No interpretar fórmulas ni formatos regionales.

### 8.4 Validación y ejecución

- Validar todas las filas y devolver todos los errores detectables.
- Detectar duplicados internos y conflictos con base.
- Validar nunca escribe maestros.
- Con una fila inválida, estado invalid y execute responde 409.
- El usuario corrige y crea nueva validación; no hay editor de filas.
- Sin errores, estado validated.
- Ejecución completa en una transacción: todas o ninguna.
- Código existente actualiza campos permitidos; inexistente crea. Previsualizar create/update.
- Coincidencia inactiva es error; no reactivar por importación.
- Cambio concurrente tras validar aborta todo con 409.
- Puede ser síncrona si se prueba el límite; lógica desacoplada para futuro worker.
- No mantener transacción durante carga o análisis.

### 8.5 Descarga segura

- errors.csv exige mismo alcance y permiso.
- Neutralizar celdas que comienzan por igual, suma, resta, arroba, tab o retorno para evitar CSV injection.
- Content-Disposition seguro y nombre generado.
- No mezclar empresas.

## 9. Auditoría e historial

Acciones mínimas:

- catalog.unit_created/updated/activated/deactivated.
- catalog.category_created/updated/activated/deactivated.
- catalog.material_created/updated/activated/deactivated.
- catalog.product_created/updated/activated/deactivated.
- catalog.alternate_code_created/updated/deactivated.
- catalog.import_validated/executed/failed.
- catalog.exported y catalog.denied.

Cada evento incluye actor, fecha, resultado, empresa, planta si aplica, entidad, correlation id, motivo y cambios redactados.

Historial significa auditoría inmutable, no versiones restaurables. No auditar cada lectura normal; sí exportación, importación, mutación y rechazo sensible.

## 10. Interfaz React

Agregar sección Catálogos según capacidades:

1. Unidades y conversor.
2. Categorías de materiales.
3. Categorías de productos.
4. Materiales: lista, formulario, detalle, códigos e historial.
5. Productos: lista, formulario, detalle, presentación, códigos e historial.
6. Importaciones: carga, previsualización, errores, descarga, ejecución y resultado.
7. Búsqueda unificada.

Requisitos:

- Componentes/tokens actuales y diseño adaptable.
- Filtros, página, orden y estado persistentes en URL.
- Paginación servidor; no cargar todo en navegador.
- Estados carga, vacío, error, sin permiso y sin conexión.
- Formularios accesibles y validación en línea.
- Confirmación con motivo para estado.
- Árbol/tablas por teclado, foco visible y semántica.
- No depender solo del color.
- Previsualización con totales, operación y errores por fila.
- Textos en español correcto.

Jazzmin solo como soporte sin saltarse alcance/servicios/auditoría. Si no puede garantizarlos, dejar catálogo solo lectura allí.

## 11. Estructura técnica

Separar selectores de visibilidad, servicios de escritura, conversión, jerarquías, códigos/vigencias, parser/validador, ejecutor transaccional, API y auditoría.

No concentrar reglas en vistas ni confiar solo en serializers. Usar select_related/prefetch_related, evitar N+1 e indexar filtros reales. PostgreSQL sigue siendo fuente de verdad; no añadir caché prematura.

## 12. Pruebas obligatorias

### 12.1 Datos

- Unicidad case-insensitive por ámbito.
- Restricciones con ORM, bulk_create, update y SQL directo cuando correspondan a PostgreSQL.
- Padre de otra empresa y ciclos rechazados.
- Propietario exclusivo y empresa coherente.
- Presentación y vida útil.
- Una base por dimensión con concurrencia.
- Migración vacía, desde Sprint 02 y reversión razonable.

### 12.2 Conversiones

- Todas las unidades iniciales y temperatura en ambos sentidos.
- Negativos válidos y cero absoluto rechazado.
- Dimensiones distintas e inactivas rechazadas.
- Precisión Decimal y redondeo.

### 12.3 API/autorización

- 401, 403 y 404.
- Matriz superusuario/corporativo/planta/operador.
- Planta consulta activos pero no modifica.
- Aislamiento en lista, detalle, búsqueda, historia, importación y descarga.
- CSRF, errores, X-Request-ID, filtros, orden y paginación.
- Conflictos concurrentes estables.

### 12.4 Importación/seguridad

- Válida, actualización, cinco errores en 100 filas, duplicados y conflictos.
- Encabezados faltantes, desconocidos y duplicados.
- UTF-8/BOM y codificación inválida.
- Vacío, binario, comprimido, NUL, exceso de tamaño, filas y línea.
- CSV injection neutralizada.
- Validación no escribe; inválida no ejecuta.
- Cambio posterior aborta; doble solicitud no duplica.
- Fallo durante ejecución revierte todo.
- Otra empresa no consulta ni descarga.

### 12.5 React/E2E

- Menús, URL persistente, formularios, errores y estados.
- Navegación por teclado.
- E2E sin reintentos ocultos: categorías, material, producto, conversión, búsqueda alterna, archivo erróneo, corrección, ejecución, desactivación e historial.
- Sin solicitudes repetitivas en reposo.

### 12.6 Calidad

- Suites completas, Ruff/lint, typecheck y build.
- OpenAPI/cobertura de rutas, Compose, secretos.
- Independencia de orden y reloj.
- Sin regresión en login, organización, roles, auditoría y contexto.

## 13. Rendimiento verificable

Probar con datos sintéticos:

- 10.000 materiales.
- 5.000 productos.
- Al menos 1.000 códigos alternos.
- Importación de 10.000 filas.

Documentar paginación, ausencia de N+1, consultas estables, lectura eficiente y ausencia de sondeo descontrolado. Registrar mediciones sin prometer tiempos dependientes del CI.

## 14. Demostración

Crear seed_catalog_demo idempotente y sin contraseñas en Git.

1. Entrar como administrador corporativo.
2. Mostrar que administrador de planta consulta pero no modifica.
3. Mostrar conversiones de masa, volumen y temperatura.
4. Crear ambos árboles.
5. Intentar ciclo y demostrar rechazo.
6. Crear material con vencimiento.
7. Crear producto con presentación.
8. Crear código alterno y buscarlo.
9. Validar CSV de 100 materiales con exactamente cinco errores y cero escrituras.
10. Descargar errores, corregir y revalidar.
11. Ejecutar 100 filas válidas atómicamente.
12. Desactivar producto con motivo y conservar historial.
13. Intentar acceso de otra empresa.
14. Consultar auditoría con actor, cambios, empresa y correlation id.

CSV sintéticos versionados de forma segura o generados por comando.

## Ajustes de la matriz funcional (ADR-0005)

El Sprint 03 ya está entregado. Este ajuste se implementa como ampliación de la app de catálogos dentro del Sprint 08, que es el primero que lo usa.

- **Terceros**: catálogo opcional por empresa de clientes, proveedores y propietarios de material (`ThirdParty`: código, nombre, tipo de persona, identificación tributaria, país, activo). Código único por empresa sin distinguir mayúsculas.
- Un tercero inactivo no se ofrece en nuevos registros, pero se conserva en el histórico.
- Este sprint solo crea el catálogo; el propietario del material en lotes e inventario se implementa en el Sprint 08.

## 15. Fuera de alcance

- Proveedores/clientes y sus códigos.
- Precios, costos, monedas e impuestos.
- Compras, ventas, almacenes, inventarios, lotes y movimientos.
- Recetas/BOM, órdenes y planeación.
- Empaques multinivel, pallets e impresión.
- Atributos regulatorios exclusivos.
- ERP, Excel/XLSX, importación parcial y editor de filas.
- Restauración de versiones.
- PLC, protocolos y HMI Lite.

Registrar propuestas en backlog.

## 16. Plan por sesión

### Sesión 1 — martes 16 de febrero de 2027

Línea base, diseño, permisos, app, unidades, migraciones y conversiones.

### Sesión 2 — jueves 18 de febrero de 2027

Categorías, integridad, jerarquía, estados, API, OpenAPI y pruebas.

### Sesión 3 — sábado 20 de febrero de 2027

Materiales, códigos, historial, búsqueda, aislamiento y React inicial.

### Sesión 4 — martes 23 de febrero de 2027

Productos, presentación, vida útil, React, concurrencia e integridad.

### Sesión 5 — jueves 25 de febrero de 2027

Importador, UI, descargas, atomicidad, volumen, E2E y documentación.

### Sesión 6 — sábado 27 de febrero de 2027

Regresión, CI, seed, demostración, informe y PR sin fusionar.

Las fechas son el plan original; si se ejecuta antes, conservar el orden sin falsificar fechas.

## 17. Criterios de terminado

- Historias, reglas y aceptación implementadas o bloqueo explícito.
- Sin funciones de sprints posteriores.
- Migraciones vacías y desde Sprint 02.
- Integridad crítica en PostgreSQL y API.
- API/React usan permisos con alcance.
- OpenAPI coincide.
- Auditoría suficiente y sin secretos.
- Validación inválida no escribe; ejecución válida atómica e idempotente.
- Backend, frontend, E2E, lint, typecheck, build, Compose y seguridad pasan localmente y en seis jobs de CI.
- Documentación reproducible.
- Sin secretos, datos reales, binarios grandes ni cambios de logo.
- Revisión sin bloqueantes y aceptación del orquestador.

## 18. Entrega obligatoria de Claude

Crear docs/claude/SPRINT-03-ENTREGA.md con:

1. Resumen funcional.
2. Evidencia historia/criterio.
3. Decisiones y desviaciones.
4. Archivos y módulos.
5. Modelos, restricciones, índices y migraciones.
6. Matriz de permisos.
7. API, filtros y OpenAPI.
8. Pantallas y estados.
9. Importación y seguridad.
10. Auditoría.
11. Pruebas con comandos y cantidades.
12. Medición de volumen/consultas.
13. Instalación, migración y seed.
14. Resultado de los 14 pasos.
15. Riesgos, deuda y trabajo no realizado.
16. Commit final y enlace al PR.

Antes de revisión debe declarar:

- que no fusionó;
- que no cambió logo, login, usuario ni arquitectura;
- que no implementó inventario, proveedores, recetas, ERP o PLC;
- estado de cada job de CI;
- preguntas abiertas que puedan alterar datos o contratos.
