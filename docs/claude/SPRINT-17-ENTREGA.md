# Sprint 17: entrega de Claude

Endurecimiento, piloto y liberación. La rama es `claude/sprint-17`, creada desde `main` (`bb9e016`). Sigue `docs/sprints/SPRINT-17.md`, incluida la sección «Decisiones de producto» que Juan aprobó el 2026-12-28, y el nuevo [ADR-0012](../ADR/0012-instalacion-de-produccion-y-liberacion.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica y espera la autorización de Juan.
- El único cambio de arquitectura es el aprobado en la decisión 1 (ADR-0012): instalación de producción con Docker Compose, Caddy, Gunicorn y un contenedor programador. No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de ejecución. No se conecta ningún PLC ni simulador.
- No hay funciones nuevas de negocio. Lo nuevo es de liberación (versión, diagnóstico, respaldos, piloto) y una ayuda corta por módulo.
- Las pruebas de carga, soak, caos y el ensayo del piloto corrieron en una **pila de producción aparte** (`indugestor-s17`, puerto 18443) con datos sintéticos. La base `indugestor` de Juan no se tocó ni se migró.
- Datos ficticios en todo. Las contraseñas y secretos generados viven en el scratchpad, no en Git.
- La versión queda en **1.0.0-rc.1**. La 1.0.0 se marca solo después del go de Juan.

## 1. Resumen funcional

- **Instalación de producción (ADR-0012, `docs/DEPLOY.md`).**
  - `infra/compose.prod.yaml`: PostgreSQL 18.7, Redis 8.10, backend con Gunicorn, programador y Caddy 2.11 con HTTPS que sirve la interfaz compilada.
  - Imagen del backend en etapa `production`, usuario sin privilegios (10001), `collectstatic` y comprobación de salud.
  - `run_scheduler` reemplaza el cron: comandos de cada minuto (reportes, operación, integraciones), diarios (purga de edge, respaldo) y la restauración de prueba semanal. Si la base no responde, espera y reintenta sin caerse.
  - `infra/.env.prod.example` con todas las variables; `DEPLOY.md` con preparación del servidor, instalación, semillas, respaldos, actualización, retroceso, diagnóstico y ajuste.
- **Endurecimiento.**
  - Caddy: HSTS, CSP estricta sin CDN ni scripts en línea, `X-Frame-Options DENY`, Referrer-Policy, Permissions-Policy, COOP, sin cabecera `Server`, redirección 308 a HTTPS.
  - Django: cookies seguras, `SECURE_PROXY_SSL_HEADER`, `check --deploy` sin advertencias, errores 500 sin trazas ni rutas, registros en JSON a stdout.
  - Tema inicial movido a `public/theme-init.js` para que la CSP no necesite `unsafe-inline` en scripts.
  - CI: trabajo «Auditoría de dependencias» (pip-audit sobre los locks y `npm audit --audit-level=high`) y trabajo «Contenedores (producción)» que construye y levanta la pila, y comprueba cabeceras, salud, `check --deploy`, manifiesto y un respaldo.
- **Versión 1.0.0-rc.1.** `release_manifest` genera el `ReleaseManifest`: versiones, migraciones con huella, checksums de la interfaz compilada y compatibilidad (API v1, PostgreSQL 18, HMI Lite mínima). `GET /api/v1/meta/release/` y `GET /api/v1/meta/compatibility/`.
- **Versión y diagnóstico.** `GET /api/v1/operations/diagnostics/` redactado (versión, migraciones, configuración en sí/no, latidos, colas, nodos edge, últimos errores por código), descargable en JSON. Página «Versión y diagnóstico» con el último respaldo verificado; también aparece en «Operación».
- **Respaldos.** `backup_database` (`pg_dump` custom con SHA-256, retención 7 diarios y 4 semanales) y `verify_restore` (restaura en el servidor alterno y compara migraciones, tablas y conteos). Solo un respaldo con `RestoreTest` aprobado cuenta como verificado.
- **Piloto en el sistema.** 23 escenarios por rol, rondas por empresa, resultados idempotentes con evidencia, incidencias S1–S4 con línea de tiempo de solo inserción, problemas conocidos y actas de aceptación (go, no-go, aplazar) inmutables. El go se rechaza si queda un escenario sin aprobar o una incidencia S1/S2 abierta, en la API y en PostgreSQL.
- **Ayuda por módulo.** Botón «?» en el encabezado con una explicación corta del módulo abierto.

**Omitido a propósito:** el manual completo con gráficos, la tabla de agregados para 366 días y certificaciones externas (fuera de alcance aprobado).

## 2. Evidencia por prueba obligatoria

| Prueba del sprint | Evidencia |
| --- | --- |
| E2E de flujos críticos | Ensayo del piloto con 10 empresas (sección 6) sobre la pila de producción, por HTTPS y con sesión real. `backend/tests/test_release_pilot.py` (18 pruebas) y `frontend/src/pages/release/release.test.tsx` (6). |
| Carga, concurrencia, soak y límites | Sección 7: 50 usuarios 10 min y soak de 2 h con 25 usuarios. Límites: throttling de inicio de sesión (429 `throttled`) y bloqueo (429 `locked`) observados en el ensayo. |
| Seguridad | Autorización: `test_capabilities_by_role`, `test_scope_of_runs` (otra empresa 404), `test_diagnostics_errors_are_scoped`. Secretos: `test_diagnostics_has_no_secrets` y `scripts/check_secrets.py` (906 archivos, 0 hallazgos). Dependencias: pip-audit 0, npm audit del frontend y de la consola de HMI Lite 0 altas. Cabeceras y sesiones: trabajo de CI «Contenedores (producción)» y caos (sesión sobrevive al reinicio). |
| Backup/restauración y pérdida simulada | Respaldo `indugestor-manual-20261228T015315Z.dump` (1,18 MB) restaurado en un PostgreSQL alterno: 143 tablas, 601 filas, 17,6 s. El respaldo semanal del programador también se verificó. Pruebas: `test_backup_rules_in_postgres`, `test_prune_keeps_seven_daily_and_four_weekly`, `test_backup_without_dir_fails_cleanly`. |
| Actualización y forward-fix | Sección 8: v0.15 (`cedfd56`) con datos de demostración → rama actual. |
| Caos | Sección 9: base caída, red caída, reinicio, disco lleno. HMI Lite caído no se ejerció (ver riesgos). |

## 3. Decisiones e interpretaciones para revisar

1. **Permiso de diagnóstico.** El sprint lo llama `diagnostics.view`; en el código es `release.view_diagnostics` (los permisos de Django viven en un modelo) y la capacidad en `/auth/me/` es `view_system_diagnostics`.
2. **«Jefe de producción».** El sistema no tiene ese rol. Registran el piloto Supervisor, Calidad, Jefe de calidad, Analista de producción y Planificador, además del Administrador de planta. Solo el Administrador corporativo aprueba el go/no-go y gestiona problemas conocidos.
3. **Correo en producción.** Siempre SMTP; si falta la configuración, el diagnóstico muestra «Correo SMTP configurado: no».
4. **Escenarios pendientes.** El ensayo automatizado aprobó los 8 escenarios que se pueden comprobar sin una persona en planta. Los otros 15 (recetas, órdenes, ejecución, inventario, calidad, paros, edge e integraciones) quedan pendientes para el piloto real; por eso cada empresa firmó «aplazar» y el go fue rechazado, como debe ser.
5. **Actas duplicadas.** Al reanudar el ensayo tras un throttling, 7 empresas recibieron una segunda acta «aplazar». Las actas son inmutables, así que quedan en el historial; la vigente es la última.
6. **Retroceso.** Política de corrección hacia adelante. El retroceso es restaurar el respaldo previo a la actualización con `pg_restore` en una ventana de mantenimiento (`DEPLOY.md`).

## 4. Archivos, migraciones, endpoints y configuración

**Apps nuevas:** `backend/apps/release` (manifiesto, diagnóstico, respaldos) y `backend/apps/pilot` (escenarios, rondas, resultados, incidencias, problemas conocidos, actas).

**Migraciones:** `release/0001_initial`, `release/0002_integrity`, `pilot/0001_initial`, `pilot/0002_integrity`, `audit/0018_alter_auditevent_action`.

**Endpoints (15 rutas en `docs/openapi/openapi-v1.yaml`):**

- `GET meta/release/`, `GET meta/compatibility/`
- `GET operations/backups/`, `GET operations/diagnostics/`
- `GET pilot/scenarios/`, `GET|POST pilot/runs/`, `GET pilot/runs/{id}/`, `GET pilot/runs/{id}/results/`, `GET|POST pilot/runs/{id}/incidents/`, `GET|POST pilot/runs/{id}/acceptance/`
- `POST pilot/results/` (idempotente con `Idempotency-Key`)
- `GET pilot/incidents/{id}/`, `POST pilot/incidents/{id}/events/`
- `GET|POST pilot/known-issues/`, `PATCH pilot/known-issues/{id}/`

**Comandos:** `release_manifest`, `backup_database`, `verify_restore`, `run_scheduler`, `seed_release_roles`, `seed_pilot_scenarios`.

**Infraestructura:** `backend/Dockerfile` (etapa `production`), `backend/gunicorn.conf.py`, `infra/compose.prod.yaml`, `infra/.env.prod.example`, `infra/caddy/Dockerfile`, `infra/caddy/Caddyfile`, `.github/workflows/ci.yml` (dos trabajos nuevos).

**Frontend:** `pages/release/Version.tsx`, `pages/release/Pilot.tsx`, `api/release.ts`, `components/HelpButton.tsx`, `help/moduleHelp.ts`, `public/theme-init.js`, `scripts/build-manifest.mjs`; cambios en router, App, Sidebar, Header, Operations y AuthProvider.

**Dependencias:** gunicorn 27.0.1, cryptography 51.0.1, pytest 9.2.0.

**Documentación:** ADR-0012, `docs/DEPLOY.md`, esta entrega.

## 5. Integridad en PostgreSQL

- Resultados del piloto, eventos de incidencias, actas de aceptación, `RestoreTest` y manifiestos: disparadores que rechazan `UPDATE` y `DELETE` (`test_result_rows_are_append_only_in_postgres`).
- Acta «go»: un disparador la rechaza si la ronda tiene escenarios sin aprobar o incidencias S1/S2 abiertas, aunque se salte la API (`test_go_check_also_in_postgres`).
- `BackupRecord`: un respaldo verificado debe tener checksum y una restauración aprobada (`test_backup_rules_in_postgres`).
- Restricciones de unicidad por ronda y escenario, y por clave de idempotencia.

## 6. Ensayo del piloto: 10 empresas ficticias y matriz go/no-go

Cada empresa tiene una planta, la línea L-01, el turno T1 y usuarios corporativo, de planta, supervisor y uno para probar el bloqueo. El ensayo se hizo por HTTPS contra la pila de producción, registrando cada resultado con su evidencia en el propio sistema.

| Empresa | Segmento | Aprobados | Fallidos | Bloqueados | Pendientes | Incidencias S1/S2 abiertas | Acta | Intento de go |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Nutrimix Concentrados | Concentrados | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Sabores del Valle | Alimentos | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Bebidas Cumbre | Bebidas | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Lácteos La Pradera | Lácteos | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Hornos del Norte | Panificación | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Química Andes | Químicos | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Polímeros del Sur | Plásticos | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Jarabes San Telmo Demo | Farmacéutico | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Belleza Natural | Cosméticos | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |
| Pinturas Arcoíris | Pinturas | 8 | 0 | 0 | 15 | 0 | Aplazar | Rechazado (400) |

**Escenarios aprobados en el ensayo:** ACC-01 (alcance por planta; planta de otra empresa 404), ACC-02 (bloqueo tras 5 intentos y revocación de sesión), ORG-01, CAT-01, REP-01, REP-02 (auditoría sin eventos de otra empresa), OPS-01 (salud y último respaldo verificado), OPS-02.

**Pendientes para el piloto real:** AST-01, REC-01, REC-02, ORD-01, ORD-02, EXE-01, EXE-02, INV-01, QUA-01, QUA-02, QUA-03, DWN-01, DWN-02, EDG-01, INT-01.

**Incidencia del ensayo:** INC-0001 (S3, Farmacéutico, OPS-02): la bandeja de notificaciones respondió 401 porque el inicio de sesión del script fue limitado por el throttling mientras corría el soak. Se repitió, aprobó y la incidencia quedó resuelta con la explicación.

**Criterio de go (lo aplica el sistema):** los 23 escenarios aprobados en la ronda, ninguna incidencia S1 o S2 abierta y un plan de soporte escrito en el acta. Lo firma solo el Administrador corporativo.

**Recomendación:** **aplazar** hasta el piloto con usuarios reales en planta, que programa Juan. Técnicamente no hay bloqueantes abiertos.

### Plan de soporte (plantilla para el acta de go)

- **Responsables:** administrador del sistema (instalación, respaldos, actualizaciones), administrador de planta (usuarios y alcance), Claude (correcciones y versiones).
- **Canal y horario:** el que Juan defina para el piloto; incidencias registradas en «Piloto» con severidad S1–S4.
- **Tiempos objetivo:** S1 (planta detenida por el MES) atención inmediata; S2 (función crítica sin alternativa) el mismo turno; S3 al día hábil siguiente; S4 en la siguiente versión.
- **Antes de empezar:** respaldo verificado del día, `release_manifest` sin migraciones pendientes y diagnóstico descargado.
- **Durante:** revisar a diario «Operación» y «Versión y diagnóstico»; adjuntar el JSON de diagnóstico a cada incidencia S1/S2.
- **Salida:** si aparece una S1 sin corrección en el día, restaurar el respaldo previo según `DEPLOY.md` y registrar «no-go».

## 7. Rendimiento

**Carga (50 usuarios, 1 s de pausa, 10 min):** 21.233 peticiones, 35,3 por segundo, p50 310 ms, p95 2,14 s, p99 3,31 s, máximo 7,3 s. Cero errores 5xx o de conexión. Los 403 y 400 son esperados: el script pide a propósito rutas fuera del alcance de cada rol.

El p95 fue de unos 2 s parejo en todas las rutas, incluso `/health/`. Eso es cola de Gunicorn, no consultas lentas: con `GUNICORN_WORKERS=3` el backend usó hasta 4,8 CPU y la memoria quedó estable en unos 300 MB. Para 50 usuarios simultáneos conviene `GUNICORN_WORKERS = 2 × vCPU + 1` (tabla de ajuste en `DEPLOY.md`). La carga real de una planta es mucho menor.

**Soak (25 usuarios, 2 s de pausa, 2 h):** 75.523 peticiones, 10,5 por segundo, p50 200 ms, p95 1,39 s, p99 2,94 s, máximo 11,7 s. Cero errores 5xx o de conexión. La memoria del backend pasó de 234 MB al arrancar a 289 MB a la media hora y a 316 MB a las 2 h (máximo 333 MB); PostgreSQL terminó en 120 MB. El crecimiento después del calentamiento es lento y queda acotado porque Gunicorn recicla cada proceso tras unas 2.000 peticiones (`GUNICORN_MAX_REQUESTS`).

Un primer soak corrió 98 minutos antes de que el equipo se reiniciara. En ese tramo la memoria del backend se mantuvo entre 278 y 300 MB y la de PostgreSQL entre 127 y 178 MB, sin crecimiento sostenido. Tras el reinicio del equipo, toda la pila volvió sola y sana.

## 8. Actualización desde v0.15

1. Backend de `cedfd56` (v0.15) migrado en una base aparte con las semillas de demostración: 125 tablas, 823 filas.
2. Código de esta rama: 12 migraciones en 21 s.
3. Después: 143 tablas, 863 filas. Solo cambiaron `auth_permission`, `django_content_type` y `django_migrations`; ninguna fila de negocio cambió.
4. Semillas nuevas aplicadas, `makemigrations --check` sin cambios y manifiesto con 0 migraciones pendientes.

## 9. Caos

| Prueba | Resultado |
| --- | --- |
| Base de datos caída 60 s | `/health/` 200 (proceso vivo), `/ready/` 503 con `database: error`. La interfaz sigue cargando. La API responde JSON con `correlation_id` y sin trazas. El programador avisa en el registro y sigue vivo. Al volver la base, salud 200 en 2 s, sin reiniciar nada. |
| Red caída entre proxy y backend 30 s | La primera vez Caddy esperó más de 20 s. Agregué `dial_timeout 5s`: ahora responde 502 en 4,2 s. La interfaz estática sigue cargando. Al reconectar, salud 200 en 2 s. |
| Reinicio completo de la pila | Salud 200 en 11 s. La sesión abierta antes del reinicio sigue válida (`/auth/me/` 200) porque las sesiones viven en PostgreSQL. |
| Reinicio del equipo (no planeado) | El equipo se reinició durante el primer soak. Los cinco servicios volvieron solos y sanos (`restart: unless-stopped`). |
| Disco lleno (carpeta de respaldos de 512 KB) | `backup_database` falla con mensaje claro («No space left on device»), queda un `BackupRecord` en estado `failed` sin archivo y la aplicación sigue sana. |
| HMI Lite caído | No se ejerció: la pila no tiene nodos HMI Lite y no se conectan simuladores. El comportamiento de nodo desconectado ya está cubierto por el Sprint 14 y el tablero del Sprint 16 («Nodo edge desconectado»). |

## 10. Comandos y resultados

```powershell
cd backend; .venv\Scripts\python.exe -m ruff check .; .venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe manage.py check; .venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider     # suite completa: CI del PR 28 en verde (1 h 14 min)
cd frontend; npx tsc --noEmit -p .; npm run lint; npx vitest run     # 163 aprobadas
python scripts/check_secrets.py                                     # 906 archivos, sin secretos
uvx pip-audit==2.10.1 --no-deps --disable-pip -r backend/requirements.lock -r backend/requirements-dev.lock   # sin vulnerabilidades
```

En la pila de producción aparte: `check --deploy` («no issues, 2 silenced»), `release_manifest` («1.0.0-rc.1, 100 migraciones, 0 pendientes, interfaz sí»), `backup_database` y `verify_restore` como en la sección 2.

## 11. Riesgos, deuda y siguiente paso

- **Capacidad de Gunicorn.** Con 3 procesos, 50 usuarios simultáneos dan p95 de 2 s. Ajustar `GUNICORN_WORKERS` al servidor real.
- **Throttling compartido por IP.** Si muchos usuarios entran desde la misma IP (un NAT de planta), el límite de 20 inicios por minuto puede frenarlos. Se ajusta con `LOGIN_THROTTLE_RATE` (ya expuesta en `compose.prod.yaml`); revisar en el piloto.
- **502 sin cuerpo JSON** cuando el backend no está: la interfaz lo trata como error de conexión. Aceptable.
- **HMI Lite caído y disco de PostgreSQL lleno** no se ejercieron en esta pila.
- **Dependencias de desarrollo de HMI Lite** tienen hallazgos de npm audit fuera de la consola; no se tocaron (regla de no modificar HMI Lite). No van en la imagen de producción.
- **Certificado interno:** con `tls internal` el navegador pide confiar en la CA de Caddy; en planta conviene un certificado de la CA corporativa (`DEPLOY.md`).
- **Siguiente paso:** Juan programa el piloto real con usuarios en planta. Con el go firmado, se marca 1.0.0. El manual completo con gráficos queda en el backlog.

## 12. Revisión arquitectónica (Claude)

Ver el cuerpo del PR.

## 13. Guion de demostración

Pila `indugestor-s17` (https://localhost:18443) con las 10 empresas del ensayo. Usuarios ficticios `<código>.corp`, `.planta` y `.sup` (por ejemplo `pil-lac.corp`).

1. **Instalar en ambiente limpio.** Seguir `docs/DEPLOY.md`: `.env.prod`, `compose up`, `migrate`, semillas. Comprobar cabeceras con `curl -I` y `/ready/`.
2. **Versión y diagnóstico.** Como corporativo, abrir «Versión y diagnóstico»: 1.0.0-rc.1, interfaz y backend coinciden, compatibilidad, último respaldo verificado y descarga del diagnóstico sin secretos.
3. **Restaurar en servidor alterno.** `backup_database` y luego `verify_restore`: la página muestra el respaldo como verificado.
4. **Piloto por rol.** Abrir «Piloto» › Lácteos La Pradera: escenarios por rol, registrar un resultado fallido con evidencia y abrir una incidencia S2; la pestaña de aceptación deshabilita el go.
5. **Desconexión y recuperación.** Detener PostgreSQL: `/ready/` 503 y la interfaz sigue. Arrancarlo: todo vuelve sin reiniciar.
6. **Matriz go/no-go.** Sección 6 de esta entrega y la pestaña «Aceptación» de cada ronda.
