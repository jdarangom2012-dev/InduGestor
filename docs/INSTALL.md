# Instalación y ejecución (desarrollo)

Procedimiento único para preparar InduGestor MES en un equipo limpio. Los comandos se ejecutan desde la raíz del repositorio. En Windows usa PowerShell; en Linux o macOS, los equivalentes indicados.

## Requisitos

| Herramienta | Versión | Para qué |
| --- | --- | --- |
| Docker Desktop (o Docker Engine + Compose v2) | 29 o superior | Redis y, opcionalmente, toda la aplicación |
| SQL Server | 2019 o posterior, con TCP/IP activo y autenticación mixta | Base de InduGestor ([ADR-0014](ADR/0014-sql-server-como-base-de-indugestor.md)) |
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
- `DB_PASSWORD`: la clave que tendrá el usuario de InduGestor en SQL Server. Debe cumplir la política del servidor (8 o más caracteres, con mayúsculas, minúsculas y números).
- `DB_HOST`: `localhost` con Django en este equipo; `host.docker.internal` con la aplicación en Docker (opción A).

`.env` está en `.gitignore` y nunca se versiona. `python scripts/check_secrets.py` lo verifica.

## 2. Opción A: la aplicación en contenedores

La primera vez, crea la base y su usuario. Entra con un administrador de SQL Server, que solo se usa aquí; el comando se puede repetir y no borra nada:

```powershell
$env:DB_ADMIN_USER = "sa"; $env:DB_ADMIN_PASSWORD = Read-Host "Clave de sa"
docker compose --env-file .env -f infra/compose.yaml --profile app run --rm -e DB_ADMIN_USER -e DB_ADMIN_PASSWORD backend python manage.py prepare_database
```

Después:

```powershell
docker compose --env-file .env -f infra/compose.yaml --profile app up -d --build --wait
docker compose --env-file .env -f infra/compose.yaml --profile app exec backend python manage.py create_demo_user
```

- Frontend: http://localhost:5173
- API: http://localhost:8000/api/v1/health/ (si el puerto 8000 está ocupado, define `BACKEND_PORT=8010` en `.env`; el frontend no cambia).
- El backend aplica las migraciones al arrancar.
- El servicio `scheduler` corre los comandos periódicos, incluidas las lecturas de SQL Server ([SQLSERVER.md](SQLSERVER.md)).
- `create_demo_user` crea el usuario `demo` y muestra su contraseña una sola vez. Con `--reset` genera una nueva. También acepta `DEMO_USER_PASSWORD`. No funciona con `APP_ENV=production`.

Para detener: `docker compose --env-file .env -f infra/compose.yaml --profile app down` (los datos quedan en SQL Server).

## 3. Opción B: backend y frontend nativos

```powershell
docker compose --env-file .env -f infra/compose.yaml up -d --wait     # Redis

cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.lock    # versiones exactas probadas
python manage.py prepare_database        # la primera vez, con DB_ADMIN_USER y DB_ADMIN_PASSWORD
python manage.py migrate
python manage.py create_demo_user       # o: python manage.py createsuperuser
python manage.py seed_organization_demo # opcional: dos empresas de demostración y usuarios con alcances distintos
python manage.py seed_catalog_roles     # permisos de catálogo para los roles base (explícito e idempotente)
python manage.py seed_catalog_demo      # opcional, tras el anterior: catálogo de demostración
python manage.py seed_assets_roles      # permisos de recursos industriales y rol «Ingeniero de automatización»
python manage.py seed_assets_demo       # opcional, tras los anteriores: recursos de demostración
python manage.py seed_recipes_roles     # permisos de recetas y roles «Formulador» y «Aprobador de recetas»
python manage.py seed_recipes_demo      # opcional, tras el catálogo de demostración: recetas de demostración
python manage.py seed_plant_admin_roles # Administrador de planta: todos los permisos, menos crear empresas y sedes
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
python manage.py test                   # ejecuta la suite de pytest (requiere SQL Server y permiso para crear bases)
cd ..\frontend
npm ci ; npm run typecheck ; npm test ; npm run build
cd ..
docker compose --env-file .env -f infra/compose.yaml --profile app config --quiet
```

### Prueba E2E en navegador (Playwright)

