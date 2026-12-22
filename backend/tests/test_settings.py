"""La configuración sensible se exige por variables de entorno (se carga en un proceso aparte)."""

import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
SAFE_KEY = "k" * 60
IMPORT_KEY = base64.b64encode(b"i" * 32).decode()


def load_settings(
    show: str = "settings.APP_ENV", **overrides: str
) -> subprocess.CompletedProcess[str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("DJANGO_", "APP_", "POSTGRES_", "INTERNAL_", "IMPORT_"))
    }
    # Variables definidas (aunque vacías) para que el .env local no las reemplace.
    env |= {
        "DJANGO_SETTINGS_MODULE": "config.settings",
        "DJANGO_DEBUG": "false",
        "DJANGO_SECRET_KEY": SAFE_KEY,
        "APP_ENV": "production",
        "POSTGRES_PASSWORD": "solo-prueba",
        "IMPORT_FILES_KEY": IMPORT_KEY,
    }
    env |= overrides
    code = f"import django; django.setup(); from django.conf import settings; print({show})"
    return subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
    )


def test_produccion_valida_carga() -> None:
    result = load_settings()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "production"


@pytest.mark.parametrize("key", ["", "change-me", "unsafe-development-only"])
def test_produccion_exige_secret_key_segura(key: str) -> None:
    result = load_settings(DJANGO_SECRET_KEY=key)
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_produccion_no_permite_debug() -> None:
    result = load_settings(DJANGO_DEBUG="true")
    assert result.returncode != 0
    assert "DJANGO_DEBUG" in result.stderr


def test_produccion_exige_clave_de_postgresql() -> None:
    result = load_settings(POSTGRES_PASSWORD="")
    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


def test_produccion_exige_clave_de_importacion() -> None:
    result = load_settings(IMPORT_FILES_KEY="")
    assert result.returncode != 0
    assert "IMPORT_FILES_KEY" in result.stderr


@pytest.mark.parametrize(
    "key",
    ["no-es-base64!", base64.b64encode(b"corta").decode(), base64.b64encode(b"x" * 33).decode()],
)
def test_clave_de_importacion_invalida_impide_arrancar(key: str) -> None:
    for environment in ("production", "development"):
        result = load_settings(IMPORT_FILES_KEY=key, APP_ENV=environment)
        assert result.returncode != 0
        assert "IMPORT_FILES_KEY" in result.stderr


def test_entorno_desconocido_se_rechaza() -> None:
    result = load_settings(APP_ENV="demo")
    assert result.returncode != 0
    assert "APP_ENV" in result.stderr


def test_debug_sin_app_env_asume_desarrollo() -> None:
    result = load_settings(DJANGO_DEBUG="true", APP_ENV="", DJANGO_SECRET_KEY="")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "development"


def test_red_interna_invalida_se_rechaza() -> None:
    result = load_settings(INTERNAL_NETWORKS="10.0.0.0/8,no-es-red")
    assert result.returncode != 0
    assert "INTERNAL_NETWORKS" in result.stderr


def test_conexiones_no_persistentes_por_defecto() -> None:
    """runserver crea un hilo por solicitud: conexiones persistentes agotarían PostgreSQL."""
    result = load_settings(show='settings.DATABASES["default"]["CONN_MAX_AGE"]')
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"
    result = load_settings(
        show='settings.DATABASES["default"]["CONN_MAX_AGE"]', POSTGRES_CONN_MAX_AGE="60"
    )
    assert result.stdout.strip() == "60"
