# Sprint 01: Modelo industrial y estructura organizacional

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Implementar el contexto organizacional multiempresa y multisede que delimita todos los datos, permisos y operaciones posteriores.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como administrador corporativo, creo empresas y sus sedes sin mezclar información.
- Como administrador de planta, configuro plantas, áreas, líneas y turnos.
- Como usuario, selecciono únicamente las plantas a las que tengo acceso.
- Como auditor, identifico la organización responsable de cualquier registro.

## Funcionalidad y pantallas

- Empresas: listado, búsqueda, creación, edición, activación y detalle.
- Sedes y plantas: navegación jerárquica y formulario con zona horaria.
- Áreas y líneas: árbol organizacional con orden configurable.
- Turnos: horarios, cruces de medianoche, descansos y vigencias.
- Selector global de contexto organizacional.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- Company: id UUID, code, legal_name, trade_name, tax_id, country, timezone, status, timestamps.
- Site: company_id, code, name, address, city, country, timezone, active.
- Plant: site_id, code, name, description, local_timezone, active.
- Area: plant_id, parent_id opcional, code, name, sort_order, active.
- ProductionLine: area_id, code, name, nominal_capacity, capacity_unit, active.
- Shift: plant_id, code, name, start_time, end_time, crosses_midnight, effective_from/to, active.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- /api/v1/companies/ CRUD y activar/desactivar.
- /api/v1/sites/, /plants/, /areas/, /lines/ CRUD filtrado por padre.
- /api/v1/shifts/ CRUD y consulta por fecha.
- GET /api/v1/organization/tree/?plant=: árbol completo optimizado.
- GET/PUT /api/v1/me/context/: contexto activo del usuario.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- Códigos únicos dentro de su padre y comparación sin distinguir mayúsculas.
- No se elimina físicamente una organización con datos asociados.
- Una línea pertenece a una sola área y planta.
- Zona horaria obligatoria por planta; hereda de sede solo como valor inicial.
- Turnos no pueden solaparse en la misma planta durante la misma vigencia.
- Cambiar contexto invalida cachés de consultas y queda auditado.

## Permisos y auditoría

- organization.view_company y equivalentes para lectura.
- organization.manage_company reservado a administrador corporativo.
- Administrador de planta solo modifica su planta y descendientes.
- Desactivar estructura requiere permiso específico y motivo.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Unicidad de códigos por ámbito.
- Aislamiento entre empresas y plantas.
- Turnos normales y que cruzan medianoche.
- Bloqueo de eliminación física y desactivación con motivo.
- Filtros y paginación de cada endpoint.
- Prueba E2E de creación completa Empresa > Sede > Planta > Área > Línea.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Crear dos empresas y demostrar aislamiento.
- Crear una planta con dos áreas, tres líneas y tres turnos.
- Cambiar contexto y comprobar actualización del dashboard.
- Intentar modificar otra empresa con usuario restringido y recibir 403.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- Equipos, materiales, recetas y órdenes.
- Sincronización corporativa entre servidores.
- Mapas geográficos.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Aprobar diccionario del dominio y diagrama organizacional.
2. **Sesión 2:** Implementar Company, Site y Plant con migraciones y API.
3. **Sesión 3:** Implementar Area, ProductionLine y árbol organizacional.
4. **Sesión 4:** Implementar Shift, validaciones horarias y contexto activo.
5. **Sesión 5:** Construir pantallas React, permisos y pruebas E2E.
6. **Sesión 6:** Cargar demostración, revisar aislamiento y aceptar sprint.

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

