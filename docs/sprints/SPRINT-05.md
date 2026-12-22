# Sprint 05: Recetas, fórmulas y control de versiones

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Gestionar especificaciones productivas aprobadas e inmutables para industrias de mezclas, procesos y manufactura.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como formulador, creo una receta borrador con componentes y parámetros.
- Como aprobador, reviso diferencias y apruebo o rechazo una versión.
- Como planificador, selecciono únicamente versiones vigentes y aprobadas.
- Como auditor, reconstruyo exactamente qué especificación se usó.

## Funcionalidad y pantallas

- Recetas: listado por producto, estado y vigencia.
- Editor de versión con componentes, cantidades, secuencia y tolerancias.
- Comparador entre versiones.
- Flujo de revisión, aprobación, rechazo y obsolescencia.
- Parámetros de proceso y documentos adjuntos.
- Vista de solo lectura de versión aprobada.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- Recipe: company, code, product_id, name, recipe_type, active.
- RecipeVersion: recipe, version_no, status draft/in_review/approved/rejected/obsolete, batch_size, uom, yield_percent, effective dates, created_by, approved_by.
- RecipeComponent: version, sequence, material, quantity, uom, lower/upper_tolerance, phase, optional.
- ProcessParameter: version, equipment_type opcional, code, target, min, max, uom.
- ApprovalDecision and attachment metadata.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- /api/v1/recipes/ CRUD.
- POST /recipes/{id}/versions/ y clone.
- PUT /recipe-versions/{id}/components/ transaccional.
- POST /recipe-versions/{id}/submit, approve, reject, obsolete.
- GET /recipe-versions/{id}/compare/?other=.
- GET /products/{id}/eligible-recipe-versions/?date=.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- Versiones aprobadas son inmutables; cambios crean nueva versión.
- Solo borrador se edita; en revisión queda bloqueado salvo devolución.
- Cantidades positivas, unidades convertibles y material activo.
- Tolerancia inferior <= objetivo <= superior.
- Suma y rendimiento se validan según recipe_type configurable.
- Aprobador no puede aprobar su propio cambio si política de doble control está activa.
- Fecha de vigencia no se solapa con otra versión aprobada equivalente.

## Permisos y auditoría

- recipes.view, create, edit_draft, submit, approve, obsolete y compare.
- Formulador no aprueba salvo política explícita.
- Operador solo consulta versión asociada a su orden.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Máquina de estados completa y transiciones inválidas.
- Inmutabilidad de aprobadas.
- Cálculos con Decimal, conversiones y redondeo.
- Conflictos de vigencia.
- Separación de funciones creador/aprobador.
- Comparador de versiones y auditoría.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Crear receta de 1.000 kg, enviarla, rechazarla, corregirla y aprobarla.
- Clonar versión, cambiar componente y visualizar diferencias.
- Intentar editar versión aprobada.
- Consultar versión elegible por fecha.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- Optimización matemática de fórmulas.
- Costeo y precios.
- Descarga automática al PLC, prevista más adelante.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Aprobar tipos de receta, estados y política de aprobación.
2. **Sesión 2:** Implementar receta, versión y componentes.
3. **Sesión 3:** Implementar parámetros, tolerancias y validaciones.
4. **Sesión 4:** Implementar flujo de aprobación y comparador.
5. **Sesión 5:** Construir UI, permisos y pruebas de precisión.
6. **Sesión 6:** Demostración completa y aceptación.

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

---

## Ampliación del 2026-12-22 (aprobada para iniciar el Sprint 05)

Esta sección amplía el contrato anterior sin reemplazarlo: todo lo escrito arriba sigue vigente. Donde una regla de arriba se precisa, se indica el texto vigente y el propuesto. Nada de esta ampliación se implementa hasta que Juan y Codex la aprueben.

**Decisión arquitectónica (2026-12-22).** El Sprint 05 sigue siendo Recetas, formulaciones y versionamiento. El Sprint 06 incluye órdenes de producción, creación manual, consecutivos configurables e importación manual por perfiles TXT, CSV, JSON y XML. El Sprint 15 queda para conectores ERP automáticos (API, SFTP, carpetas vigiladas) y operación programada. Una orden debe poder referenciar una versión inmutable de receta, por eso este contrato se define primero.

