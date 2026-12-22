# Diseño preliminar del Sprint 06: importación de órdenes desde ERP (análisis AORD/AMAT)

Estado: borrador para revisión de Juan y Codex, 2026-12-22. No se implementa hasta su aprobación.

## 1. Contexto y decisión

Decisión arquitectónica del 2026-12-22:

- **Sprint 05:** Recetas, formulaciones y versionamiento (ver la ampliación en `docs/sprints/SPRINT-05.md`).
- **Sprint 06:** órdenes de producción, creación manual, consecutivos configurables e importación **manual** mediante perfiles TXT, CSV, JSON y XML.
- **Sprint 15:** conectores ERP automáticos (API, SFTP, carpetas vigiladas) y operación programada.
- **Fuentes externas e integración con SCADA:** ver [ADR-0004](../ADR/0004-postgresql-unica-base-transaccional.md). El Sprint 15 reutiliza el pipeline de staging de este diseño para API, ODBC, SFTP o middleware; el conector solo obtiene los datos.

Una orden del Sprint 06 referenciará una versión inmutable de receta del Sprint 05 y guardará como snapshot los componentes recibidos, aunque difieran de la receta. Los componentes de AMAT son los componentes planificados de cada orden, no una receta maestra.

Este documento parte de dos archivos reales del ERP de un cliente piloto: `AORD` (cabeceras de órdenes) y `AMAT` (componentes). Se analizaron solo por su estructura. Los archivos y sus datos no se guardan en Git; aquí los valores literales del cliente se describen por su forma, y los códigos constantes se nombran C1 a C4.

## 2. Análisis estructural

Ambos archivos son texto ASCII sin BOM, líneas CRLF (también la última), separador `;`, sin encabezados, sin comillas y con número fijo de campos: 13 en AORD (26 líneas) y 12 en AMAT (505 líneas). No hay caracteres acentuados. Las cantidades van con un espacio inicial, punto decimal y siempre 3 decimales. Los códigos con ceros a la izquierda deben conservarse como texto.

Grado: **Demostrado** = los datos lo prueban en todas las líneas; **Hipótesis** = compatible con los datos, por confirmar; **Desconocido** = sin base para interpretarlo.

### 2.1 AORD: cabecera de orden (13 campos)

| # | Forma observada | Valores | Interpretación | Grado |
| --- | --- | --- | --- | --- |
| 1 | texto fijo `AORD_1` | 1 distinto | Tipo de registro | Demostrado |
| 2 | 4 caracteres alfanuméricos (C1) | 1 distinto | También en AMAT; podría ser la clase de orden del ERP | Hipótesis |
| 3 | 12 dígitos con ceros a la izquierda | 26, único por línea | Número de orden; clave de relación con AMAT | Demostrado |
| 4 | 4 dígitos (C2) | 1 distinto | También en el nombre del archivo; podría ser el centro o planta | Hipótesis |
| 5 | 5 dígitos | 25 distintos | Código del producto; igual al campo 12 de AMAT en todas las líneas | Demostrado |
| 6 | texto, hasta 29 caracteres | 25 distintos | Descripción del producto | Demostrado |
| 7 | decimal, 3 decimales | 4.000 a 52.000 | Cantidad de la orden: suma exacta de sus componentes en AMAT | Demostrado |
| 8 | `KG` | 1 distinto | Unidad de la cantidad | Demostrado |
| 9 | 4 dígitos (C3) | 1 distinto | También en cada componente de AMAT; podría ser un almacén | Hipótesis |
| 10 | 10 dígitos con ceros | 26 distintos, consecutivos con huecos | Segundo identificador por orden | Desconocido |
| 11 | decimal, 3 decimales | 1 a 13 | Cantidad / campo 11 = 3.000 o 4.000 en todas las órdenes: compatible con número de bachadas | Hipótesis |
| 12 | 5 dígitos | igual al campo 5 en todas | Redundante aquí; podría ser un código de fórmula | Desconocido |
| 13 | entero de 3 o 4 dígitos | 26 distintos | Dos órdenes del mismo producto traen valores y componentes distintos | Desconocido |

### 2.2 AMAT: componentes de la orden (12 campos)

