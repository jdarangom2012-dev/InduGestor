import base64
import ipaddress
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env(DJANGO_DEBUG=(bool, False))
environ.Env.read_env(BASE_DIR.parent / ".env")

DEBUG = env.bool("DJANGO_DEBUG", default=False)

# Modo de ejecución: development, test, staging o production.
# Sin valor: development si DJANGO_DEBUG=true; si no, production (la opción más restrictiva).
APP_ENV = (env("APP_ENV", default="") or ("development" if DEBUG else "production")).strip().lower()
_APP_ENVS = {"development", "test", "staging", "production"}
if APP_ENV not in _APP_ENVS:
    raise ImproperlyConfigured(f"APP_ENV debe ser uno de: {', '.join(sorted(_APP_ENVS))}.")
if APP_ENV == "production" and DEBUG:
    raise ImproperlyConfigured("DJANGO_DEBUG no puede estar activo cuando APP_ENV=production.")
# Hash del commit compilado; lo entrega el pipeline o la imagen Docker.
APP_BUILD_SHA = env("APP_BUILD_SHA", default="dev")
# Redes que pueden consultar /api/v1/ready/ y /api/v1/meta/ en producción (CIDR).
INTERNAL_NETWORKS = env.list("INTERNAL_NETWORKS", default=["127.0.0.1/32", "::1/128"])
# Proxies inversos (CIDR) cuya cabecera X-Forwarded-For es confiable. Vacío: se usa REMOTE_ADDR.
TRUSTED_PROXIES = env.list("TRUSTED_PROXIES", default=[])
_DEV_SECRET_KEY = "unsafe-development-only"
SECRET_KEY = env("DJANGO_SECRET_KEY", default="") or _DEV_SECRET_KEY
if not DEBUG and SECRET_KEY in {_DEV_SECRET_KEY, "change-me"}:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY debe definirse con un valor seguro cuando DJANGO_DEBUG=false."
    )
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list(
    "DJANGO_CSRF_TRUSTED_ORIGINS", default=["http://localhost:5173", "http://127.0.0.1:5173"]
)
CORS_ALLOWED_ORIGINS = env.list(
    "DJANGO_CORS_ALLOWED_ORIGINS", default=["http://localhost:5173", "http://127.0.0.1:5173"]
)
CORS_ALLOW_CREDENTIALS = True

INSTALLED_APPS = [
    "jazzmin",  # Debe ir antes de django.contrib.admin.
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "apps.common",
    "apps.accounts",
    "apps.audit",
    "apps.organization",
    "apps.security",
    "apps.catalog",
    "apps.assets",
    "apps.recipes",
    "apps.orders",
    "apps.imports",
    "apps.execution",
    "apps.inventory",
    "apps.quality",
    "apps.downtime",
    "apps.oee",
    "apps.edge",
    "apps.integrations",
    "apps.dashboards",
    "apps.reports",
    "apps.operations",
    # Sprint 17: liberación, respaldos, diagnóstico y piloto.
    "apps.release",
    "apps.pilot",
]

MIDDLEWARE = [
    "apps.common.correlation.CorrelationIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Rechaza sesiones revocadas en la misma solicitud (después de autenticar).
    "apps.security.sessions.SessionRevocationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]
WSGI_APPLICATION = "config.wsgi.application"

for _cidr in [*INTERNAL_NETWORKS, *TRUSTED_PROXIES]:
    try:
        ipaddress.ip_network(_cidr, strict=False)
    except ValueError as _error:
        raise ImproperlyConfigured(
            f"Red no válida en INTERNAL_NETWORKS/TRUSTED_PROXIES: {_cidr}"
        ) from _error

# Base de InduGestor: SQL Server (ADR-0014).
_DB_PASSWORD = env("DB_PASSWORD", default="change-me")
if APP_ENV == "production" and _DB_PASSWORD in {"", "change-me"}:
    raise ImproperlyConfigured("DB_PASSWORD debe definirse en producción.")
# La conexión siempre va cifrada. En producción el certificado del servidor debe ser válido, salvo
# que se acepte expresamente uno propio con DB_TRUST_CERTIFICATE.
_DB_TRUST = env.bool("DB_TRUST_CERTIFICATE", default=APP_ENV != "production")
DATABASES = {
    "default": {
        "ENGINE": "apps.common.db.sqlserver",
        "NAME": env("DB_NAME", default="InduGestor"),
        "USER": env("DB_USER", default="indugestor_app"),
        "PASSWORD": _DB_PASSWORD,
        "HOST": env("DB_HOST", default="localhost"),
        "PORT": env("DB_PORT", default="1433"),
        # 0 = una conexión por solicitud (valor de Django). El servidor de desarrollo
        # (runserver) atiende cada solicitud en un hilo nuevo: con conexiones persistentes cada
        # hilo deja la suya abierta hasta vencer. Usar un valor > 0 solo con un servidor de
        # producción de procesos/hilos reutilizados.
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=0),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "python_driver": "mssql_python",
            "extra_params": f"Encrypt=yes;TrustServerCertificate={'yes' if _DB_TRUST else 'no'}",
            "connection_timeout": env.int("DB_CONNECT_TIMEOUT", default=5),
            "connection_retries": 1,
        },
        "TEST": {"NAME": env("TEST_DB_NAME", default="") or None},
    }
}