Recorre Empresa → Sede → Planta → Área → Línea → Turno contra Django y SQL Server reales. Cada ejecución crea la base `indugestor_e2e`, la migra, carga los datos de demostración y la elimina al terminar, aunque una prueba falle. La base de desarrollo no recibe datos de prueba. Las contraseñas se generan en cada ejecución.

```powershell
cd frontend
npx playwright install chromium         # o usa el Chrome instalado con $env:E2E_BROWSER_CHANNEL="chrome"
$env:E2E_PYTHON="$PWD\..\backend\.venv\Scripts\python.exe"   # intérprete del backend
npm run e2e:local                        # todas; arranca sus servidores en :8020 y :5180
npm run e2e:local -- assets              # solo un archivo
```

El usuario de SQL Server necesita permiso para crear bases, igual que en las pruebas del backend. `npm run e2e` se detiene fuera de CI si la base no termina en `_e2e`. En CI se ejecuta en el job `E2E (navegador)` con una base desechable.

## Datos de demostración organizacional

`python manage.py seed_organization_demo` (no se ejecuta con `APP_ENV=production`) crea, de forma idempotente:

- **DEMO-A** (sede, plantas `PN` y `PS`, áreas `PROD` › `MEZ`/`ENV` y `MANT`, líneas `L-01`…`L-03`, turnos `T1`/`T2`/`T3` con descansos; `T3` cruza medianoche) y **DEMO-B** (estructura mínima).
- Usuarios `corporativo.a` (Administrador corporativo de DEMO-A), `planta.a` (Administrador de planta de `PN`), `consulta` (Supervisor con acceso de consulta a ambas) y `corporativo.b` (DEMO-B).

Las contraseñas se toman de `DEMO_USER_PASSWORD` o se generan y se muestran una sola vez. Son datos ficticios de prueba: no se cargan en los componentes productivos.

## Catálogos (Sprint 03)

- La migración `catalog.0003_initial_units` crea 6 dimensiones y 15 unidades (masa, volumen, longitud, tiempo, temperatura y conteo). No otorga permisos a ningún rol.
- `python manage.py seed_catalog_roles` agrega, sin quitar nada, los permisos de catálogo a los roles base: el Administrador corporativo recibe los 8; el Administrador de planta y el Auditor, consulta e historial; Administrador, Supervisor, Calidad y Operario, solo consulta. Se ejecuta a mano porque las migraciones no deben tocar roles productivos.
- `python manage.py seed_catalog_demo` (requiere `seed_organization_demo`; se niega en producción) crea categorías, materiales y un producto con presentación y código alterno en DEMO-A, y un material en DEMO-B para probar el aislamiento. Con `--csv-dir <carpeta>` escribe `materiales-100-con-errores.csv` (exactamente 5 errores) y `materiales-100-corregido.csv` para la demostración de importación.
- Revertir la migración de unidades se detiene si ya hay materiales o productos: hay que respaldarlos y eliminarlos antes.
- Pantallas: menú Maestros › Catálogos (`/#/catalogos/...`). API: `/api/v1/catalog/` (ver OpenAPI).

## Recursos industriales (Sprint 04)

- La migración `catalog.0005_rotational_speed` agrega la dimensión «Velocidad de rotación» con `rpm` (base) y `rps` (60 rpm). Se detiene si ya existe una de esas unidades con otro significado, y no se revierte si está en uso.
- `python manage.py seed_assets_roles` crea el rol del sistema «Ingeniero de automatización» y agrega, sin quitar nada, los permisos de recursos a los roles base. No asigna roles a usuarios: se hace en Seguridad › Asignaciones.
- `python manage.py seed_assets_demo` (requiere `seed_organization_demo`; se niega en producción) crea tipos, equipos, un nodo, un dispositivo y señales ficticias en DEMO-A, y un equipo en DEMO-B para probar el aislamiento. Crea los usuarios `ingenieria.a` y `operario.a`, ambos Operario en la Planta Norte, con la contraseña de `DEMO_USER_PASSWORD` o una generada que se muestra una sola vez. No publica ninguna versión.
- Pantallas: menú Maestros › Recursos industriales (`/#/recursos/...`). API: `/api/v1/assets/` (ver OpenAPI).
- Publicar una configuración guarda una versión inmutable. No conecta, sincroniza ni activa dispositivos.

## Recetas (Sprint 05)