| # | Forma observada | Valores | Interpretación | Grado |
| --- | --- | --- | --- | --- |
| 1 | texto fijo `AMAT_1` | 1 distinto | Tipo de registro | Demostrado |
| 2 | C1 | 1 distinto | Igual al campo 2 de AORD | Hipótesis |
| 3 | 12 dígitos | 26 distintos | Número de orden: las 26 órdenes están en ambos archivos, sin huérfanas | Demostrado |
| 4 | 4 dígitos, paso de 10 | hasta 32 por orden | Posición; se repite cuando el componente se reparte en varios lotes | Demostrado |
| 5 | letra + 4 dígitos (473) o numérico de 4 a 6 dígitos (32) | 83 distintos | Código del componente; formatos mezclados | Demostrado |
| 6 | texto, hasta 35 caracteres | 83 distintos | Descripción del componente | Demostrado |
| 7 | 4 dígitos (C4) | 1 distinto | Podría ser la operación o fase | Desconocido |
| 8 | decimal, 3 decimales | 0,400 a 18.291 | Cantidad del componente | Demostrado |
| 9 | `KG` | 1 distinto | Unidad | Demostrado |
| 10 | C3 | 1 distinto | Igual al campo 9 de AORD | Hipótesis |
| 11 | texto variable | 74 distintos | Parece lote o referencia de origen: 10 dígitos, mes y año, 4 dígitos, alfanuméricos y un valor genérico de «varios» | Hipótesis |
| 12 | 5 dígitos | 25 distintos | Producto padre, igual al campo 5 de AORD | Demostrado |

### 2.3 Relaciones y reglas demostradas

- **Orden ↔ componentes:** AORD 3 = AMAT 3. Cada orden tiene entre 11 y 32 líneas.
- **Cantidad:** en las 26 órdenes la suma de componentes es igual a la cantidad de la cabecera. No aparece merma.
- **Reparto por lote:** en 6 órdenes una misma posición aparece 2 o 3 veces con el mismo componente y lotes distintos. La clave de una línea no puede ser solo orden y posición.
- **Sin fechas:** ningún campo es una fecha de la orden. Los valores de mes y año de AMAT 11 no son fechas de programación. `received_at` e `imported_at` serán metadatos internos, no fechas del ERP.
- **Nombre de archivo:** ambos comparten un sufijo numérico de 19 dígitos que contiene C2 y lo que parece una fecha y hora. Hipótesis útil para emparejar los dos archivos, no dato confirmado.
- **Producto repetido:** el mismo producto aparece en dos órdenes con 24 y 25 componentes. La lista viene por orden, no por producto.

## 3. Modelo normalizado propuesto

UUID público, UTC, `Decimal`, empresa y planta en cada fila, FK compuestas y restricciones en PostgreSQL además de la API.

### 3.1 Orden y componentes

| Entidad | Campos principales | Reglas en PostgreSQL |
| --- | --- | --- |
| `ProductionOrder` | empresa, planta, `order_no` interno, `origin` (`manual`/`import`), sistema, número y tipo externos, producto, versión de receta, cantidad y unidad, estado, lote de importación, hash de contenido, `received_at`, `imported_at` | Número interno único por empresa + planta + `order_no` (el UUID público es el identificador global); externo único por empresa y sistema; cantidad > 0 |
| `ProductionOrderComponent` | orden, posición externa, secuencia, material, código y descripción externos tal como llegaron, cantidad, unidad, fila de origen | Cantidad > 0; varias líneas por posición permitidas |
| `OrderNumberSequence` | empresa, alcance (`plant` con planta, o `company` sin planta), prefijo, relleno, siguiente valor, reinicio (nunca o anual) | Una sola secuencia efectiva por planta (la suya o la corporativa, nunca ambas); alcance, prefijo, relleno y reinicio inmutables tras emitir el primer número; bloqueo de fila; sin duplicados bajo concurrencia; ejemplo `OPM-00001` |

La versión de receta puede faltar en borrador y es obligatoria al liberar (sección 7.1).

### 3.2 Importación

| Entidad | Campos principales | Para qué |
| --- | --- | --- |
| `ImportBatch` | empresa, planta, versión de perfil, modo, estado, conteos, cargado y confirmado por, fechas, `correlation_id` | Una corrida de la carga a la confirmación |
| `ImportFile` | lote, papel (`header`, `detail`, `single`), nombre original, tamaño, SHA-256, codificación, referencia al almacenamiento del original | Conservar el archivo tal cual; detectar repetidos |
| `StagedOrder` | lote, número externo, datos normalizados, hash, estado, comparación (`new`, `unchanged`, `changed`, `conflict`), orden destino | Vista previa por orden |
| `StagedOrderLine` | orden en staging, archivo y línea de origen, datos crudos y normalizados, hash, estado | Cada componente con su origen exacto |
| `ImportMessage` | lote, archivo, línea, orden, severidad, código, campo, mensaje | Reporte de aceptados, advertencias y rechazos |

