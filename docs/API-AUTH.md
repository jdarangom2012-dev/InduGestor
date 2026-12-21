# API de acceso (`/api/v1/auth/`)

Autenticación por **sesión de Django** (cookie `sessionid`, HttpOnly) y **token CSRF** (cookie `csrftoken`, enviado en la cabecera `X-CSRFToken` en toda petición que no sea GET). Ver [ADR-0003](ADR/0003-autenticacion-sesion-csrf.md).

| Método | Ruta | Sesión | Descripción |
| --- | --- | --- | --- |
| GET | `csrf/` | No | Entrega la cookie `csrftoken`. Responde 204. |
| POST | `login/` | No | `{username, password}`. `username` acepta usuario o correo. 200 con el usuario; 400 `invalid_credentials`; 429 `locked`. |
| POST | `logout/` | Sí | Cierra y revoca la sesión. 204; 401 sin sesión (auditado). |
| POST | `refresh/` | Sí | Rota la clave de la sesión (`cycle_key`) sin cerrarla. 200 con el usuario. Sin tokens. |
| GET | `me/` | Sí | Usuario actual (igual que `/api/v1/me/`). 401 si no hay sesión. |
| POST | `password/change/` | Sí | `{current_password, new_password}`. Mantiene la sesión actual (con clave nueva) y revoca las demás. |
| POST | `password-reset/` | No | `{email}`. Siempre 202, exista o no el correo. Envía un enlace que vence en 2 horas. Ruta anterior `password/reset/` vigente. |
| POST | `password-reset/confirm/` | No | `{uid, token, new_password}`. Un solo uso; revoca todas las sesiones. 400 `invalid_token`. Ruta anterior `password/reset/confirm/` vigente. |
| POST | `invitation/accept/` | No | `{token, new_password}`. Activa una cuenta invitada (enlace de 72 h, un solo uso). |

Desde el Sprint 02 también existen `/api/v1/me/` (perfil y sesiones propias), `/api/v1/security/` (usuarios, roles, asignaciones y sesiones) y `/api/v1/audit/` (consulta y exportación). Están en `docs/openapi/openapi-v1.yaml`; el modelo de amenaza está en `docs/SECURITY.md`.

## Errores

Todos los errores usan el formato común de la API v1 (ver `docs/openapi/openapi-v1.yaml`):

```json
{"code": "invalid_credentials", "message": "Usuario o contraseña incorrectos.", "fields": {}, "correlation_id": "5d9cb93f940b48ed841a2ce27d66d830"}
```

| Código | HTTP | Cuándo |
| --- | --- | --- |
| `validation_error` | 400 | Datos faltantes o inválidos; detalle por campo en `fields` (incluida la política de contraseña). |
| `invalid_credentials` | 400 | Usuario o contraseña incorrectos. |
| `locked` | 429 | Bloqueo temporal por intentos fallidos. |
| `throttled` | 429 | Límite de solicitudes por IP. |
| `invalid_token` | 400 | Enlace de recuperación inválido, vencido o ya usado. |
| `not_authenticated` | 401 | Sin sesión (toda la API desde el Sprint 02), con `WWW-Authenticate: Session`. |
| `permission_denied` | 403 | Con sesión pero sin permiso en ese alcance. |
| `csrf_failed` | 403 | Falta el token CSRF o no es válido. |

## Usuario (`me/`, `login/`)

```json
{
  "id": "6f1c2a8e-3b0d-4c8e-9a51-2f7b9e1d4c30",
  "username": "operario1",
  "email": "operario1@empresa.com",
  "first_name": "Ana",
  "last_name": "Pérez",
  "display_name": "Ana Pérez",
  "initials": "AP",
  "roles": ["Operario"],
  "preferred_language": "es",
  "timezone": "America/Bogota",
  "status": "active",
  "is_staff": false,
  "is_superuser": false,
  "capabilities": {"manage_users": false, "manage_roles": false, "view_audit": false, "export_audit": false, "revoke_sessions": false, "view_organization": true, "view_catalog": true, "manage_units": false, "manage_categories": false, "manage_materials": false, "manage_products": false, "import_catalog": false, "export_catalog": false, "view_catalog_history": false},
  "must_change_password": false,
  "last_login": "2027-01-05T07:02:11-05:00"
}
```

## Reglas de seguridad

- Mensaje único «Usuario o contraseña incorrectos»: no revela si el usuario existe.
- Bloqueo temporal tras `AUTH_LOCKOUT_ATTEMPTS` (5) fallos durante `AUTH_LOCKOUT_MINUTES` (15), con un contador por cuenta: usuario y correo, con cualquier combinación de mayúsculas, comparten el mismo bloqueo. Si el identificador no existe, cuenta por identificador normalizado con la misma respuesta. Las claves de caché son HMAC. El login correcto y restablecer la contraseña lo limpian.
- Límite adicional por IP: 20 intentos de login y 5 solicitudes de recuperación por minuto.
- Política de contraseña: mínimo 12 caracteres, no solo números, no común, no parecida a los datos del usuario.
- `must_change_password`: el frontend obliga a cambiarla antes de usar la aplicación (útil para claves temporales).
- La sesión dura 10 horas y se renueva con la actividad (`SESSION_COOKIE_AGE`).
- `id` es el `public_id` (UUID); el PK entero nunca se expone. `capabilities` solo sirve para mostrar u ocultar menús: cada endpoint vuelve a validar.
- Estado del usuario: `invited`, `active` o `blocked` (bloqueo administrativo con motivo, fecha y actor; revoca sus sesiones). Es distinto del bloqueo temporal por intentos.
- Cada sesión se registra por el HMAC de su clave (nunca la clave), con IP y navegador. Una sesión revocada se rechaza en la siguiente solicitud.
- Auditoría inmutable (`apps.audit.AuditEvent`) con resultado (`success`, `denied`, `failure`), correlación y redacción de datos sensibles. Se consulta en Seguridad › Auditoría.