**Origen.** Dos archivos reales de un ERP de un cliente piloto (cabeceras de órdenes `AORD` y sus componentes `AMAT`) se analizaron solo por su estructura. El análisis está en `docs/design/SPRINT-06-IMPORTACION-ERP.md`. Los archivos reales no se guardan en Git.

### A0. Decisiones de la revisión arquitectónica (2026-12-22, commit `5360065`)

Aprobado con cambios. Estas decisiones prevalecen sobre cualquier texto de esta ampliación que diga otra cosa:

1. `RecipeComponent` no tiene atributos externos ni de origen. Los atributos externos pertenecen solo a los componentes de la orden del Sprint 06.
2. El Sprint 05 soporta únicamente cantidades proporcionales para una cantidad base. El porcentaje de cada línea se calcula solo para mostrarlo. Las cantidades fijas se aplazan hasta que exista el reparto en bachadas.
3. Las diferencias de redondeo no se envían automáticamente a ninguna línea. Una versión puede marcar una línea de balance opcional y explícita; sin ella, un residuo fuera de tolerancia bloquea el escalado.
4. Cada línea tiene `tolerance_mode` (`percentage` o `absolute`) con límite inferior y superior.
5. El hash de contenido tiene un contenido canónico definido exactamente en A5.1.
6. P6, P10 y P11 quedan decididas (A6).
7. El rendimiento esperado no altera automáticamente la suma de componentes.
8. Una versión aprobada permanece inmutable; obsoletarla solo cambia su estado mediante una transición controlada y auditada.

Revisión final (2026-12-22, commit `add456d`), sin bloqueantes:

9. La vigencia (`effective_from`, `effective_to`) se excluye del `content_hash`: es información de elegibilidad y control, no contenido productivo. Sigue siendo inmutable después de aprobarse.
10. `RecipeOutput`, grupos de sustitución y políticas de sustitutos y coproductos salen del modelo implementable del Sprint 05 (P2 y P3) y quedan solo en el backlog (A7).
11. Todas las decisiones de A6 quedan cerradas antes de implementar.

### A1. Lo que revelan AORD/AMAT para las recetas

Los archivos muestran órdenes con su lista de componentes, no recetas. De ellos solo se toman requisitos de forma; ninguna línea de AMAT se convierte en receta maestra.

| # | Necesidad | Evidencia en los archivos | Implicación para el Sprint 05 |
| --- | --- | --- | --- |
| 1 | Cabecera y componentes | AORD trae producto y cantidad; AMAT, de 11 a 32 componentes por orden | `Recipe` → `RecipeVersion` con cantidad base → `RecipeComponent` |
| 2 | Versiones inmutables publicadas | Dos órdenes del mismo producto traen 24 y 25 componentes distintos | Cambiar una fórmula crea otra versión; la aprobada no se edita, tampoco en PostgreSQL |
| 3 | Cantidades y unidades | Cantidades con 3 decimales, de 0,400 a 18.291 kg; unidad en cada línea | `Decimal` con precisión por unidad; unidad por línea, convertible con el Sprint 03 |
| 4 | Escalado | La misma fórmula aparece con cantidades de 4.000 a 52.000 kg | Una versión se define para una cantidad base y se escala a la cantidad pedida |
| 5 | Material repetido | En 6 órdenes la misma posición y el mismo material se repiten con lotes distintos | Una línea se identifica por su número de línea, no por el material; la repetición se permite según política |
| 6 | Receta maestra frente a componentes planificados | AMAT es por orden y no indica de qué receta salió | Dos conceptos separados: la receta (Sprint 05) y los componentes planificados de la orden (Sprint 06) |
| 7 | Snapshot en la orden | La lista por orden puede diferir de otra del mismo producto | La versión expone un contrato estable y un hash para que la orden copie y compare |
| 8 | No inventar campos | Siete campos sin significado demostrado | La receta no tiene campos para ellos ni atributos externos; los datos externos viven solo en la orden del Sprint 06 |
| 9 | No inventar fechas | Ningún campo es una fecha | La vigencia de la receta es interna; `received_at` e `imported_at` serán metadatos internos del Sprint 06, no fechas del ERP |