Equivalencias: productos y materiales con los códigos alternos del Sprint 03 (`AlternateCode`); para unidades, planta y tipo de orden, `CodeMapping` (empresa, sistema, tipo, externo, interno).

## 4. Perfiles y mapeos configurables

Un perfil es declarativo: no ejecuta código, expresiones libres ni consultas. Cada versión aprobada es inmutable y cada lote guarda la versión usada.

- `ImportProfile`: empresa, código, nombre, sistema externo, entidad destino, activo.
- `ImportProfileVersion`: perfil, número, estado (`draft`, `approved`, `retired`), definición validada por esquema JSON, creada y aprobada por.

| Bloque | Opciones | Ejemplo AORD/AMAT |
| --- | --- | --- |
| Disposición | un archivo; cabecera y detalle separados; un archivo con varios tipos de registro | Dos archivos |
| Emparejamiento | regex sobre el nombre con un grupo compartido; o carga manual de ambos | `^AORD_(\d+)\.txt$` y `^AMAT_(\d+)\.txt$` |
| Formato | TXT delimitado, TXT de ancho fijo, CSV, JSON, XML | TXT delimitado |
| Lectura | codificación, BOM, fin de línea, delimitador, comillas, encabezados, líneas a omitir | ASCII/UTF-8, `;`, sin comillas ni encabezado |
| Filtro de registro | campo y valor por tipo de línea | campo 1 = `AORD_1` / `AMAT_1` |
| Campos | posición, rango fijo, nombre de encabezado, ruta JSON o XPath restringidos | AORD 3 → número externo |
| Números y fechas | separador decimal y de miles, decimales, formatos de fecha y zona | punto decimal, 3 decimales, sin fechas |
| Relación | campos de cabecera = campos de detalle | AORD 3 = AMAT 3 |
| Equivalencias | sistema y tabla por tipo de código | material por código alterno del sistema |
| Validaciones | lista blanca con severidad `error` o `warning` | suma de componentes = cantidad |
| Modo y duplicados | atómico o parcial; archivo repetido; orden existente | atómico; archivo repetido bloqueado |

**Transformaciones permitidas** (lista cerrada, en orden): recortar, mayúsculas o minúsculas, quitar o completar ceros, decimal con el separador del perfil, fecha con el formato del perfil, equivalencia, constante, concatenar con separador fijo, subcadena por posiciones. Cada una falla con un mensaje claro y nunca adivina.

**Validaciones disponibles:** obligatorio, longitud, patrón, rango, código existente y activo, unidad convertible, número externo no vacío y único en el archivo, cabecera con detalle y detalle con cabecera, suma frente a cantidad con tolerancia, líneas idénticas repetidas.

**Mapeo de ejemplo (solo campos demostrados):**

| Destino | Origen | Transformaciones |
| --- | --- | --- |
| Número externo | AORD 3 | recortar |
| Producto | AORD 5 | equivalencia de producto |
| Cantidad | AORD 7 | recortar, decimal |
| Unidad | AORD 8 | equivalencia de unidad |
| Planta | elegida al cargar, o AORD 4 si se confirma | equivalencia de planta |
| Posición | AMAT 4 | recortar |
| Material | AMAT 5 | equivalencia de material |
| Cantidad del componente | AMAT 8 | recortar, decimal |
| Unidad del componente | AMAT 9 | equivalencia de unidad |

Los campos no demostrados (incluidos AORD 11 y AMAT 11) permanecen **únicamente en staging**, en los datos crudos de la línea. No pasan a la orden ni a sus componentes hasta que se confirme su significado y se apruebe una versión de perfil que los mapee.

## 5. Flujo de importación y estados

Nada se escribe en las órdenes hasta confirmar la vista previa.

```mermaid
stateDiagram-v2
    [*] --> Cargado
    Cargado --> Analizando
    Analizando --> ConErrores: error bloqueante
    Analizando --> VistaPrevia
    VistaPrevia --> CanceladoOVencido: cancelar o vencer
    VistaPrevia --> Confirmando: confirmar
    Confirmando --> Completado
    Confirmando --> CompletadoConRechazos: modo parcial
    Confirmando --> Fallido: rollback total
```