# Usuarios y acceso.
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.UsernameOrEmailBackend"]
AUTH_LOCKOUT_ATTEMPTS = env.int("AUTH_LOCKOUT_ATTEMPTS", default=5)
AUTH_LOCKOUT_MINUTES = env.int("AUTH_LOCKOUT_MINUTES", default=15)
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2  # El enlace de recuperación vence en 2 horas.
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:5173").rstrip("/")
INVITATION_TIMEOUT = env.int("INVITATION_TIMEOUT_HOURS", default=72) * 3600
# Cada cuántos segundos, como máximo, se anota la última actividad de una sesión.
SESSION_ACTIVITY_INTERVAL = env.int("SESSION_ACTIVITY_INTERVAL", default=60)
# Exportación CSV de auditoría: rango de fechas obligatorio y límite de filas.
AUDIT_EXPORT_MAX_DAYS = env.int("AUDIT_EXPORT_MAX_DAYS", default=31)
AUDIT_EXPORT_MAX_ROWS = env.int("AUDIT_EXPORT_MAX_ROWS", default=10000)

# La sesión dura un turno largo y se renueva con la actividad.
SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", default=60 * 60 * 10)
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "apps.common.errors.csrf_failure"

# Correo (MAILERS de Django 6.1). En desarrollo se imprime en la consola del servidor.
_EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)
MAILERS = {
    "default": {
        "BACKEND": _EMAIL_BACKEND,
        "OPTIONS": (
            {
                "host": env("EMAIL_HOST", default="localhost"),
                "port": env.int("EMAIL_PORT", default=587),
                "username": env("EMAIL_HOST_USER", default=""),
                "password": env("EMAIL_HOST_PASSWORD", default=""),
                "use_tls": env.bool("EMAIL_USE_TLS", default=True),
            }
            if _EMAIL_BACKEND.endswith("smtp.EmailBackend")
            else {}
        ),
    }
}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="InduGestor <no-responder@indugestor.local>")

