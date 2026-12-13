# API de acceso (`/api/v1/auth/`)

Autenticación por **sesión de Django** (cookie `sessionid`, HttpOnly) y **token CSRF** (cookie `csrftoken`, enviado en la cabecera `X-CSRFToken` en toda petición que no sea GET). Ver [ADR-0003](ADR/0003-autenticacion-sesion-csrf.md).

| Método | Ruta | Sesión | Descripción |
| --- | --- | --- | --- |
| GET | `csrf/` | No | Entrega la cookie `csrftoken`. Responde 204. |
| POST | `login/` | No | `{username, password}`. `username` acepta usuario o correo. 200 con el usuario; 400 `invalid_credentials`; 429 `locked`. |
| POST | `logout/` | Sí | Cierra la sesión. 204. |
| GET | `me/` | Sí | Usuario actual. 403 si no hay sesión. |
| POST | `password/change/` | Sí | `{current_password, new_password}`. Mantiene la sesión actual y cierra las demás. |
| POST | `password/reset/` | No | `{email}`. Siempre 202, exista o no el correo. Envía un enlace que vence en 2 horas. |
| POST | `password/reset/confirm/` | No | `{uid, token, new_password}`. El enlace solo sirve una vez. 400 `invalid_token`. |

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
| `not_authenticated` / `permission_denied` | 403 | Sin sesión o sin permiso. |
| `csrf_failed` | 403 | Falta el token CSRF o no es válido. |

## Usuario (`me/`, `login/`)

```json
{
  "id": 1,
  "username": "operario1",
  "email": "operario1@empresa.com",
  "display_name": "Ana Pérez",
  "initials": "AP",
  "roles": ["Operario"],
  "is_staff": false,
  "must_change_password": false,
  "last_login": "2027-01-05T07:02:11-05:00"
}
```

## Reglas de seguridad

- Mensaje único «Usuario o contraseña incorrectos»: no revela si el usuario existe.
- Bloqueo temporal tras `AUTH_LOCKOUT_ATTEMPTS` (5) fallos por usuario durante `AUTH_LOCKOUT_MINUTES` (15). Restablecer la contraseña lo levanta.
- Límite adicional por IP: 20 intentos de login y 5 solicitudes de recuperación por minuto.
- Política de contraseña: mínimo 12 caracteres, no solo números, no común, no parecida a los datos del usuario.
- `must_change_password`: el frontend obliga a cambiarla antes de usar la aplicación (útil para claves temporales).
- La sesión dura 10 horas y se renueva con la actividad (`SESSION_COOKIE_AGE`).
- Auditoría inmutable (`apps.audit.AuditEvent`) de: inicio de sesión, fallos, bloqueos, cierre, cambio y recuperación de contraseña. Se consulta en la administración y no se puede editar ni borrar.

## Roles base

Se crean con la migración `accounts.0002_roles` como grupos de Django: **Administrador**, **Supervisor**, **Operario** y **Calidad**. Se asignan en la administración (`/admin/`). Los permisos por planta llegan con el modelo organizacional (Sprint 01) y el alcance por planta (Sprint 02).

## Primer usuario

```bash
cd backend
python manage.py migrate
python manage.py createsuperuser   # usuario, correo y contraseña
```

Luego, en `/admin/` se crean los demás usuarios y se les asigna rol. Marca «debe cambiar la contraseña» al entregar una clave temporal.
