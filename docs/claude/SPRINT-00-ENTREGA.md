# Sprint 00: entrega de Claude (13 de diciembre de 2026)

Pendiente de revisión arquitectónica (Codex) y aceptación del orquestador (Juan).

## Decisiones tomadas dentro del alcance

- `APP_ENV` (`development`, `test`, `staging`, `production`) es el "modo de ejecución". Sin valor, se deduce de `DJANGO_DEBUG` (true → development; false → production). En producción se prohíbe `DJANGO_DEBUG=true` y se exigen `DJANGO_SECRET_KEY` y `POSTGRES_PASSWORD`.
- `health` no usa sesión, CSRF ni base de datos. `ready` ejecuta `SELECT 1` con `connect_timeout` de 5 s y responde 503 sin detalles. `ready` y `meta` quedan abiertos fuera de producción y, en producción, limitados a `INTERNAL_NETWORKS` (por defecto solo loopback) usando `REMOTE_ADDR`.
- Formato de error común `{code, message, fields, correlation_id}` mediante el manejador de excepciones de DRF y `handler404`/`handler500` para rutas `/api/`. Cabecera `X-Request-ID` en todas las respuestas; la auditoría guarda el `correlation_id` en `details` (sin migración).
- Convenciones de modelos en `apps.common.models` (`UUIDModel` con clave primaria UUID y `TimestampedModel`), abstractas, sin tablas.
- `python manage.py test` ejecuta la suite de pytest (`config.test_runner.PytestTestRunner`) para no mantener dos suites.
- Versiones exactas del backend en `backend/requirements.lock` y `requirements-dev.lock` (tomadas del entorno probado).
- OpenAPI escrito a mano en `docs/openapi/openapi-v1.yaml` para no añadir dependencias.
- Escaneo de secretos con `scripts/check_secrets.py` (sin dependencias externas).
- Usuario de demostración con `python manage.py create_demo_user`; la clave no se guarda en Git.
- El dashboard conserva sus datos de `mock.ts` y muestra el aviso "Datos de demostración".

## Preguntas para el arquitecto o el orquestador

1. **Autenticación ya en `main`.** El Sprint 00 la deja fuera de alcance, pero `main` ya incluye login, recuperación y auditoría (`feature/login-acceso` apunta al mismo commit). Se conservó sin cambios. ¿Se acepta como adelanto o se revierte?
2. **Formato de error en `/auth/`.** Las respuestas explícitas de `login/` y `password/reset/confirm/` siguen con `{detail, code}`. Unificarlas cambia el contrato de API-AUTH.
3. **"Red interna" para `ready` y `meta`.** ¿Incluye la LAN de usuarios o solo monitoreo y orquestador? ¿Se confía en un proxy inverso (`X-Forwarded-For`)? Por defecto: solo loopback.
4. **Identificadores.** `accounts.User` expone `id` entero en la API, contrario a "UUID como identificador público". Cambiarlo requiere migración y cambio de contrato.
5. **Servidor de producción y proxy inverso** (gunicorn/uvicorn, nginx/caddy): no definidos; las imágenes son de desarrollo.
6. **Redis.** `settings.py` admite `REDIS_URL`, pero el paquete `redis` no es dependencia. ¿Se agrega ahora o con el worker asíncrono?

## Backlog propuesto (no implementado)

- Generación automática de OpenAPI (drf-spectacular) y publicación en CI.
- ESLint y Vitest en el frontend; pruebas E2E (Playwright) de shell responsive y navegación por teclado.
- `mypy` con `django-stubs` y `djangorestframework-stubs` (hoy `mypy` está instalado pero sin stubs falla en 82 importaciones).
- Imagen de producción multietapa (frontend estático servido por el proxy) y `manage.py check --deploy` sin advertencias.
- Selector de planta conectado al modelo organizacional (Sprint 01).