1. **Cargar:** empresa, planta, perfil y archivos. Se guardan con su SHA-256; un hash repetido sigue la política del perfil.
2. **Emparejar y leer** con la regla, codificación y formato del perfil.
3. **Normalizar y validar:** mapeo, transformaciones, equivalencias y validaciones; mensajes con archivo, línea, campo y código.
4. **Comparar** por empresa, sistema y número externo: nueva, sin cambios, cambiada o en conflicto. Una orden liberada nunca cambia por importación.
5. **Vista previa** con conteos, órdenes, componentes y mensajes. Vence si no se confirma en el plazo configurado.
6. **Confirmar** con un permiso distinto al de cargar; bloquea, revalida y escribe en una transacción. Un cambio desde la vista previa pasa a conflicto, no se sobrescribe.
7. **Reporte** de aceptadas, sin cambios, advertencias y rechazadas, descargable en CSV, con archivo original, hash y versión de perfil.

**Duplicados e idempotencia:** archivo por SHA-256 en la empresa; orden por empresa + sistema + número externo (único en PostgreSQL), omitida si su hash coincide; línea idéntica por hash (la misma posición con otro lote es válida). Confirmar dos veces da el mismo resultado. Reprocesar crea un lote nuevo enlazado al anterior. Dos confirmaciones simultáneas del mismo número externo terminan en una creada y otra en conflicto.

**Órdenes manuales:** se crean en pantalla con número de `OrderNumberSequence` dentro de la transacción (`OPM-00001`, `OPM-00002`…); prefijo, relleno y reinicio configurables. Con secuencias por planta el mismo número puede repetirse en otra planta de la empresa; la unicidad es empresa + planta + `order_no`.

**Cambio de secuencia:** activar, reemplazar o pasar de planta a corporativa (o al contrario) es una operación transaccional y auditada con motivo. Bloquea las secuencias y plantas afectadas, comprueba que los próximos números no colisionen con órdenes existentes (si colisionan responde `409` y pide otro prefijo, otro siguiente valor u otra configuración) y deja exactamente una secuencia efectiva por planta aunque haya dos activaciones concurrentes. Una secuencia que ya emitió números no cambia alcance, prefijo, relleno ni reinicio: se retira y se clona o se crea otra. Retirar no altera ni renumera órdenes históricas. Comparten modelo y reglas con las importadas.

**Seguridad y auditoría:** perfiles por empresa; lotes por empresa y planta dentro del alcance (`RoleAssignment`); fuera de alcance 404, referencia ajena 400 neutral. Permisos: los de [SPRINT-06.md](../sprints/SPRINT-06.md) (`imports.*`, `import_profiles.*`, `code_mappings.manage`, `order_sequences.manage`, `orders.*`). Auditoría de carga, análisis, confirmación, cancelación, vencimiento y cambios de perfil con hash, versión, conteos y `correlation_id`, sin contenido de archivos. Límites de tamaño, líneas y tiempo por perfil; fórmulas de hoja de cálculo neutralizadas en el CSV. La importación no libera órdenes ni envía nada al PLC.

## 6. Requisitos pendientes de seguridad y almacenamiento

Añadidos en la revisión arquitectónica del 2026-12-22. Se detallan antes de implementar el Sprint 06:

- **XML seguro:** sin entidades externas (XXE), sin DTD, sin expansión de entidades ni inclusiones; parser endurecido.
- **Límites:** tamaño máximo de archivo, número de líneas o nodos, profundidad máxima de anidación en JSON y XML, longitud de campo y tiempo de análisis, por perfil y con un tope global.
- **Expresiones regulares seguras:** motor sin retroceso catastrófico o con tiempo máximo, longitud de patrón limitada y validación al guardar el perfil.
- **XPath restringido:** solo rutas de ubicación sobre el documento (sin funciones, variables ni ejes arbitrarios); lo mismo para rutas JSON.
- **Almacenamiento abstraído:** los originales se guardan a través de una interfaz de almacenamiento (base de datos, disco o almacenamiento de objetos) intercambiable sin cambiar el modelo; el lote guarda la referencia y el SHA-256.
- **Cifrado y retención:** originales cifrados en reposo, con política de retención configurable por empresa y eliminación auditada al vencer.
- **Campos desconocidos solo en staging:** ver sección 4.

## 7. Decisiones cerradas y datos por cliente

### 7.1 Decisiones cerradas para implementar

