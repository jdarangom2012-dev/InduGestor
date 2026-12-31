# Seguridad de InduGestor MES

Modelo de amenaza y controles de identidad, autorización, sesiones y auditoría (Sprint 02).
Complementa [ADR-0003](ADR/0003-autenticacion-sesion-csrf.md) y [API-AUTH.md](API-AUTH.md).

## Activos

- Cuentas y credenciales de usuarios (contraseñas, enlaces de recuperación e invitación).
- Sesiones activas (cookie `sessionid`).
- Asignaciones de rol: definen qué puede hacer cada usuario y dónde (empresa o planta).
- Datos operativos de cada empresa (aislados entre empresas).
- Registro de auditoría (evidencia de quién hizo qué).

## Actores

| Actor | Confianza | Ejemplos |
| --- | --- | --- |
| Anónimo | Ninguna | Cualquiera con acceso a la URL |
| Usuario sin privilegios | Baja | Operario, supervisor, calidad |
| Administrador de planta | Alta, limitada a su alcance (planta o empresa) | Entra a todos los módulos; no crea empresas ni sedes |
| Administrador corporativo | Alta, limitada a su empresa | Gestiona usuarios, roles y auditoría |
| Auditor | Lectura de auditoría | Consulta y exporta eventos |
| Superusuario | Total | Crea empresas y sedes; único que asigna el rol Administrador de planta; único que cambia permisos de roles del sistema |

## Amenazas y mitigaciones

| # | Amenaza | Mitigación | Prueba |
| --- | --- | --- | --- |
| T1 | Robo de sesión por XSS | Cookie `sessionid` HttpOnly; sin tokens en React ni en `localStorage`. | ADR-0003 |
| T2 | CSRF | `csrftoken` + cabecera `X-CSRFToken` en toda escritura; `csrf_protect` también en rutas anónimas. | `test_auth` |
| T3 | Fijación de sesión | Django rota la clave al iniciar sesión; `POST /auth/refresh/` rota con `cycle_key()`. | `test_sessions` |
| T4 | Sesión robada que sigue viva | Revocación por el propio usuario o por un administrador con motivo; el middleware la rechaza en la siguiente solicitud. Bloquear a un usuario revoca todas sus sesiones en la misma transacción. Cambiar o restablecer la contraseña revoca las demás. | `test_sessions` |
| T5 | Fuga de claves de sesión desde la base | Solo se guarda el HMAC-SHA256 de la clave (`salted_hmac`), nunca la clave. | `test_sessions` |
| T6 | Fuerza bruta de contraseña | Bloqueo temporal tras 5 fallos (15 min) con **un contador canónico por cuenta** (ligado a `public_id`): usuario, correo y sus mayúsculas comparten el mismo bloqueo, así que alternarlos no multiplica los intentos. Identificadores inexistentes: contador por identificador normalizado. Claves de caché en HMAC (sin usuarios ni correos en claro). El login correcto y el restablecimiento de contraseña limpian el contador. Límite por IP adicional. Con varios procesos requiere Redis (`security.W001`). | `test_lockout`, `test_auth` |
| T7 | Enumeración de usuarios | Mensajes neutrales en login, recuperación (siempre 202) y enlaces inválidos (`invalid_token`). Una cuenta inexistente se bloquea igual que una real, con el mismo mensaje y el mismo trabajo de hash en cada intento. | `test_password_reset_v2`, `test_lockout` |
| T8 | Reutilización de enlaces | Recuperación: token de Django de un solo uso, 2 h. Invitación: firma con huella de estado y contraseña, 72 h, un solo uso. | `test_password_reset_v2`, `test_identity` |
| T9 | Escalamiento de privilegios | Un único servicio de autorización (`apps.security.authz`): nadie se asigna roles; el alcance asignado debe estar en el del administrador; los permisos del rol deben estar contenidos en los suyos en ese alcance; los permisos corporativos exigen alcance de empresa; solo el superusuario crea empresas y sedes, asigna el rol Administrador de planta y cambia permisos de roles del sistema. La autoridad se evalúa en el momento de la acción con las asignaciones vigentes del administrador (uno vencido o bloqueado no puede asignar); la vigencia otorgada no se limita a la suya y lo ya autorizado no desaparece cuando él vence. Todo en transacción con bloqueo de fila. | `test_authz`, `test_security_api`, `test_assignment_authority` |
| T10 | Permisos fuera de alcance | Los permisos salen solo de asignaciones vigentes; grupos directos y permisos individuales no otorgan nada. Vencidas, futuras, retiradas, de rol inactivo o de usuario no activo no otorgan nada. | `test_authz` |
| T11 | Acceso entre empresas | Toda consulta se filtra por alcance; fuera de alcance responde 404 sin revelar existencia. | `test_security_api`, `test_org_permissions` |
| T12 | Exposición de identificadores secuenciales | La API usa `public_id` (UUID) para usuarios, roles, asignaciones, sesiones y eventos; el PK entero no sale. | `test_identity` |
| T13 | Duplicados por mayúsculas | Unicidad de usuario y correo sin distinguir mayúsculas, garantizada por índices únicos y una intercalación que no distingue mayúsculas. | `test_identity` |
| T14 | Datos sensibles en la auditoría | Redacción central recursiva de claves sensibles (contraseñas, tokens, cookies, `Authorization`, claves de sesión, CSRF) y de valores con forma de credencial. | `test_audit_api` |
| T15 | Alteración de la auditoría | Modelo de solo inserción; la API no tiene rutas de escritura (405) y la administración es de solo lectura. | `test_audit_api` |
| T16 | Inyección de fórmulas en CSV | Las celdas que empiezan por `=`, `+`, `-`, `@`, tabulador o retorno se prefijan con `'`; todas las celdas van entre comillas. | `test_audit_api` |
| T17 | Exfiltración masiva por exportación | Exige `export_audit` con alcance de empresa, rango obligatorio de 31 días como máximo, tope de 10.000 filas (error, no corte silencioso), límite de 10 por minuto y registro de cada exportación. | `test_audit_api` |
| T18 | Acciones sin rastro | Éxito y rechazo auditados para acceso, contraseña, invitación, perfil, usuarios, bloqueos, roles, permisos, asignaciones, sesiones y consultas o exportaciones de auditoría, con `correlation_id`, IP y navegador. | `test_security_api`, `test_audit_api` |

