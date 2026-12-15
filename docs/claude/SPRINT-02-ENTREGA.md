# Sprint 02: entrega de Claude

Identidad, roles, permisos con alcance, sesiones y auditoría.
Rama `claude/sprint-02-identidad-1797190984`, creada desde `main` con el merge `d2d8fb1` del Sprint 01. PR hacia `main` sin fusionar.

## 1. Resultado funcional

- **Usuarios:** `public_id` UUID inmutable (el PK entero se conserva y no se expone); nombres y apellidos normalizados; idioma (`es`, `en`); zona horaria IANA; estado `invited`, `active` o `blocked` separado del bloqueo temporal por intentos; fechas de invitación y activación; motivo, fecha y actor del bloqueo. Usuario y correo únicos sin distinguir mayúsculas, garantizado por PostgreSQL.
- **Roles:** capa `Role` sobre `Group` (código estable, nombre, descripción, rol del sistema, activo). Los permisos siguen siendo `Permission` de Django.
- **Asignaciones:** usuario, rol, alcance (empresa o planta), vigencia y estado. Reemplazan a `OrganizationAccess` (la migración convierte los accesos existentes). Integridad en la base y un único servicio de autorización transaccional que impide el escalamiento.
- **Sesiones:** registro por HMAC de la clave, IP, navegador y última actividad (máximo cada 60 s); revocación con fecha, actor y motivo; el middleware rechaza una sesión revocada en la siguiente solicitud. `POST /auth/refresh/` rota la clave con `cycle_key()`.
- **Auditoría:** UUID público, resultado (`success`, `denied`, `failure`), `correlation_id` en columna, cambios antes y después, contexto de empresa y planta, IP y navegador; redacción central recursiva; solo inserción. Consulta paginada con filtros y exportación CSV acotada y protegida.
- **Pantallas React:** Seguridad › Usuarios, Roles y permisos (con matriz), Asignaciones, Sesiones y Auditoría; Mi perfil (datos, contraseña y sesiones propias) y Activar cuenta. Menú según capacidades; Django valida cada acción.

## 2. Modelo de amenaza y mitigaciones

Detallado en [docs/SECURITY.md](../SECURITY.md) (T1–T19). Resumen:

| Amenaza | Mitigación principal |
| --- | --- |
| Robo o fijación de sesión | Cookie HttpOnly, CSRF, rotación en login y `refresh`, revocación inmediata, solo HMAC en base. |
| Fuerza bruta y enumeración | Bloqueo temporal con contador canónico por cuenta (usuario y correo comparten bloqueo), claves HMAC en caché, Redis en producción multiproceso, límites por IP, mensajes y trabajo de hash neutrales. |
| Enlaces reutilizados | Recuperación de un solo uso (2 h); invitación firmada de un solo uso (72 h). |
| Escalamiento de privilegios | Sin autoasignación; alcance y permisos del rol contenidos en los del administrador; permisos corporativos solo con alcance de empresa; transacción con bloqueo. |
| Fuga entre empresas | Filtro por alcance en cada consulta; 404 fuera de alcance. |
| Datos sensibles en auditoría | Redacción recursiva de claves y valores con forma de credencial. |
| Inyección CSV y exfiltración | Prefijo `'` en fórmulas, rango ≤ 31 días, ≤ 10.000 filas, permiso corporativo, límite por minuto y auditoría. |

## 3. Matriz rol–permiso–alcance

Permisos `organization.*` (Sprint 01) y `security.*` (Sprint 02) de los roles del sistema. «E» solo vale con asignación de alcance empresa; «P/E» vale con alcance planta o empresa.

| Permiso | Nivel | Adm. corporativo | Adm. de planta | Auditor | Administrador, Supervisor, Operario, Calidad |
| --- | --- | :-: | :-: | :-: | :-: |
| `view_company`, `view_site`, `view_plant`, `view_area`, `view_productionline`, `view_shift` | P/E | ✓ | ✓ | ✓ | ✓ |
| `manage_company` | E | ✓ | | | |
| `manage_plant` | P/E | ✓ | ✓ | | |
| `deactivate_structure` | P/E | ✓ | ✓ | | |
| `add_company` | Solo superusuario | | | | |
| `security.manage_users` | P/E | ✓ | ✓ | | |
| `security.manage_roles` | E | ✓ | | | |
| `security.view_audit` | P/E | ✓ | ✓ | ✓ | |
| `security.export_audit` | E | ✓ | | ✓ | |
| `security.revoke_sessions` | P/E | ✓ | ✓ | | |