- `python manage.py seed_recipes_roles` crea los roles del sistema «Formulador» (crea, edita borradores y envía) y «Aprobador de recetas» (aprueba, rechaza y obsoleta), y agrega sin quitar nada la consulta a los roles base. El Operario no recibe permisos de recetas hasta las órdenes (Sprint 06).
- `python manage.py seed_recipes_demo` (requiere `seed_organization_demo` y `seed_catalog_demo`; se niega en producción) crea en DEMO-A los tipos «MEZCLA» y «PREMEZCLA», la receta `REC-MASA` con una versión 1 de 1.000 kg en borrador, y los usuarios `formulador.a` y `aprobador.a` con alcance corporativo, con la contraseña de `DEMO_USER_PASSWORD` o una generada que se muestra una sola vez. No aprueba nada.
- Una versión fuera de borrador no cambia: lo garantizan la API (409 `version_not_draft`) y disparadores de la base, incluso con SQL directo. Para cambiar una versión aprobada o rechazada se clona.
- Pantallas: menú Maestros › Recetas (`/#/recetas`). API: `/api/v1/recipe-types/`, `/api/v1/recipes/`, `/api/v1/recipe-versions/` y `/api/v1/catalog/products/{id}/eligible-recipe-versions/` (ver OpenAPI).

## Endpoints técnicos

| Ruta | Acceso | Qué confirma |
| --- | --- | --- |
| `GET /api/v1/health/` | Público | El proceso Django responde. No consulta la base. |
| `GET /api/v1/ready/` | Red interna en producción | La base acepta consultas (503 si no). |
| `GET /api/v1/meta/` | Red interna en producción | Versión, entorno, zona horaria y compilación. |

Maestros organizacionales (Sprint 01, requieren sesión): `companies/`, `sites/`, `plants/`, `areas/`, `lines/`, `shifts/` (lista, detalle, crear, editar, `activate/`, `deactivate/`, `history/`), `organization/tree/`, `organization/catalogs/` y `me/context/`.

Contrato: [`docs/openapi/openapi-v1.yaml`](openapi/openapi-v1.yaml). Todas las respuestas llevan `X-Request-ID`; los errores usan `code`, `message`, `fields` y `correlation_id`.

## Variables de entorno

| Variable | Valor por defecto | Descripción |
| --- | --- | --- |
| `APP_ENV` | `development` con `DJANGO_DEBUG=true`; si no, `production` | `development`, `test`, `staging` o `production` |
| `DJANGO_DEBUG` | `false` | Prohibido `true` en producción |
| `DJANGO_SECRET_KEY` | (ninguno) | Obligatoria si `DJANGO_DEBUG=false` |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Hosts aceptados |
| `DJANGO_CORS_ALLOWED_ORIGINS` / `DJANGO_CSRF_TRUSTED_ORIGINS` | `http://localhost:5173,...` | Orígenes del frontend |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` | `InduGestor` / `indugestor_app` / — / `localhost` / `1433` | Conexión a SQL Server (clave obligatoria en producción) |
| `DB_TRUST_CERTIFICATE` | `true`; en producción, `false` | Acepta el certificado propio del servidor. La conexión siempre va cifrada |
| `DB_CONNECT_TIMEOUT` | `5` | Segundos máximos para abrir la conexión |
| `DB_CONN_MAX_AGE` | `0` | Segundos que se reutiliza una conexión. Debe ser 0 con `runserver` (un hilo y una conexión por solicitud); un valor mayor solo con un servidor de producción que reutilice procesos o hilos |
| `APP_BUILD_SHA` | `dev` | Hash del commit; lo fija CI o el `docker build` |
| `INTERNAL_NETWORKS` | `127.0.0.1/32,::1/128` | CIDR de clientes con acceso a `ready` y `meta` en producción |
| `TRUSTED_PROXIES` | (vacío) | CIDR de proxies inversos cuya cabecera `X-Forwarded-For` se acepta |
| `VITE_API_URL` | `/api/v1` | Base de la API para el frontend |
| `API_PROXY_TARGET` | `http://localhost:8000` | Destino del proxy de Vite (`http://backend:8000` en Compose) |
| `BACKEND_PORT` | `8000` | Puerto publicado del backend en Compose |
| `CATALOG_IMPORT_TTL_HOURS` | `24` | Horas que una importación validada puede ejecutarse; luego vence |
| `CATALOG_EXPORT_MAX_ROWS` | `10000` | Filas máximas por exportación CSV de materiales o productos |
| `IMPORT_FILES_KEY` | (derivada de `DJANGO_SECRET_KEY` fuera de producción) | 32 bytes en base64 para cifrar los archivos de importación de órdenes (AES-256-GCM). Obligatoria en producción; nunca en Git |
| `ORDER_IMPORT_MAX_FILE_BYTES` / `ORDER_IMPORT_MAX_ROWS` / `ORDER_IMPORT_MAX_SECONDS` | `10485760` / `50000` / `30` | Topes de la importación de órdenes que ningún perfil puede superar |
| `LOGIN_THROTTLE_RATE` | `20/min` | Intentos de inicio de sesión por IP. Solo las E2E lo suben; no lo cambies en producción |

