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
