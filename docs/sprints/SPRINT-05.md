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