Observación, no regla: en las 26 órdenes los componentes suman exactamente la cantidad de la orden, sin merma visible. Es compatible con fórmulas al 100 %, pero no prueba cómo formula este cliente ni otros; por eso mermas, porcentajes y cantidades fijas quedan como preguntas.

### A2. Cambios propuestos por sección

Se agregan (sin quitar nada de arriba):

- **Mandato:** no implementar órdenes ni importadores; el análisis de AORD/AMAT es entrada de diseño del Sprint 06.
- **Objetivo:** dejar un contrato estable que las órdenes del Sprint 06 puedan referenciar y copiar.
- **Dependencias:** materiales, productos, unidades y conversiones del Sprint 03; todas las decisiones de A6 cerradas en la Sesión 1, antes de implementar.
- **Historias:**
  - Como formulador, repito un material en varias líneas cuando la política lo permite y las líneas se distinguen.
  - Como planificador, escalo una versión aprobada a la cantidad que necesito y veo el resultado exacto.
  - Como auditor, identifico la especificación usada por su número y su hash de contenido.
- **Pantallas:** tipos de receta con su política; cantidad base, número de línea, fase, tolerancias con su modo y línea de balance en el editor; porcentaje de cada línea calculado y solo de lectura; vista de escalado (cantidad pedida, factor, líneas, suma, residuo de redondeo y bloqueo si está fuera de tolerancia); hash visible en la versión aprobada; comparador por línea y por material.
- **API:** `/api/v1/recipe-types/` CRUD; `GET /recipe-versions/{id}/` con `content_hash`; `GET /recipe-versions/{id}/scale/?quantity=&uom=`.
- **Reglas:**
  - Una línea se identifica por (versión, número de línea), nunca por el material.
  - Material repetido solo si la política del tipo de receta lo permite y las líneas se distinguen; dos líneas idénticas se rechazan siempre.
  - La inmutabilidad de una versión aprobada también la garantiza PostgreSQL.
  - Solo cantidades proporcionales para la cantidad base; el porcentaje por línea es un valor calculado, no almacenado como dato de entrada.
  - El escalado es determinista, en el servidor, con `Decimal`. El residuo de redondeo se asigna solo a la línea de balance si la versión la tiene; sin ella, un residuo fuera de la tolerancia de suma bloquea el escalado con un error explícito (`rounding_residual_out_of_tolerance`).
  - El rendimiento esperado es informativo: no altera la cantidad base, las líneas ni la regla de suma.
  - El hash de contenido se calcula al aprobar sobre el contenido canónico de A5.1 y no cambia.
  - Una versión aprobada es inmutable; obsoletarla solo cambia su estado mediante la transición `approved → obsolete`, con permiso, motivo y auditoría. El trigger de PostgreSQL permite únicamente ese cambio de estado y sus campos de control.
  - Ninguna importación crea ni modifica recetas; los componentes recibidos de un ERP pertenecen a la orden (Sprint 06).
  - La receta no guarda lotes, órdenes ni fechas externas.
- **Permisos:** `recipes.manage_types`.
- **Pruebas:** inmutabilidad también directamente en la base; escalado proporcional; residuo asignado a la línea de balance; bloqueo por residuo fuera de tolerancia sin línea de balance; tolerancias porcentuales y absolutas; hash idéntico con el mismo contenido canónico y distinto ante cualquier cambio productivo; obsolescencia como única modificación permitida a una aprobada; materiales repetidos permitidos y rechazados según política; hash estable; aislamiento por empresa.
- **Demostración:** escalar la receta de 1.000 kg a 4.000 kg y comprobar líneas, suma y redondeo; escalar a una cantidad que deje residuo con y sin línea de balance; incluir un material en dos líneas distinguidas y comprobar que dos líneas idénticas se rechazan; intentar editar la versión aprobada directamente en la base.
- **Fuera de alcance:** órdenes, consecutivos e importación por perfiles (Sprint 06); conectores ERP automáticos (Sprint 15); lotes de insumos y consumos.
- **Criterio de terminado:** documentar el contrato de snapshot para el Sprint 06.