Son las aprobadas en [SPRINT-06.md](../sprints/SPRINT-06.md); si difieren, manda ese documento.

| Tema | Decisión |
| --- | --- |
| Receta al importar y al liberar | Una orden importada puede quedar en borrador sin receta. Antes de liberar debe enlazar una versión aprobada y vigente; solo esa puede liberarse. |
| Diferencias contra la receta | Los componentes importados mandan para el snapshot de la orden. Si difieren de la receta se muestra una desviación que exige resolución con motivo; por defecto bloquea la liberación hasta que un planificador autorizado la acepte. Nunca modifica la receta. |
| Maestros inexistentes | Producto, material, unidad, planta o código sin equivalencia producen error. La importación no crea maestros. |
| Suma de componentes frente a cantidad | La tolerancia procede del perfil; por defecto es cero y el incumplimiento es error. |
| Modo de confirmación | Atómico por defecto. El modo parcial solo se habilita de forma explícita en una versión aprobada del perfil. |
| Quién confirma | Quien carga puede confirmar si tiene ambos permisos. El control dual de importación es una política de empresa configurable, desactivada por defecto. |
| Fechas | Las ausentes dejan la orden sin programar; deben completarse antes de pasar a `planned`. |
| Consecutivo manual | Secuencia transaccional; una sola efectiva por planta; cambios de secuencia sin colisión (`409`), auditados y sin renumerar históricos; valor inicial recomendado: alcance por planta, `OPM-`, relleno 5, sin reinicio, sin año salvo configuración. Número interno único por empresa + planta + `order_no`; UUID público como identificador global; secuencia de alcance empresa opcional para numeración corporativa. |
| Reenvíos | Una importación nunca modifica una orden liberada, iniciada, terminada o cancelada; ese reenvío es conflicto. Los borradores se comparan como nueva, sin cambios, cambiada o en conflicto (sección 5). |
| Idempotencia | Confirmar es idempotente y dos confirmaciones concurrentes no duplican la orden. |
| Archivo repetido | Lo detecta el SHA-256 y lo resuelve la política de la versión del perfil. |
| Originales | Se conservan con SHA-256, cifrados en reposo y con retención configurable por empresa; los límites globales no los supera ningún perfil. |
| Campos sin significado confirmado | Quedan solo en staging (sección 4). |
| Integración de ejecución | Outbox en `pending` o `cancelled`; “Pendiente de integración; no transmitida” (sección 9). |

### 7.2 Datos pendientes de confirmar con cada cliente o perfil

Son valores de configuración de un perfil, no reglas del producto. Ninguno bloquea el diseño genérico ni se convierte en regla fija para un cliente: con el piloto (AORD/AMAT) se confirman al aprobar su versión de perfil.

**Significado de campos del piloto** (con el cliente o quien administre su ERP)

1. AORD 2 y AMAT 2 (C1): ¿clase de orden? ¿Llegarán otras clases?
2. AORD 4 (C2): ¿centro o planta? ¿Un archivo trae siempre una sola planta?
3. AORD 9 y AMAT 10 (C3): ¿almacén de consumo o de entrega?
4. AORD 10: ¿qué documento o lote es?
5. AORD 11: ¿número de bachadas? ¿De dónde sale el tamaño de bachada?
6. AORD 12: ¿siempre el producto, o puede ser otra fórmula?
7. AORD 13: ¿qué es?
8. AMAT 7 (C4): ¿operación o fase? ¿Puede haber varias por orden?
9. AMAT 11: ¿lote del insumo? ¿Informativo o de consumo obligatorio? ¿Qué significa el valor genérico de «varios»?

**Configuración de cada perfil**

10. Nombre de archivo: composición del sufijo y si los dos archivos llegan siempre juntos.
11. Codificación (UTF-8, ISO-8859-1 u otra) y tildes.
12. Unidades admitidas y sus equivalencias.
13. Tamaño máximo de archivo y de filas, dentro de los límites globales.
14. Retención de originales de la empresa.
15. Política de archivo repetido (bloquear o permitir con motivo).
16. Si el ERP reenvía órdenes cambiadas con el mismo número o envía anulaciones, y cómo se identifican en el archivo.

## 8. Propuesta de ampliación de `docs/sprints/SPRINT-06.md`

Se agrega al Sprint 06 vigente, sin quitar su contenido:

- **Alcance:** creación manual con consecutivo configurable; importación manual por perfiles TXT/CSV/JSON/XML con staging, vista previa y confirmación; conservación del archivo original, hash y versión de perfil.
- **Modelo:** las entidades de las secciones 3 y 4 y los requisitos de la sección 6; `ProductionOrder` referencia una versión de receta del Sprint 05 y guarda el snapshot de componentes.
- **API:** `/api/v1/import-profiles/` CRUD con versiones, prueba, aprobación y retiro; `/api/v1/code-mappings/`; `POST /api/v1/imports/` (multipart), consulta de órdenes y mensajes del lote, `confirm`, `cancel`, `report.csv`.
- **Reglas:** las de la sección 5.
- **Pruebas:** lectura de cada formato con codificaciones y separadores distintos; cabecera y detalle separados y archivo único; huérfanos; cada transformación y validación; vista previa sin escrituras; confirmación atómica y parcial con rollback; duplicados de archivo, orden y línea; reproceso idempotente; concurrencia de confirmaciones y del consecutivo; mismo `order_no` en dos plantas (válido) y en la misma planta (rechazado por PostgreSQL); secuencia de alcance empresa sin repetidos entre plantas; cambio de secuencia sin colisión; `409` por colisión del nuevo espacio de numeración; inmutabilidad de una secuencia usada; números históricos conservados; dos activaciones concurrentes con una sola secuencia efectiva; aislamiento, permisos y auditoría; un caso con la forma de AORD/AMAT con datos ficticios y otro CSV o JSON de una segunda empresa ficticia.
- **Fuera de alcance:** conectores automáticos (Sprint 15), drivers ODBC y código de SQL Server u otros motores externos; crear o modificar recetas desde una importación; envío al PLC.

## 9. Integracion posterior con SCADA existente

Este diseño tambien cubre plantas en las que un SCADA como InTouch ya se comunica con el PLC; la decision esta en [ADR-0004](../ADR/0004-postgresql-unica-base-transaccional.md). La ruta conceptual es:

```text
ERP -> perfil/conector -> InduGestor MES -> outbox canonica -> adaptador SCADA -> SCADA -> PLC
ERP <- resultados MES  <- inbox validada  <- adaptador SCADA <- SCADA <- PLC
```

Reglas obligatorias:

- InduGestor normaliza el formato de cada ERP antes de crear la orden. El contrato hacia ejecucion no depende de AORD/AMAT ni de la estructura particular del ERP.
- Por planta o linea se configura un solo propietario de ejecucion: SCADA existente o HMI Lite.
- Si InTouch requiere SQL Server, el adaptador replica mensajes hacia una base o esquema de integracion dedicado. PostgreSQL continua siendo la fuente de verdad.
- Las vistas pueden facilitar compatibilidad de lectura, pero las entregas, acuses y resultados usan registros persistentes con identificador, estado y version; una vista por si sola no garantiza entrega ni trazabilidad.
- El SCADA no recibe credenciales de la base principal ni nombres de tablas internas y no cambia directamente el estado de la orden.
- El adaptador valida los acuses y eventos antes de incorporarlos mediante servicios de aplicacion. Todo ingreso es idempotente, auditable y queda correlacionado con la orden y el mensaje publicado.
- Un fallo o desconexion conserva mensajes pendientes y permite reintentar. No se marca una orden como recibida, iniciada o terminada por tiempo transcurrido.
- Los datos minimos del mensaje canonico son: version de contrato, message_id, correlation_id, empresa, planta, linea, orden interna y externa, producto, cantidad/unidad, receta y hash, componentes snapshot, prioridad y fechas planificadas.
- Los datos minimos de respuesta son: message_id original, event_id, tipo de evento, fecha UTC del origen, resultado, codigo/mensaje de error y, cuando aplique, cantidades producidas/consumidas y lotes.

En el Sprint 06 se implementa y prueba la creacion transaccional de la outbox y la visualizacion del mensaje canonico. Antes de transmitirse, el mensaje solo puede estar `pending` o `cancelled`, y la interfaz muestra “Pendiente de integración; no transmitida”. Los estados `published`, `acknowledged` y `rejected`, los reintentos y los resultados pertenecen al sprint que implemente el adaptador SCADA/HMI Lite. No se implementan la conexion a InTouch, la base SQL Server de intercambio, la lectura de eventos del SCADA ni la comunicacion con el PLC. Esos trabajos deben reutilizar el contrato sin modificar el modelo central de ordenes.