Reglas de alcance:
- Alcance **empresa**: los permisos del rol en toda la empresa. Alcance **planta**: en esa planta, con consulta de su sede y empresa.
- Solo cuentan asignaciones activas, dentro de su vigencia, con rol activo y usuario activo. La pertenencia directa a grupos y los permisos individuales no otorgan nada.
- Un administrador gestiona a un usuario solo si cubre **todas** sus asignaciones activas; nunca a sí mismo ni a un superusuario.
- Solo el superusuario crea empresas y cambia los permisos de los roles del sistema.

## 4. Modelos y migraciones

| Migración | Contenido |
| --- | --- |
| `accounts.0003_user_identity` | `public_id` (nulo → relleno uuid4 → único), estado e identidad, normalización a minúsculas (se detiene si hay colisiones), usuarios inactivos pasan a `blocked` con motivo; índices únicos `Lower(username)` y `Lower(email)`; CHECK de estado, `is_active ⇔ active` y motivo de bloqueo. |
| `security.0001_initial` | `Role` (OneToOne a `Group`, PROTECT), `RoleAssignment` (alcance coherente, vigencia, estado, única activa por usuario-rol-alcance, FK compuesta planta-empresa), `UserSession` (HMAC único). Permisos `security.*`. |
| `security.0002_system_roles` | Rol para cada grupo existente, rol «Auditor», permisos de seguridad y conversión de **cada** `OrganizationAccess` en asignaciones: una por rol del usuario, vigente desde la fecha del acceso, con `created_by` = quien lo otorgó. Un acceso de un usuario sin grupo se conserva con el rol del sistema «Acceso sin rol (Sprint 01)», que no tiene permisos. La reversión reconstruye cada acceso con su usuario, empresa, planta, otorgante y fecha. |
| `organization.0005_remove_organizationaccess` | Elimina `OrganizationAccess` y su FK compuesta (reversible). |
| `audit.0003_audit_extension` | `public_id`, `outcome`, `correlation_id` (copiado de `details`), `changes`; índices y CHECK de resultado. |

Probado desde el estado de `main` con usuarios, grupos, accesos y eventos existentes, y sobre base vacía (`test_migrations_sprint02`): actualización (todos los accesos convertidos, con fecha y otorgante), reversión (los accesos vuelven idénticos) y nueva actualización sin pérdida. En la base local de desarrollo, la migración convirtió los 5 accesos del seed en 5 asignaciones.

## 5. Endpoints y pantallas

OpenAPI 0.3.0 en `docs/openapi/openapi-v1.yaml` (68 rutas); `test_openapi` falla si una ruta de `/api/v1/` queda sin documentar o si se documenta una que no existe. Toda la API responde 401 sin sesión.

| Grupo | Rutas |
| --- | --- |
| Acceso | `auth/login/`, `logout/`, `refresh/`, `password-reset/`, `password-reset/confirm/`, `invitation/accept/`, `password/change/` (y las rutas anteriores de recuperación) |
| Perfil | `GET/PATCH me/`, `me/sessions/`, `me/sessions/{id}/` (DELETE), `me/sessions/revoke-others/` |
| Usuarios | `security/users/` (lista, invitar), `{id}/` (GET, PATCH), `{id}/block/`, `unblock/`, `resend-invitation/`, `{id}/sessions/` (GET, POST revocar) |
| Roles | `security/roles/` (CRUD; cambio de permisos con motivo, transaccional), `security/permissions/` |
| Asignaciones | `security/assignments/` (lista, crear), `{id}/` (GET, PATCH vigencia), `{id}/revoke/` |
| Sesiones | `security/sessions/`, `{id}/revoke/` |
| Auditoría | `audit/events/`, `{id}/`, `export/` (CSV) |

Pantallas: `#/seguridad/usuarios`, `/roles` (listado y matriz), `/asignaciones`, `/sesiones`, `/auditoria`, `#/perfil`, `#/activar?token=`. Filtros, página, orden y detalle en la URL; paginación del servidor; estados de carga, vacío, error, 403 y sin conexión; diálogos con foco atrapado y Escape; acciones ocultas según `capabilities`.

## 6. Pruebas y resultados

| Suite | Resultado |
| --- | --- |
| Backend (pytest + PostgreSQL) | 294 pruebas, todas en verde (incluye 4 pruebas de asignaciones desde Jazzmin). |
| Frontend (Vitest) | 55 pruebas en verde; `typecheck` y `build` limpios. |
| E2E (Playwright, Chrome, sin reintentos) | 4 en verde: flujo de maestros del Sprint 01 y seguridad con los 3 perfiles. 0 conexiones de PostgreSQL abiertas al terminar. |
| Calidad | `ruff check`, `ruff format --check`, `manage.py check`, `makemigrations --check` limpios. |