## Roles base (Sprint 00 y 01)

Se crean con la migración `accounts.0002_roles` como grupos de Django: **Administrador**, **Supervisor**, **Operario** y **Calidad**. Desde el Sprint 02 cada grupo tiene un rol (`apps.security.Role`) y solo otorga permisos mediante **asignaciones con alcance** (ver abajo). Desde el Sprint 01 existen además **Administrador corporativo** y **Administrador de planta** (migración `organization.0003_roles`); los grupos anteriores reciben permiso de consulta de la estructura.

## Alcance organizacional (Sprint 02: asignaciones de rol)

- `OrganizationAccess` se reemplazó por `RoleAssignment` (usuario, rol, empresa o planta, vigencia, estado). La migración convierte cada acceso en una asignación por cada rol del usuario (un acceso sin rol se conserva con el rol sin permisos «Acceso sin rol (Sprint 01)») y es reversible.
- Solo cuentan las asignaciones vigentes (activas, dentro de su vigencia, rol activo y usuario activo). Pertenecer a un grupo o tener un permiso individual no otorga nada.
- Alcance empresa: los permisos del rol en toda la empresa. Alcance planta: en esa planta (y consulta de su sede y empresa). `manage_company`, `manage_roles` y `export_audit` solo valen con alcance empresa; `add_company` solo el superusuario.
- Nadie se asigna roles a sí mismo ni asigna un rol cuyos permisos no tiene en ese alcance.
- Cambiar el rol de una asignación (`POST /security/assignments/{id}/change-role/`) exige `manage_users` con alcance de toda la empresa. Retira la anterior, que queda como historial, y crea otra con el mismo alcance y vencimiento, en una transacción. Un administrador de planta puede asignar y retirar en su planta, pero no usar esta acción.
- La autoridad se valida al crear, modificar o retirar: el administrador debe estar activo y vigente. La vigencia otorgada no se limita a la suya, y una asignación bien autorizada sigue vigente aunque él venza después (`created_by` y la auditoría registran la decisión).
- Fuera de alcance: **404** (no se revela si existe). Visible pero sin permiso: **403**, y el intento queda auditado como `organization.denied`.
- Toda la API (incluido `auth/`) responde **401** `not_authenticated` sin sesión, con `WWW-Authenticate: Session`.
- La empresa y planta activas (`me/context/`) son una preferencia de interfaz, no un permiso: cada consulta se valida igual contra el alcance.

## Catálogos (Sprint 03)

- Permisos (`catalog.*`): `view_catalog`, `manage_units`, `manage_categories`, `manage_materials`, `manage_products`, `import_catalog`, `export_catalog` y `view_history`. Se otorgan solo mediante `RoleAssignment`; los de gestión, importación y exportación exigen alcance de empresa. Las unidades son globales: las administra el superusuario o quien tenga `manage_units` con alcance de empresa.
- Una asignación de planta consulta el catálogo de su empresa (solo registros activos) y no lo modifica.
- Mismas reglas que el resto de la API: fuera de alcance 404, visible sin permiso 403 auditado como `catalog.denied`, errores con `code`, `message`, `fields` y `correlation_id`.

## Recursos industriales (Sprint 04)

- Permisos (`assets.*`): `view_resources`, `manage_equipment_types`, `manage_equipment`, `manage_devices`, `manage_signals`, `validate_configuration`, `publish_configuration`, `view_configuration_history` y `view_diagnostics`. Se otorgan solo mediante `RoleAssignment`. `manage_equipment_types` exige alcance de empresa; los demás se evalúan sobre la planta.
- `DELETE /assets/equipment-types/{id}/` borra solo un tipo que nunca se usó, junto con sus capacidades sin valores, en una sola transacción. Con equipos, valores, historial de equipos o versiones publicadas responde 409 `has_dependents` y se debe desactivar.
- Un recurso fuera del alcance responde 404. Una referencia ajena dentro del cuerpo responde 400 con un mensaje neutral. Lo visible sin permiso responde 403, auditado como `assets.denied`.
- `effective_writable` siempre es `false` y no se acepta en el cuerpo. La referencia de perfil de un dispositivo nunca se devuelve completa.

## Primer usuario

```bash
cd backend
python manage.py migrate
python manage.py createsuperuser   # usuario, correo y contraseña
```

Luego, en Seguridad › Usuarios se invita a los administradores con su asignación (empresa o planta); cada uno define su contraseña con el enlace del correo. La administración de Django muestra roles, asignaciones y sesiones en solo lectura.