Se precisan:

| Sección | Texto vigente | Texto propuesto |
| --- | --- | --- |
| Reglas de negocio | Suma y rendimiento se validan según recipe_type configurable. | Suma y rendimiento se validan según la política del tipo de receta (`RecipeType`), copiada en la versión al aprobarla. |
| Trabajo por sesión, Sesión 1 | Aprobar tipos de receta, estados y política de aprobación. | Responder las preguntas de A6 y aprobar tipos de receta, estados y política de aprobación. |
| Trabajo por sesión, Sesión 2 | Implementar receta, versión y componentes. | Implementar tipo de receta, receta, versión y componentes con su integridad en PostgreSQL. |
| Trabajo por sesión, Sesión 3 | Implementar parámetros, tolerancias y validaciones. | Implementar parámetros, tolerancias, escalado y validaciones. |
| Trabajo por sesión, Sesión 4 | Implementar flujo de aprobación y comparador. | Implementar flujo de aprobación, hash de contenido y comparador. |

### A3. Modelo ampliado

Se conserva el modelo mínimo de arriba y se precisan los campos. Lo marcado «según decisión» no se implementa hasta responder A6.

| Entidad | Campos | Reglas |
| --- | --- | --- |
| `RecipeType` (nueva) | empresa, código, nombre y política: regla y tolerancia de suma, materiales repetidos y merma según P4 | La versión guarda copia de la política al aprobarse |
| `Recipe` | empresa, código, producto, nombre, tipo de receta, activo | Código único por empresa; producto de la misma empresa; baja lógica |
| `RecipeVersion` | receta, número, estado (`draft`, `in_review`, `approved`, `rejected`, `obsolete`), cantidad base y unidad, rendimiento esperado (informativo, no altera la suma), vigencia (`effective_from`, `effective_to`; inmutable al aprobar, fuera del hash), copia de política, hash de contenido, creada, enviada y aprobada por | Número único por receta; solo `draft` se edita; `approved` inmutable por trigger en PostgreSQL salvo la transición controlada a `obsolete` |
| `RecipeComponent` | versión, número de línea, secuencia, fase, material, cantidad proporcional a la cantidad base, unidad, `tolerance_mode` (`percentage`/`absolute`), tolerancia inferior y superior, opcional, `is_balance` (línea de balance) | Línea única por versión; cantidad > 0; material activo de la misma empresa; tolerancias ≥ 0 y coherentes con su modo (porcentaje ≤ 100); como máximo una línea de balance por versión (índice único parcial); repetidos según política con restricción parcial |
| `ProcessParameter`, `ApprovalDecision`, adjuntos | sin cambios | |

**Receta maestra frente a componentes planificados.** La receta maestra es la especificación aprobada de un producto y se crea y aprueba en InduGestor. Los componentes planificados son la lista que lleva una orden concreta (Sprint 06): pueden salir de escalar una versión o venir de un ERP, se guardan como snapshot dentro de la orden y pueden diferir de la receta. Convertir una lista recibida en receta, si se quisiera, sería una acción manual con su propio flujo de aprobación.

### A4. Escalado y cantidades

Solo existe el modo proporcional: cada línea guarda su cantidad para la cantidad base de la versión. El porcentaje de cada línea (cantidad de la línea / cantidad base) se calcula para mostrarlo y no se guarda como dato de entrada. Las cantidades fijas se aplazan hasta que exista el reparto en bachadas.

Factor = cantidad pedida / cantidad base, ambas en la unidad de la versión. Cantidad de la línea = cantidad base de la línea × factor.

Ejemplo ficticio: versión de 1.000 kg con tres líneas de 600, 350 y 50 kg; escalada a 4.000 kg da 2.400, 1.400 y 200 kg.