Cobertura de las pruebas obligatorias:
- Migración desde `main` con datos y sobre base vacía; UUID sin cambiar el PK; unicidad sin mayúsculas concurrente.
- Un administrador de planta no escala a corporativo; nadie se asigna roles; vigencia vencida o futura y rol inactivo no otorgan nada.
- Bloquear revoca las sesiones; una sesión revocada se rechaza en la siguiente solicitud; la rotación mantiene la autenticación.
- Token de recuperación vencido, de un solo uso y con mensajes neutrales; redacción recursiva; CSV sin fórmulas.
- 401, 403, 404 y 200 por autenticación, permiso y alcance; aislamiento entre dos empresas.
- E2E de administrador corporativo, administrador de planta y usuario sin privilegios.

Hallazgo corregido gracias al E2E: con la API respondiendo 401 también en `/auth/me/`, el aviso de «sesión terminada» provocaba un bucle de verificaciones en la pantalla de inicio de sesión. El cliente ya no emite ese aviso para las rutas `/auth/` (prueba en `client.test.ts`). También se corrigió que el superusuario recibiera una lista de permisos vacía en `me/context/`.

CI: el trabajo E2E ahora ejecuta `seed_organization_demo` con una clave efímera (`E2E_DEMO_PASSWORD`) y corre ambos archivos E2E.

## 7. Demostración paso a paso

Preparación: `DEMO_USER_PASSWORD=<clave> python manage.py seed_organization_demo` y un superusuario.

1. Entrar como `corporativo.a`: aparece Administración › Seguridad. En Usuarios, **Invitar usuario** con rol Operario en Planta Norte. La consola de Django muestra el correo con el enlace `#/activar?token=…`.
2. Abrir el enlace en otra ventana, definir la contraseña: la cuenta queda activa. Volver a usarlo: el enlace se rechaza.
3. En Usuarios, **Bloquear** al usuario con motivo: sus sesiones se cierran y la siguiente solicitud de esa ventana vuelve al inicio de sesión.
4. En Roles y permisos › Matriz, ver los permisos de cada rol. Crear un rol propio y cambiar sus permisos: pide motivo.
5. En Asignaciones, cambiar la vigencia de una asignación a una fecha pasada: el usuario pierde el permiso en su siguiente solicitud.
6. Entrar como `planta.a`: en Asignaciones, intentar asignar «Supervisor» en «Demo Andina (toda la empresa)»: rechazado. No aparece «Exportar CSV».
7. Entrar como `consulta`: no aparece Seguridad; `#/seguridad/usuarios` muestra «Sin permiso». En Mi perfil, ver la sesión actual y cerrar las demás.
8. Como `corporativo.a`, en Auditoría, filtrar por «Usuario bloqueado» y exportar los últimos 7 días: el CSV llega y la exportación aparece como evento.
9. Como `corporativo.b`, buscar en Usuarios a la persona invitada en Demo Andina: no aparece (aislamiento).

## 8. Decisiones y supuestos

Reglas ambiguas publicadas el 2026-12-13 y **aprobadas por Juan como arquitecto el 2026-12-15**, con la condición de que la migración preserve íntegramente los accesos existentes y tenga pruebas de actualización y reversión (sección 4):

1. La asignación de rol reemplaza a `OrganizationAccess` como única fuente de alcance; la migración convierte cada acceso (una asignación por rol) y elimina la tabla.
2. Los permisos salen solo de asignaciones vigentes con rol activo; los grupos directos dejan de otorgar permisos. El superusuario conserva todo.
3. `manage_company`, `manage_roles` y `export_audit` exigen alcance de empresa; crear empresas es solo del superusuario.
4. Un administrador ve a los usuarios con alguna asignación en su alcance y solo los gestiona si cubre todas sus asignaciones. Toda invitación exige al menos una asignación.
5. El rol asignado no puede tener permisos que el administrador no tenga en ese alcance.
6. Un rol solo se edita si todas sus asignaciones están en el alcance de quien edita; los permisos de roles del sistema, solo el superusuario.
7. La auditoría se ve por alcance; los eventos sin contexto ni usuario, solo el superusuario.
8. Exportación: 31 días y 10.000 filas como máximo; si se superan, 400 (no se corta en silencio).
9. Invitación de 72 h con token propio; idioma `es` o `en`, pero la interfaz sigue en español.
10. En Mi perfil el usuario cambia nombre, idioma y zona horaria; el correo solo lo cambia un administrador.
11. Los nombres de usuario existentes pasan a minúsculas; si dos colisionan, la migración se detiene con un mensaje claro.

### Corrección de revisión: bloqueo por cuenta (2026-12-15)

Antes, el contador de intentos era por texto escrito: alternar entre usuario y correo (o cambiar mayúsculas del correo) permitía el doble de intentos. Ahora (`apps/accounts/lockout.py`):

