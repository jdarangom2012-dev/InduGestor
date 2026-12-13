# Sprint 02: Identidad, roles, permisos y auditoría

## Mandato para Claude

Implementar únicamente el alcance de este documento. No cambiar el logo, la arquitectura Django/React/PostgreSQL ni la frontera MES-HMI sin un ADR aprobado por el arquitecto y el orquestador. Si una regla es ambigua, registrar la pregunta; no inventar comportamiento productivo.

## Objetivo y resultado de negocio

Proteger la plataforma con autenticación, autorización por alcance organizacional y trazabilidad de acciones sensibles.

## Dependencias de entrada

- Sprints anteriores aceptados y migraciones aplicadas.
- Diseño visual y componentes compartidos vigentes.
- Contexto multiempresa y permisos respetados en todas las consultas aplicables.
- Datos de prueba sin información real de clientes ni direcciones PLC reales.

## Historias de usuario

- Como usuario, inicio y cierro sesión de forma segura.
- Como administrador, creo usuarios y les asigno roles por empresa o planta.
- Como usuario, recupero acceso mediante un flujo controlado.
- Como auditor, consulto quién realizó una acción, cuándo y desde qué contexto.

## Funcionalidad y pantallas

- Inicio de sesión con mensajes neutros y control de intentos.
- Recuperación y restablecimiento de contraseña.
- Usuarios: listado, invitación, edición, bloqueo y sesiones.
- Roles: matriz de permisos y alcance.
- Auditoría: filtros por actor, acción, entidad, planta, fecha y resultado.
- Mi perfil: nombre, idioma, zona horaria y cambio de contraseña.

Todas las pantallas deben incluir búsqueda cuando aplique, filtros persistentes en la URL, paginación del servidor, ordenamiento permitido, estados de carga/vacío/error/sin permiso y confirmación para acciones destructivas.

## Modelo de datos mínimo

- User UUID, username/email normalizado, names, status, preferred_language, last_login.
- Role: code, name, description, system_role, active.
- PermissionAssignment: user/role, permission code, scope_type, scope_id, validity.
- UserSession: session_id hash, user, created, last_seen, revoked.
- AuditEvent: actor, action, resource_type/id, organization context, outcome, ip, user_agent, correlation_id, changes redacted.

Reglas técnicas comunes: UUID como identificador público; timestamps UTC; created_by/updated_by cuando aplique; baja lógica para maestros; restricciones e índices en base de datos además de validación de API; Decimal para cantidades industriales.

## API requerida

- POST /api/v1/auth/login/, logout/, refresh/ y password-reset/.
- GET/PATCH /api/v1/me/.
- /api/v1/users/ CRUD, block, unblock, revoke-sessions.
- /api/v1/roles/ CRUD y PUT permissions.
- GET /api/v1/audit-events/ solo lectura y exportación controlada.

Convenciones: JSON; nombres estables; paginación; errores con code, message, fields y correlation_id; transacciones en operaciones compuestas; OpenAPI actualizado; no filtrar stack traces.

## Reglas de negocio

- Contraseñas nunca aparecen en logs, auditoría o respuestas.
- Mensajes de login no revelan si una cuenta existe.
- Permisos se evalúan en backend; ocultar botones no es seguridad.
- Asignaciones requieren alcance y no pueden exceder el alcance del administrador.
- Eventos de auditoría no se editan ni borran desde la aplicación.
- Acciones sensibles requieren motivo y revocan caché de autorización.

## Permisos y auditoría

- security.manage_users, manage_roles, view_audit, export_audit, revoke_sessions.
- Administrador corporativo asigna alcance corporativo; administrador de planta no puede escalar privilegios.
- Usuario solo edita campos no privilegiados de su perfil.

Toda creación, cambio de estado, importación, exportación y modificación sensible debe registrar actor, fecha, contexto organizacional, entidad, resultado y correlation_id.

## Pruebas obligatorias

- Login válido, inválido, bloqueado y límite de intentos.
- Restablecimiento con token expirado y de un solo uso.
- Matriz de autorización con casos 401, 403 y 200.
- Imposibilidad de escalamiento de privilegios.
- Auditoría redacta secretos y registra cambios antes/después permitidos.
- Revocación de sesiones activa.

Además: lint, type-check, pruebas unitarias y de API, build de React, ausencia de secretos y regresión de permisos. Ninguna prueba debe depender del orden de ejecución.

## Datos y demostración de aceptación

- Crear administrador de planta, supervisor y operador.
- Demostrar menús y datos distintos por rol.
- Bloquear usuario y revocar sesiones.
- Exportar auditoría autorizada e intentar acceso no autorizado.

Claude debe entregar comandos reproducibles, usuario de demostración, evidencia de pruebas y pasos exactos de la demostración.

## Fuera de alcance

- SSO corporativo y Active Directory, previstos para integración posterior.
- Autenticación biométrica.
- Firma electrónica regulada.

No implementar elementos fuera de alcance “por conveniencia”. Registrar propuestas en backlog.

## Trabajo por sesión

1. **Sesión 1:** Aprobar modelo de amenaza y matriz inicial de permisos.
2. **Sesión 2:** Implementar usuario, login, sesiones y políticas de contraseña.
3. **Sesión 3:** Implementar roles, permisos y alcance organizacional.
4. **Sesión 4:** Implementar auditoría central y redacción de datos sensibles.
5. **Sesión 5:** Construir pantallas, pruebas de seguridad y documentación.
6. **Sesión 6:** Demostración de roles, revisión de amenazas y aceptación.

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