# Caché: Redis si se configura, memoria local en desarrollo y pruebas. Con varios procesos o
# instancias (producción) Redis es OBLIGATORIO: la memoria local no se comparte y el bloqueo por
# intentos y la limitación de solicitudes dejarían de funcionar. `manage.py check --deploy`
# avisa (security.W001) si falta en producción.
_REDIS_URL = env("REDIS_URL", default="")
REDIS_CONFIGURED = bool(_REDIS_URL)
CACHES = {
    "default": (
        {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": _REDIS_URL}
        if _REDIS_URL
        else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "es-co"
TIME_ZONE = "America/Bogota"
USE_I18N = True
USE_TZ = True
# Jazzmin abre formularios relacionados en ventanas modales (iframe del mismo origen).
X_FRAME_OPTIONS = "SAMEORIGIN"
STATIC_URL = "static/"
STATIC_ROOT = env("STATIC_ROOT", default=str(BASE_DIR / "staticfiles"))
STATICFILES_DIRS = [BASE_DIR / "static"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

if not DEBUG:
    SESSION_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=True)
    CSRF_COOKIE_SECURE = env.bool("DJANGO_SECURE_COOKIES", default=True)
    SECURE_CONTENT_TYPE_NOSNIFF = True
    # Sprint 17 (decisión 2): HTTPS de punta a punta detrás de Caddy. Solo se confía en
    # X-Forwarded-Proto cuando hay proxies de confianza declarados (TRUSTED_PROXIES).
    if TRUSTED_PROXIES:
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env.bool("DJANGO_SSL_REDIRECT", default=APP_ENV == "production")
    # Las sondas del contenedor llaman por HTTP dentro de la red interna.
    SECURE_REDIRECT_EXEMPT = [r"^api/v1/(health|ready)/$"]
    SECURE_HSTS_SECONDS = env.int(
        "DJANGO_HSTS_SECONDS", default=31_536_000 if APP_ENV == "production" else 0
    )
    # includeSubDomains solo afecta a los subdominios del nombre del MES (p. ej. *.mes.planta).
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_REFERRER_POLICY = "same-origin"
    SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# Silenciadas a propósito:
# - security.W021: la lista de precarga de HSTS es para sitios públicos de Internet; el MES vive
#   en la red de la planta.
# - security.W019: el administrador (Jazzmin) abre sus ventanas emergentes en marcos del mismo
#   origen, así que Django responde SAMEORIGIN; la interfaz del MES la sirve Caddy con DENY y
#   frame-ancestors 'none'.
SILENCED_SYSTEM_CHECKS = ["security.W021", "security.W019"]

# Registros en una línea por evento hacia la salida estándar (los recoge Docker). Sin secretos:
# los mensajes de la aplicación nunca incluyen contraseñas, tokens ni contenidos.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "line": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
            "datefmt": "%Y-%m-%dT%H:%M:%S%z",
        }
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "line"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
        "django.server": {"level": "WARNING" if not DEBUG else "INFO"},
    },
}

REST_FRAMEWORK = {
    # 401 sin sesión, 403 sin permiso (ver apps/common/authentication.py).
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.common.authentication.SessionAuthentication401"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_RATES": {
        # Configurable solo para las E2E, que inician muchas sesiones desde la misma IP.
        "login": env("LOGIN_THROTTLE_RATE", default="20/min"),
        "password_reset": "5/min",
        "invitation": "10/min",
        "audit_export": "10/min",
        "catalog_export": "10/min",
        # Cargas de órdenes por usuario (cada una puede analizar hasta 20 MB y 50.000 filas).
        "import_upload": env("IMPORT_UPLOAD_THROTTLE_RATE", default="10/min"),
        # Lotes de eventos de los nodos HMI Lite, por dirección de origen (Sprint 14).
        "edge_sync": env("EDGE_SYNC_THROTTLE_RATE", default="300/min"),
        "integrations": env("INTEGRATIONS_THROTTLE_RATE", default="600/min"),
        # Lecturas de BI por dirección de origen (Sprint 16).
        "bi": env("BI_THROTTLE_RATE", default="120/min"),
    },
    "EXCEPTION_HANDLER": "apps.common.errors.api_exception_handler",
}

# `python manage.py test` ejecuta la suite de pytest.
TEST_RUNNER = "config.test_runner.PytestTestRunner"

# Administración (Jazzmin sobre django.contrib.admin).
JAZZMIN_SETTINGS = {
    "site_title": "InduGestor MES",
    "site_header": "InduGestor",
    "site_brand": "InduGestor",
    "site_logo": "brand/indugestor-mark-inverse.svg",
    "login_logo": "brand/indugestor-logo.svg",
    "login_logo_dark": "brand/indugestor-logo-inverse.svg",
    "site_logo_classes": "",
    "site_icon": "brand/favicon.svg",
    "welcome_sign": "Administración de InduGestor MES",
    "copyright": "InduGestor",
    "search_model": ["accounts.User"],
    "user_avatar": None,
    "topmenu_links": [
        {"name": "Inicio", "url": "admin:index", "permissions": ["accounts.view_user"]},
        {"name": "Ir a InduGestor", "url": f"{FRONTEND_URL}/", "new_window": False},
    ],
    "show_sidebar": True,
    "navigation_expanded": True,
    "icons": {
        "auth": "fas fa-users-cog",
        "accounts": "fas fa-user-shield",
        "accounts.User": "fas fa-user",
        "auth.Group": "fas fa-users",
        "audit": "fas fa-clipboard-list",
        "audit.AuditEvent": "fas fa-history",
        "organization": "fas fa-sitemap",
        "organization.Company": "fas fa-building",
        "organization.Site": "fas fa-map-marker-alt",
        "organization.Plant": "fas fa-industry",
        "organization.Area": "fas fa-th-large",
        "organization.ProductionLine": "fas fa-stream",
        "organization.Shift": "fas fa-clock",
        "organization.OrganizationAccess": "fas fa-user-lock",
        "integrations": "fas fa-plug",
        "integrations.SqlServerConnection": "fas fa-database",
    },
    "default_icon_parents": "fas fa-chevron-circle-right",
    "default_icon_children": "fas fa-circle",
    "related_modal_active": True,
    "custom_css": "admin/indugestor.css",
    "show_ui_builder": False,
    "changeform_format": "horizontal_tabs",
    "language_chooser": False,
}