1. Si el identificador corresponde a una cuenta (misma regla del backend: con `@` por correo, sin él por usuario, sin distinguir mayúsculas), todos sus intentos van a un contador canónico ligado a su `public_id`.
2. Usuario, correo y sus variantes de mayúsculas comparten ese bloqueo.
3. Si no existe, el contador es por identificador normalizado (`strip().lower()`), y la respuesta es idéntica: mismo código, mensaje y bloqueo.
4. Las claves en caché son `auth:fails:acct:<hmac>` o `auth:fails:id:<hmac>`, con HMAC-SHA256 estable (`salted_hmac` con `SECRET_KEY`): no contienen usuarios, correos ni `public_id`. Rotar `SECRET_KEY` reinicia los contadores (efecto aceptable: duran 15 min).
5. El login correcto y el restablecimiento de contraseña limpian el contador de la cuenta.
6. Mensajes y tiempos neutrales: antes del límite, cuenta real e inexistente hacen el mismo trabajo de hash; bloqueadas, ninguna lo hace.

Pruebas en `test_lockout.py` (10): fallos alternados entre usuario y correo alcanzan juntos el límite; tras el límite por usuario el correo sigue bloqueado y viceversa; las mayúsculas no crean contadores; dos usuarios no comparten contador; identificador inexistente con respuesta neutral; claves sin identificadores en claro; login correcto y restablecimiento limpian el bloqueo; mismo número de hashes exista o no la cuenta.

### Decisión: autoridad para asignar y vigencia (2026-12-15)

La vigencia de una asignación **no** se limita a la del administrador que la crea. El administrador actúa en nombre de la empresa o planta; no delega su asignación personal (un administrador temporal puede crear la asignación permanente de un operario). La autoridad se valida al crear, modificar o retirar la asignación:

- El administrador debe estar activo y tener una asignación vigente.
- Debe tener `security.manage_users` y cubrir el alcance solicitado.
- No puede otorgar permisos que él no tenga en ese alcance.
- No puede administrarse a sí mismo ni modificar superusuarios.

Una asignación bien autorizada sigue vigente aunque después venza o se retire el acceso de quien la creó. Para reconstruir la decisión se conservan `created_by`, `created_at`, el alcance y el evento de auditoría (actor, empresa, planta, correlación). Pruebas en `test_assignment_authority.py`: administrador temporal que crea asignaciones indefinidas o más largas que la suya; administrador vencido que no puede crear, modificar ni retirar; asignación que sobrevive al vencimiento del administrador; escalamiento y alcance superior bloqueados.

Otros supuestos:
- El rol «Auditor» se agregó como rol del sistema para cubrir la consulta y exportación de auditoría sin dar administración.
- Jazzmin permite crear, modificar la vigencia y retirar asignaciones de rol con el mismo servicio transaccional de autorización y auditoría de la API. El superusuario ve todo; los administradores corporativos y de planta solo sus alcances. Roles y sesiones permanecen en solo lectura. Grupos y permisos individuales ya no otorgan acceso.
- Una cuenta activa entra al dashboard aunque aún no tenga empresa o planta; ve un aviso explícito y no recibe datos organizacionales hasta tener una asignación.
- Las rutas de recuperación anteriores (`password/reset/…`) siguen vigentes por compatibilidad; los enlaces antiguos con PK entero se aceptan durante la transición.

## 9. Riesgos y deuda

- **Redis en producción:** sin `REDIS_URL`, el bloqueo por intentos y los límites no se comparten entre procesos. `check --deploy` avisa (`security.W001`), pero no impide arrancar.
- **Sesiones vencidas:** las filas de `UserSession` no se purgan todavía; crecerá la tabla. Falta una tarea programada (`clearsessions` + purga).
- **Cambio de comportamiento:** usuarios con grupo pero sin acceso del Sprint 01 pierden sus permisos (no tenían alcance). Hay que revisar la base real antes de migrar producción.
- **Base local compartida:** el contenedor `infra-backend-1` (código de `main`) usa la misma base de desarrollo, que ya quedó migrada al Sprint 02; ese contenedor fallará en pantallas de organización hasta fusionar.
- **Formatos de cambios:** los eventos de maestros guardan `[antes, después]` y los de seguridad `{before, after}`; la pantalla interpreta ambos. Unificar en un sprint posterior.
- **`mypy`** está en las dependencias de desarrollo pero no corre en CI.

## 10. Funcionalidades no implementadas

- Autenticación de dos factores, SSO u OAuth (fuera de alcance por decisión: solo sesión de Django).
- Traducción de la interfaz al inglés (solo se guarda la preferencia).
- Purga automática de sesiones y retención de auditoría.
- Asignación masiva o por importación de usuarios.
- Notificación al usuario cuando se revocan sus sesiones o se bloquea su cuenta.
