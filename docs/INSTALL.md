# Instalación y ejecución (desarrollo)

Procedimiento único para preparar InduGestor MES en un equipo limpio. Los comandos se ejecutan desde la raíz del repositorio. En Windows usa PowerShell; en Linux o macOS, los equivalentes indicados.

## Requisitos

| Herramienta | Versión | Para qué |
| --- | --- | --- |
| Docker Desktop (o Docker Engine + Compose v2) | 29 o superior | PostgreSQL 18, Redis y, opcionalmente, toda la aplicación |
| Python | 3.14 | Backend Django (modo nativo) |
| Node.js | 24 LTS | Frontend React (modo nativo) |
| Git | cualquiera reciente | Código fuente |

## 1. Configuración (`.env`)

```powershell
Copy-Item .env.example .env        # Linux/macOS: cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Edita `.env`:

- `DJANGO_SECRET_KEY`: pega la clave generada.
- `POSTGRES_PASSWORD`: una clave local cualquiera (no la reutilices en otros sistemas).
- Si el puerto 5432 ya está ocupado (por ejemplo, un PostgreSQL instalado en Windows), usa otro, como `POSTGRES_PORT=55432`.

`.env` está en `.gitignore` y nunca se versiona. `python scripts/check_secrets.py` lo verifica.

## 2. Opción A: todo en contenedores

```powershell
docker compose --env-file .env -f infra/compose.yaml --profile app up -d --build --wait
docker compose --env-file .env -f infra/compose.yaml --profile app exec backend python manage.py create_demo_user
```

- Frontend: http://localhost:5173
- API: http://localhost:8000/api/v1/health/ (si el puerto 8000 está ocupado, define `BACKEND_PORT=8010` en `.env`; el frontend no cambia).
- El backend aplica las migraciones al arrancar.
- `create_demo_user` crea el usuario `demo` y muestra su contraseña una sola vez. Con `--reset` genera una nueva. También acepta `DEMO_USER_PASSWORD`. No funciona con `APP_ENV=production`.

Para detener: `docker compose --env-file .env -f infra/compose.yaml --profile app down` (los datos de PostgreSQL se conservan en el volumen `postgres_data`).

## 3. Opción B: backend y frontend nativos

```powershell
docker compose --env-file .env -f infra/compose.yaml up -d --wait     # PostgreSQL y Redis

cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.lock    # versiones exactas probadas
python manage.py migrate
python manage.py create_demo_user       # o: python manage.py createsuperuser
python manage.py runserver

# En otra terminal
cd frontend
npm ci
npm run dev                             # http://localhost:5173 (reenvía /api a :8000)
```

## 4. Verificaciones (las mismas que ejecuta CI)

```powershell
python scripts/check_secrets.py
python -m compileall -q backend hmi-lite/src
cd backend
ruff check . ; ruff format --check .
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test                   # ejecuta la suite de pytest (requiere PostgreSQL)
cd ..\frontend
npm ci ; npm run typecheck ; npm run build
cd ..
docker compose --env-file .env -f infra/compose.yaml --profile app config --quiet
```

## Endpoints técnicos

| Ruta | Acceso | Qué confirma |
| --- | --- | --- |
| `GET /api/v1/health/` | Público | El proceso Django responde. No consulta PostgreSQL. |
| `GET /api/v1/ready/` | Red interna en producción | PostgreSQL acepta consultas (503 si no). |
| `GET /api/v1/meta/` | Red interna en producción | Versión, entorno, zona horaria y compilación. |

Contrato: [`docs/openapi/openapi-v1.yaml`](openapi/openapi-v1.yaml). Todas las respuestas llevan `X-Request-ID`; los errores usan `code`, `message`, `fields` y `correlation_id`.

## Variables de entorno

| Variable | Valor por defecto | Descripción |
| --- | --- | --- |
| `APP_ENV` | `development` con `DJANGO_DEBUG=true`; si no, `production` | `development`, `test`, `staging` o `production` |
| `DJANGO_DEBUG` | `false` | Prohibido `true` en producción |
| `DJANGO_SECRET_KEY` | (ninguno) | Obligatoria si `DJANGO_DEBUG=false` |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Hosts aceptados |
| `DJANGO_CORS_ALLOWED_ORIGINS` / `DJANGO_CSRF_TRUSTED_ORIGINS` | `http://localhost:5173,...` | Orígenes del frontend |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_HOST` / `POSTGRES_PORT` | `indugestor` / `indugestor` / — / `localhost` / `5432` | Conexión a PostgreSQL (clave obligatoria en producción) |
| `POSTGRES_CONNECT_TIMEOUT` | `5` | Segundos máximos para abrir la conexión |
| `APP_BUILD_SHA` | `dev` | Hash del commit; lo fija CI o el `docker build` |
| `INTERNAL_NETWORKS` | `127.0.0.1/32,::1/128` | CIDR con acceso a `ready` y `meta` en producción |
| `VITE_API_URL` | `/api/v1` | Base de la API para el frontend |
| `API_PROXY_TARGET` | `http://localhost:8000` | Destino del proxy de Vite (`http://backend:8000` en Compose) |
| `BACKEND_PORT` | `8000` | Puerto publicado del backend en Compose |

## Estados visibles en la interfaz

El encabezado muestra el estado del servidor (verificando, conectado, sin conexión, error) y enlaza a **Estado del sistema** (`#/sistema`), que muestra `health`, `ready`, `meta` y el catálogo de estados visuales. Si el backend se detiene, el resumen muestra un aviso de datos posiblemente desactualizados con la opción de reintentar.

## Limitaciones conocidas

- Las imágenes Docker son de desarrollo (`runserver` y Vite). El servidor de producción (WSGI/ASGI) y el proxy inverso son decisiones pendientes.
- `REDIS_URL` no se usa todavía: el paquete Python `redis` no es dependencia del backend. Con un solo proceso basta la caché en memoria.