- Propuesta: `Decimal` con 6 decimales internos; cada línea se redondea a la precisión de su unidad del Sprint 03.
- La conversión de unidades se hace antes de escalar y falla si no existe.
- **Residuo de redondeo:** diferencia entre la cantidad pedida y la suma de las líneas redondeadas.
  - Con línea de balance (`is_balance`, opcional, explícita, máximo una por versión): el residuo se suma o resta a esa línea. Si con ello la línea queda ≤ 0 o fuera de su tolerancia, el escalado se bloquea.
  - Sin línea de balance: si el residuo está dentro de la tolerancia de suma de la política, el resultado se entrega con el residuo informado; si está fuera, el escalado se bloquea con `rounding_residual_out_of_tolerance`.
  - Nunca se asigna el residuo a otra línea de forma automática.
- **Tolerancias por línea:** `tolerance_mode` = `percentage` (límites como porcentaje de la cantidad de la línea; escalan con ella) o `absolute` (límites en la unidad de la línea; no escalan). Límite inferior y superior independientes, ambos ≥ 0.
- **Rendimiento esperado:** es informativo. No altera la cantidad base, las líneas ni la regla de suma.
- Escalar no modifica la versión: devuelve un resultado calculado.

### A5. Contrato de snapshot para el Sprint 06

- Identificador y número de la versión, y su hash de contenido (A5.1).
- Por línea: número de línea, material (id y código), cantidad escalada, unidad, tolerancias con su modo, fase, opcional y si es la línea de balance.
- La orden guardará además sus componentes planificados (escalados o recibidos del ERP), con los atributos externos que correspondan. Si difieren de la versión, la diferencia se calcula comparando ambos snapshots por línea y material. Qué hacer con la diferencia se decide en el Sprint 06.

#### A5.1. Contenido canónico del hash

`content_hash` = SHA-256, en hexadecimal minúsculo, de un documento JSON canónico codificado en UTF-8: claves ordenadas, sin espacios, claves con valor nulo escritas como `null` (nunca omitidas), decimales como texto normalizado sin exponente con la escala fija de su campo, UUID en minúsculas y listas en el orden indicado. Se calcula al aprobar y se guarda; nunca se recalcula sobre otra versión del esquema sin cambiar `hash_schema`.

Incluye todos los datos productivos:

| Bloque | Contenido |
| --- | --- |
| Esquema | `hash_schema` (empieza en `1`) |
| Receta | código de la receta; producto (UUID y código); tipo de receta (código) |
| Política | copia completa de la política del tipo de receta guardada en la versión |
| Versión | cantidad base, unidad base (código), rendimiento esperado |
| Componentes | ordenados por número de línea: número de línea, secuencia, fase, material (UUID y código), cantidad, unidad (código), `tolerance_mode`, tolerancia inferior y superior, opcional e `is_balance` |
| Parámetros de proceso | ordenados por código: código, tipo de equipo (código o `null`), objetivo, mínimo, máximo, unidad (código) |
| Adjuntos vinculantes | solo los marcados como vinculantes, ordenados por su SHA-256: SHA-256 del archivo y tipo de documento |

Excluye: identificadores de la versión y de sus filas, número de versión, estado, actores (creó, envió, aprobó, obsoletó), fechas técnicas (`created_at`, `updated_at`, envío, aprobación, obsolescencia), vigencia (`effective_from`, `effective_to`), auditoría, adjuntos no vinculantes y el propio hash.

La vigencia se excluye porque es información de elegibilidad y control, no contenido productivo. Aun así es inmutable después de aprobar: cambiarla exige una versión nueva.

### A6. Preguntas con respuesta recomendada

Todas las decisiones de A6 quedan cerradas en la Sesión 1, antes de implementar. Las que afectan el modelo son P1, P4 a P7, P10 y P11; P2 y P3 quedan fuera del sprint y pasan al backlog (A7).