## Acceso a `ready` y `meta` detrás de un proxy

Política adoptada (dos capas):

1. **Proxy inverso (recomendado como defensa principal):** no publicar `/api/v1/ready/` ni `/api/v1/meta/` hacia la red de usuarios; permitirlas solo a monitoreo u orquestación.
2. **Django:** con `APP_ENV=production` solo responde a clientes de `INTERNAL_NETWORKS`. La IP del cliente es la de la conexión (`REMOTE_ADDR`), salvo que la conexión llegue desde una dirección de `TRUSTED_PROXIES`; entonces se toma de `X-Forwarded-For`, recorriéndola de derecha a izquierda y descartando los proxies confiables, porque lo que está a la izquierda lo escribe el cliente. Una cabecera mal formada se rechaza.

Ejemplo: proxy en `10.0.0.5`, monitoreo en `192.168.10.0/24`:

```
TRUSTED_PROXIES=10.0.0.5/32
INTERNAL_NETWORKS=192.168.10.0/24
```

El proxy debe **reemplazar o añadir** `X-Forwarded-For` con la IP real (por ejemplo, `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` en nginx). La IP del proxy no se incluye en `INTERNAL_NETWORKS`. La auditoría usa la misma IP de cliente.

Cuando el frontend no puede leer `ready`/`meta` (403), la página "Estado del sistema" lo muestra como "Solo desde la red interna".

## Estados visibles en la interfaz

El encabezado muestra el estado del servidor (verificando, conectado, sin conexión, error) y enlaza a **Estado del sistema** (`#/sistema`), que muestra `health`, `ready`, `meta` y el catálogo de estados visuales. Si el backend se detiene, el resumen muestra un aviso de datos posiblemente desactualizados con la opción de reintentar.

## Limitaciones conocidas

- Las imágenes Docker son **solo de desarrollo** (etapa `development`: `runserver` y Vite); no se reutilizan en pilotos ni producción. El servidor de producción (WSGI/ASGI) y el producto de proxy inverso son decisiones pendientes.
- Las imágenes base están fijadas a versión de parche (`python:3.14.11-slim-trixie`, `node:24.24.0-bookworm-slim`, `redis:8.10.2-alpine`); para entregas se fijarán por digest SHA-256.
- Redis (Sprint 02): con `REDIS_URL` el backend usa Redis como caché compartida (bloqueo por intentos y límites de solicitudes). Es opcional en desarrollo y pruebas (un proceso, caché en memoria) y **obligatorio en producción con varios procesos**; `python manage.py check --deploy` lo advierte (`security.W001`).
- Datos de demostración (Sprint 02): `DEMO_USER_PASSWORD=... python manage.py seed_organization_demo` crea dos empresas y los usuarios `corporativo.a`, `planta.a`, `consulta` y `corporativo.b` con asignaciones de rol. Nunca en producción.
- Configuración inicial: el superusuario técnico entra a Jazzmin, crea la empresa y su sede en **Organización** (Añadir empresa, Añadir sede) y, en **Seguridad > Asignaciones de rol**, vincula al primer administrador con su rol y empresa o planta. Después, los administradores corporativos y de planta pueden crear o retirar asignaciones exclusivamente dentro de su alcance. Los grupos directos del usuario no conceden acceso.
- Una cuenta activa puede iniciar sesión y abrir el dashboard aunque todavía no tenga empresa o planta. En ese caso se muestra un aviso para solicitar una asignación; los datos organizacionales siguen protegidos.