### Administración desde Jazzmin

`RoleAssignment` se crea, ajusta o retira desde Jazzmin usando exactamente los servicios de
autorización y auditoría de la API. El superusuario puede operar cualquier alcance; el
administrador corporativo solo sus empresas y el administrador de planta solo sus plantas.
Jazzmin filtra empresas, plantas y usuarios disponibles, pero el backend vuelve a comprobar el
alcance, los permisos del rol, la prohibición de autoasignación y el escalamiento. Las
asignaciones no se borran: se retiran con motivo y se conservan como historial.

**Permisos de los roles.** En Seguridad › Roles, el superusuario marca o quita permisos a cualquier
rol, con motivo y auditoría. El cambio vale para todos los usuarios con ese rol. Lo que se quita
queda en `Role.withheld_permissions` y los comandos `seed_*_roles` no lo devuelven.

**Administrador de planta** (decisión del orquestador del 2026-12-28): `seed_plant_admin_roles` le
da todos los permisos del MES menos crear empresas y sedes (`organization.add_company` y
`add_site`), que es solo del superusuario. Ese rol solo lo asigna el superusuario. El alcance no
cambia. Asignado a una planta, administra lo de esa planta y consulta lo que es de la
empresa (recetas, catálogo, integraciones); asignado a la empresa completa, también lo administra.
Con la empresa completa también crea plantas. Como supera al Administrador corporativo en
integraciones, con ese alcance solo lo ajusta o retira el superusuario.
| T20 | Catálogo de otra empresa | Toda consulta del catálogo se filtra por `CatalogAccess` (asignaciones vigentes del Sprint 02); fuera de alcance responde 404; las llaves foráneas compuestas (empresa, id) impiden en PostgreSQL mezclar categorías, padres o códigos alternos de otra empresa. | `test_catalog_api`, `test_catalog_data` |
| T21 | Archivo de importación malicioso | Solo CSV UTF-8 (BOM opcional), máximo 5 MiB, 10.000 filas y líneas de 32 KiB; se rechazan binarios por firma, bytes nulos, caracteres de control y codificaciones distintas (413/415). El contenido se valida sin escribir en los maestros; la ejecución es atómica, idempotente, verifica el hash del archivo y rechaza si los datos cambiaron desde la validación. El archivo de errores y las exportaciones neutralizan fórmulas como T16. | `test_catalog_import` |
| T22 | Exfiltración del catálogo | La exportación exige `export_catalog` con alcance de empresa, tope de 10.000 filas (error, no corte), 10 por minuto y registro `catalog.exported`; los rechazos quedan como `catalog.denied`. | `test_catalog_api` |
| T23 | Recursos de otra planta o empresa | Toda consulta se filtra por `AssetsAccess` (asignaciones vigentes); fuera de alcance responde 404 y una referencia ajena en el cuerpo, 400 neutral. Las llaves foráneas compuestas impiden en PostgreSQL cruzar planta, área, línea, tipo, equipo o dispositivo. | `test_assets_access`, `test_assets_integrity` |
| T24 | Direcciones de red o credenciales guardadas en la configuración | No existen campos para ellas; los campos desconocidos responden 400. Los textos libres rechazan IP, URL, NodeId, credenciales y PEM, y el snapshot se inspecciona otra vez antes de publicar. La referencia de perfil solo se escribe y se muestra redactada. | `test_assets_api`, `test_assets_devices_signals`, `test_assets_configuration` |
| T25 | Conexión o escritura a un PLC desde el MES | La aplicación no importa módulos de red y la validación es estática. `effective_writable` es siempre `false`; `writable_requested` solo registra la solicitud. | `test_assets_devices_signals` |
| T26 | Alteración de una configuración publicada | Las versiones son consecutivas e inmutables por disparador de la base, con SHA-256 del contenido; publicar se serializa por planta y queda auditado. | `test_assets_integrity`, `test_assets_configuration` |
| T27 | Pérdida de histórico al eliminar un tipo de equipo | Solo se borra con alcance de empresa y si nunca se usó. La API bloquea el tipo y responde 409 si tiene referencias; las llaves foráneas y dos disparadores de PostgreSQL impiden el borrado directo del tipo o de sus capacidades en uso. No hay cascada, todo ocurre en una transacción y cada registro borrado queda auditado. | `test_assets_type_delete` |
| T28 | Uso indebido de la conexión con el SQL Server de un cliente | Solo lectura comprobada en cada lectura; solo vistas autorizadas y nombres validados, sin SQL de usuarios; contraseña cifrada (AES-256-GCM), atada al servidor y al usuario y nunca mostrada; conexión cifrada, con límites de tiempo, filas y tamaño; errores traducidos sin datos ni credenciales. No se comprueba el certificado del servidor (ADR-0013). | `test_sqlserver` |
| T19 | Confiar en el cliente | Los botones se ocultan según `capabilities`, pero Django valida cada acción. | E2E `security.spec.ts` |

## Reglas operativas

- Producción con varios procesos: `REDIS_URL` obligatorio; `manage.py check --deploy` avisa si falta.
- Secretos (`DJANGO_SECRET_KEY`, contraseñas, credenciales de correo) solo en variables de entorno, nunca en Git.
- El primer usuario es un superusuario creado con `createsuperuser`; los demás se invitan desde Seguridad › Usuarios.
- `DEMO_USER_PASSWORD` y el seed de demostración nunca se usan en producción (el comando se niega).
- Los permisos de catálogo se otorgan con `seed_catalog_roles` (explícito e idempotente); ninguna migración modifica roles. `seed_catalog_demo` también se niega en producción.

## Riesgos aceptados

Ver la sección 9 de [SPRINT-02-ENTREGA.md](claude/SPRINT-02-ENTREGA.md).