| # | Tema | Pregunta | Respuesta recomendada |
| --- | --- | --- | --- |
| P1 | Materiales repetidos | ¿Una versión puede tener el mismo material en varias líneas? ¿Solo con distinta fase o posición, o por otro dato? | Permitido por política del tipo de receta, distinguido por fase o número de línea; nunca dos líneas idénticas; sin atributos externos en la receta |
| P2 | Sustitutos | ¿Una línea puede tener materiales alternativos? ¿Con prioridad, con proporción propia, y quién decide el cambio en planta? | **Decidido:** fuera del Sprint 05; backlog (A7) |
| P3 | Coproductos | ¿Una receta produce más de un producto o subproducto? ¿Cómo se reparte la cantidad? | **Decidido:** fuera del Sprint 05; una sola salida (el producto de la receta); coproductos al backlog (A7) |
| P4 | Mermas | ¿La merma se declara por línea, por versión o como rendimiento esperado? ¿Se suma a la cantidad a pesar? | Rendimiento esperado por versión, informativo (no altera la suma); sin merma por línea |
| P5 | Porcentajes | ¿Se formula en porcentajes que suman 100 %, en cantidades para una base, o ambos según el tipo de receta? | Cantidades proporcionales para una base; porcentaje calculado solo para mostrar (alineado con la decisión 2) |
| P6 | Cantidades fijas | ¿Hay líneas que no escalan? ¿Por lote completo o por bachada? | **Decidido:** aplazadas hasta que exista el reparto en bachadas; el Sprint 05 solo admite cantidades proporcionales |
| P7 | Bachada | ¿La receta define el tamaño de bachada y la orden se reparte en bachadas, o solo cantidad total? | Cantidad base = una bachada nominal; el reparto es del Sprint 06–07 |
| P8 | Suma | ¿Los componentes deben sumar la cantidad base? ¿Con qué tolerancia y en qué tipos de receta? | Según el tipo; tolerancia 0 en mezclas |
| P9 | Escalado | ¿Hay cantidad mínima y máxima para escalar? ¿Múltiplos obligatorios? | Mínimo y máximo opcionales por versión; sin múltiplos |
| P10 | Redondeo | ¿A qué precisión se redondea cada unidad? ¿A qué línea va la diferencia? | **Decidido:** precisión de la unidad del Sprint 03; el residuo va solo a una línea de balance opcional y explícita; sin ella, un residuo fuera de tolerancia bloquea el escalado |
| P11 | Tolerancias | ¿Porcentuales, absolutas o ambas? ¿Simétricas? ¿Por línea o por material? | **Decidido:** por línea, `tolerance_mode` `percentage` o `absolute`, con límite inferior y superior independientes |
| P12 | Unidades | ¿Una línea puede estar en otra unidad que la versión? | Sí, si existe conversión en el Sprint 03 |
| P13 | Opcionales | ¿Qué significa una línea opcional en planta y quién la omite? | Se omite con motivo registrado en la ejecución (Sprint 07) |
| P14 | Doble control | ¿El aprobador puede ser quien creó la versión? ¿Se configura por empresa? | No por defecto; configurable por empresa |
| P15 | Vigencia | ¿Puede haber dos versiones aprobadas vigentes del mismo producto (por planta o línea)? | Una por receta y fecha; varias recetas del mismo producto permitidas |
| P16 | Diferencias con el ERP | Si una orden trae componentes distintos de la receta, ¿se avisa, se bloquea la liberación o manda el ERP? | Se decide en el Sprint 06; el Sprint 05 solo entrega el comparador |

### A7. Backlog (fuera del Sprint 05)

No forman parte del modelo implementable; se conservan para una decisión futura:

- **Sustitutos (P2):** materiales alternativos por línea con prioridad y equivalencia (propuesta inicial 1:1), con regla de quién decide el cambio en planta.
- **Coproductos y subproductos (P3):** `RecipeOutput` por versión (producto o material, cantidad, unidad, tipo `main`/`coproduct`/`byproduct`, una sola salida principal) y reparto de la cantidad.
- **Políticas** del tipo de receta para sustitutos y coproductos.
- **Cantidades fijas (P6):** cuando exista el reparto en bachadas.
