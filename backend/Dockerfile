# Backend Django de InduGestor MES. SOLO DESARROLLO Y PRUEBAS: usa runserver;
# no reutilizar en pilotos ni producción (servidor de producción pendiente de decisión).
# Construcción desde la raíz del repositorio:
#   docker compose --env-file .env -f infra/compose.yaml --profile app build backend
# Versión de parche fija; actualizar de forma explícita y probada.
FROM python:3.14.11-slim-trixie AS development

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Bibliotecas del controlador de SQL Server (el controlador llega con los paquetes de Python).
RUN apt-get update \
    && apt-get install -y --no-install-recommends unixodbc libgssapi-krb5-2 libltdl7 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

# Dependencias con versiones exactas (capa reutilizable mientras no cambien los lock).
COPY requirements.lock requirements-dev.lock ./
RUN pip install -r requirements-dev.lock

COPY . .

# Hash del commit compilado, visible en /api/v1/meta/.
ARG APP_BUILD_SHA=dev
ENV APP_BUILD_SHA=${APP_BUILD_SHA}

# Usuario sin privilegios.
RUN useradd --create-home --uid 10001 indugestor && chown -R indugestor /app
USER indugestor

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/', timeout=4).status == 200 else 1)"

# Desarrollo: aplica migraciones y arranca el servidor de Django.
# El servidor WSGI de producción es una decisión pendiente (ver docs/INSTALL.md).
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py runserver 0.0.0.0:8000"]

# --- Producción (Sprint 17, ADR-0012) --------------------------------------------------------------
# Solo dependencias de ejecución, cliente de PostgreSQL 18 (respaldos verificados) y Gunicorn.
#   docker compose --env-file infra/.env.prod -f infra/compose.prod.yaml build
FROM python:3.14.11-slim-trixie AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# pg_dump y pg_restore de la misma versión mayor del servidor, desde el repositorio oficial de
# PostgreSQL (PGDG). Debian trixie trae la versión 17, que no puede respaldar un servidor 18.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
       | gpg --dearmor -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.gpg \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-18 \
       unixodbc libgssapi-krb5-2 libltdl7 \
    && apt-get purge -y curl gnupg && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend

COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY . .

ARG APP_BUILD_SHA=dev
ENV APP_BUILD_SHA=${APP_BUILD_SHA} \
    APP_ENV=production \
    STATIC_ROOT=/srv/static

RUN useradd --create-home --uid 10001 indugestor \
    && mkdir -p /srv/static /srv/backups \
    && chown -R indugestor /app /srv/static /srv/backups
USER indugestor

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/', timeout=4).status == 200 else 1)"

# No migra al arrancar: las migraciones tienen ventana y respaldo previo (docs/DEPLOY.md).
# collectstatic deja los archivos del administrador en el volumen que sirve Caddy.
CMD ["sh", "-c", "python manage.py collectstatic --noinput -v 0 && exec gunicorn config.wsgi:application -c gunicorn.conf.py"]
