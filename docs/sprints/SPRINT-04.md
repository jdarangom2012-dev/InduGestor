# Sprint 04: Recursos, equipos y configuración industrial

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Modelar recursos físicos y lógicos sin acoplar el MES a una marca o protocolo de PLC.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como ingeniero, registro equipos y sus capacidades dentro de una línea.
- Como administrador, relaciono un equipo con uno o varios dispositivos de adquisición.
- Como supervisor, conozco el estado administrativo de cada recurso.
- Como integrador, preparo parámetros sin exponer credenciales.

## Funcionalidad y pantallas

- Tipos de equipo y recursos.
- Equipos: árbol por planta/línea, ficha técnica y capacidades.
- Dispositivos edge: nombre lógico, protocolo previsto, ubicación y estado.
- Mapa de asociaciones equipo-dispositivo-tag lógico.
- Historial de configuración y diagnóstico no sensible.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- EquipmentType: code, name, capabilities schema.
- Equipment: plant, area, line opcional, parent, code, name, type, criticality, nominal_capacity, uom, status.
- DeviceDefinition: plant, edge_node_id, code, name, driver_type, connection_profile_ref, enabled.
- LogicalSignal: equipment, code, name, purpose, data_type, uom, writable_requested.
- EquipmentStateCatalog: normalized states and category.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- /api/v1/equipment-types/ y /equipment/ CRUD y árbol.
- /api/v1/device-definitions/ CRUD sin secretos.
- /api/v1/logical-signals/ CRUD y asociación.
- GET /api/v1/equipment/{id}/configuration-history/.
- POST /api/v1/device-definitions/{id}/validate-config/ valida forma, no conexión real.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- Credenciales se referencian por secret_ref; nunca se almacenan en campos visibles.
- Equipo puede anidarse, pero no crear ciclos.
- Capacidad y unidad deben ser compatibles.
- Señal lógica describe intención, no dirección PLC; la dirección pertenece a HMI Lite.
- Writable_requested no habilita escritura por sí solo.
- Cambios de configuración se versionan y requieren publicación.

## Permisos y auditoría

- assets.view, manage, publish_configuration y view_diagnostics.
- Solo ingeniería publica configuración industrial.
- Operadores consultan equipos de su contexto.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Detección de ciclos en jerarquía.
- Validación de capacidades y unidades.
- Serialización sin secretos.
- Versionado y publicación.
- Aislamiento por planta.
- Prueba del árbol con profundidad y volumen razonables.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Modelar línea con mezclador, transportador, tanque y empacadora.
- Asociar dispositivos lógicos sin direcciones reales.
- Publicar versión y mostrar historial.
- Intentar crear ciclo y mostrar validación.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- Conexión real, polling y direcciones PLC.
- Mantenimiento preventivo y repuestos.
- Gemelo digital 3D.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Aprobar taxonomía de equipos y estados.
2. **Sesión 2:** Implementar tipos, equipos y jerarquía.
3. **Sesión 3:** Implementar dispositivos y perfiles seguros.
4. **Sesión 4:** Implementar señales lógicas y asociaciones.
5. **Sesión 5:** Construir UI, versionado, permisos y pruebas.
6. **Sesión 6:** Demostración de configuración y aceptación.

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

