# ADR-0012: Instalación de producción, liberación y piloto

- Estado: Aceptada
- Fecha: 2026-12-28
- Decide: Juan (dueño del producto) con la revisión arquitectónica
- Relacionado: ADR-0001 (Python, Django y React), ADR-0004 (PostgreSQL como única base transaccional), ADR-0011 (comandos periódicos y salud)

## Contexto

Hasta el Sprint 16 solo existía la instalación de desarrollo (`infra/compose.yaml` con el servidor de Django y Vite). El Sprint 17 prepara la versión 1.0: una instalación de producción en un servidor Linux de la planta, endurecida, con respaldos que se prueban, un manifiesto que dice qué está instalado y un piloto con evidencia antes del go. Las 10 decisiones aprobadas están en `docs/sprints/SPRINT-17.md`.

## Decisión

### Instalación

1. **Docker Compose en Ubuntu 24.04** (`infra/compose.prod.yaml`), con cinco servicios en una red interna con subred fija:
   - `postgres` (PostgreSQL 18.7) y `redis` (Redis 8.10 con `appendonly`), sin puertos publicados.
   - `backend`: la etapa `production` de `backend/Dockerfile` (Python 3.14, Gunicorn `gthread`, usuario sin privilegios 10001, cliente `pg_dump` 18). Recoge los estáticos al arrancar. **No migra solo**: la migración es un paso explícito de la guía.
   - `scheduler`: la misma imagen con `run_scheduler`, un bucle de 60 s que reemplaza al cron del sistema. Cada minuto corre integraciones, reportes y operación; una vez al día, purgas, `clearsessions` y respaldo; una vez a la semana, la restauración verificada. Si la base no responde, registra un aviso y espera al siguiente ciclo en lugar de morir.
   - `caddy` (2.11.9): HTTPS (certificado interno, de la empresa o ACME), sirve la interfaz compilada y pasa `/api/` y `/admin/` al backend.
2. **HMI Lite se sigue instalando aparte**, en el equipo de la línea; este ADR no lo cambia.
3. **Nada sensible en la imagen ni en Git.** Los secretos van en `infra/.env.prod` (ignorado por Git; plantilla `infra/.env.prod.example`). `IMPORT_FILES_KEY` se custodia **fuera del servidor**: sin ella, los archivos cifrados de un respaldo no se pueden leer.

### Endurecimiento

4. **Cabeceras.** Caddy envía HSTS, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, COOP y una CSP estricta para la interfaz (`script-src 'self'`; por eso el script de tema pasó a `public/theme-init.js`). Django agrega HSTS, redirección a HTTPS, cookies seguras y confía en `X-Forwarded-Proto` solo si `TRUSTED_PROXIES` está definido.
5. **`check --deploy` limpio** con dos avisos silenciados y justificados: sin HSTS *preload* (es una red de planta) y `X-Frame-Options: SAMEORIGIN` en Django (lo necesita el admin; Caddy envía `DENY` a la interfaz).
6. **Errores sin rastros.** En producción las respuestas de error solo llevan el mensaje y el código de seguimiento; los registros van a la consola, una línea por evento.
7. **Auditoría de dependencias en CI**: `pip-audit` sobre los archivos fijados y `npm audit --audit-level=high` sobre la interfaz y la consola de HMI Lite. Cualquier hallazgo falla el job.

### Liberación

8. **Versión 1.0.0-rc.1** (PEP 440 `1.0.0rc1` en el backend). `ReleaseManifest` es inmutable (disparador en PostgreSQL) y guarda versión, compilación, migraciones con su huella, huella de la interfaz (`build-manifest.json`, generado al compilar), componentes y compatibilidad (API v1, PostgreSQL 18, HMI Lite 0.3.0 o superior). La 1.0.0 se marca solo después del go.
9. **Diagnóstico redactado.** `GET /api/v1/operations/diagnostics/` devuelve banderas de configuración (sí o no), versiones, migraciones, salud y los últimos errores **por código**, filtrados por el alcance de quien consulta. Nunca contraseñas, claves, direcciones, puertos ni contenido.

### Respaldos

10. **`pg_dump` en formato custom** con huella SHA-256, desde una instantánea exportada (`pg_export_snapshot`): los conteos por tabla y las migraciones se toman en la misma transacción que el volcado. Retención 7 diarios y 4 semanales. `BackupRecord` no se borra; solo se marca `pruned_at`.
11. **Un respaldo solo cuenta si se restauró.** `verify_restore` restaura en un servidor alterno, compara migraciones y conteos por tabla, borra la base temporal y guarda un `RestoreTest` inmutable. «Operación» y «Versión y diagnóstico» muestran el último respaldo verificado y avisan si tiene más de 8 días.
12. **Actualizaciones hacia adelante.** Las migraciones se prueban desde la versión anterior con datos. Si una actualización falla, la vuelta atrás es restaurar el respaldo previo en una ventana de mantenimiento; no hay migraciones inversas en producción.

### Piloto

13. **Dos apps nuevas**: `apps.release` (manifiesto, respaldos, restauraciones y diagnóstico) y `apps.pilot` (escenarios, rondas, resultados, incidencias, problemas conocidos y actas).
14. **Escenarios en código** (23, por rol) que `seed_pilot_scenarios` sincroniza. Una ronda es de una planta; los resultados se registran con idempotencia y el último registro de cada escenario es el vigente (los anteriores no se borran).
15. **Incidencias S1 a S4** con línea de tiempo de solo agregar. S1 y S2 abiertas bloquean el go.
16. **Acta inmutable** (go, no-go o aplazar) con el resumen de ese momento y el manifiesto vigente. El go exige todos los escenarios aprobados, ninguna S1 o S2 abierta y un plan de soporte; PostgreSQL lo vuelve a comprobar sobre el resumen guardado. Solo el administrador corporativo firma.
17. **Permisos**: `release.view`, `release.manage`, `release.view_diagnostics`, `pilot.record` y `pilot.approve`, asignados con `RoleAssignment` y el alcance existente. `release.manage` y `pilot.approve` son de nivel empresa.

## Consecuencias

- La instalación de producción es reproducible y se prueba en CI (job «Contenedores (producción)»).
- Hay un paso manual consciente para migrar y para generar el manifiesto, documentado en `docs/DEPLOY.md`.
- El servidor alterno de restauración es parte de la instalación: sin él no hay respaldo verificado y el sistema lo dice.
- La rotación de `IMPORT_FILES_KEY` sigue pendiente (deuda del Sprint 06).