JAZZMIN_UI_TWEAKS = {
    "theme": "default",
    # Claro, oscuro o automático (sigue al sistema), igual que el frontend. El usuario puede cambiarlo en el menú.
    "default_theme_mode": "auto",
    "navbar": "navbar-white navbar-light",
    "sidebar": "sidebar-dark-teal",
    "brand_colour": False,
    "sidebar_nav_child_indent": True,
    "button_classes": {
        "primary": "btn-primary",
        "secondary": "btn-outline-secondary",
        "info": "btn-info",
        "warning": "btn-warning",
        "danger": "btn-danger",
        "success": "btn-success",
    },
}

# Catálogo (Sprint 03): una validación de importación vence a las N horas sin ejecutarse.
CATALOG_IMPORT_TTL_HOURS = env.int("CATALOG_IMPORT_TTL_HOURS", default=24)
# Máximo de filas por exportación CSV de materiales o productos (con los filtros de la lista).
CATALOG_EXPORT_MAX_ROWS = env.int("CATALOG_EXPORT_MAX_ROWS", default=10_000)

# Importación de órdenes (Sprint 06). Los originales se cifran en reposo con AES-256-GCM.
# IMPORT_FILES_KEY: 32 bytes en base64 (``python -c "import os,base64;print(base64.b64encode(
# os.urandom(32)).decode())"``). Obligatoria en producción; en desarrollo y pruebas, sin valor, se
# deriva de DJANGO_SECRET_KEY. Nunca se guarda en Git.
# Cambiar la clave deja ilegibles los originales ya guardados: no hay todavía llavero por
# ``key_id`` ni procedimiento de rotación (deuda registrada en SPRINT-06-ENTREGA.md).
IMPORT_FILES_KEY = env("IMPORT_FILES_KEY", default="")
if APP_ENV == "production" and not IMPORT_FILES_KEY:
    raise ImproperlyConfigured("IMPORT_FILES_KEY debe definirse en producción.")
if IMPORT_FILES_KEY:
    # Se valida al arrancar, no en la primera importación.
    try:
        _import_key = base64.b64decode(IMPORT_FILES_KEY, validate=True)
    except ValueError:
        raise ImproperlyConfigured("IMPORT_FILES_KEY debe estar en base64.") from None
    if len(_import_key) != 32:
        raise ImproperlyConfigured("IMPORT_FILES_KEY debe tener 32 bytes (AES-256).")
    del _import_key
# Topes globales que ningún perfil puede superar.
ORDER_IMPORT_MAX_FILE_BYTES = env.int("ORDER_IMPORT_MAX_FILE_BYTES", default=10 * 1024 * 1024)
ORDER_IMPORT_MAX_ROWS = env.int("ORDER_IMPORT_MAX_ROWS", default=50_000)
ORDER_IMPORT_MAX_SECONDS = env.int("ORDER_IMPORT_MAX_SECONDS", default=30)
# Análisis simultáneos por empresa. Una carga que no encuentra cupo responde 409
# ``import_in_progress`` al instante (bloqueo no bloqueante de PostgreSQL), sin esperar.
ORDER_IMPORT_MAX_CONCURRENT = env.int("ORDER_IMPORT_MAX_CONCURRENT", default=2)
if ORDER_IMPORT_MAX_CONCURRENT < 1:
    raise ImproperlyConfigured("ORDER_IMPORT_MAX_CONCURRENT debe ser 1 o más.")
