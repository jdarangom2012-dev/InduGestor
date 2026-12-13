from unittest import mock

import pytest
from django.conf import settings
from django.db import OperationalError
from django.test import Client

from apps.common.version import app_version

META_KEYS = {"service", "version", "api_version", "environment", "time_zone", "build"}


def test_health_responde_ok_sin_autenticacion_ni_base_de_datos() -> None:
    # Sin marca django_db: si la vista consultara PostgreSQL, pytest-django fallaría.
    response = Client().get("/api/v1/health/")
    assert response.status_code == 200
    assert response.json() == {"service": "indugestor-mes", "status": "ok"}


def test_health_no_requiere_csrf_ni_sesion() -> None:
    response = Client(enforce_csrf_checks=True).get("/api/v1/health/")
    assert response.status_code == 200
    assert "Set-Cookie" not in response.headers


def test_admin_redirige_al_login() -> None:
    response = Client().get("/admin/")
    assert response.status_code == 302
    assert "/admin/login/" in response["Location"]


@pytest.mark.django_db
def test_ready_confirma_postgresql() -> None:
    response = Client().get("/api/v1/ready/")
    assert response.status_code == 200
    assert response.json() == {
        "service": "indugestor-mes",
        "status": "ready",
        "checks": {"database": "ok"},
    }
    assert response["Cache-Control"] == "no-store"


def test_ready_responde_503_si_postgresql_falla() -> None:
    broken = mock.MagicMock()
    broken.__getitem__.return_value.cursor.side_effect = OperationalError("sin conexión")
    with mock.patch("apps.common.views.connections", broken):
        response = Client().get("/api/v1/ready/")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"] == {"database": "error"}
    assert "sin conexión" not in response.content.decode()


def test_meta_entrega_version_entorno_zona_y_compilacion(settings_override: None) -> None:
    response = Client().get("/api/v1/meta/")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == META_KEYS
    assert body["version"] == app_version() != "0.0.0"
    assert body["api_version"] == "v1"
    assert body["environment"] == "test"
    assert body["time_zone"] == "America/Bogota"
    assert body["build"] == "abc1234"


def test_meta_nunca_devuelve_secretos(settings_override: None) -> None:
    content = Client().get("/api/v1/meta/").content.decode()
    assert settings.SECRET_KEY not in content
    assert settings.DATABASES["default"]["PASSWORD"] not in content
    for forbidden in ("SECRET", "PASSWORD", "debug", "DATABASE"):
        assert forbidden.lower() not in content.lower()


@pytest.mark.parametrize("path", ["/api/v1/ready/", "/api/v1/meta/"])
def test_en_produccion_ready_y_meta_se_limitan_a_la_red_interna(
    path: str, settings: object
) -> None:
    settings.APP_ENV = "production"  # type: ignore[attr-defined]
    settings.INTERNAL_NETWORKS = ["10.20.0.0/16"]  # type: ignore[attr-defined]
    external = Client(REMOTE_ADDR="192.168.1.50").get(path)
    assert external.status_code == 403
    assert external.json()["code"] == "permission_denied"


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/api/v1/ready/", "/api/v1/meta/"])
def test_en_produccion_la_red_interna_si_accede(path: str, settings: object) -> None:
    settings.APP_ENV = "production"  # type: ignore[attr-defined]
    settings.INTERNAL_NETWORKS = ["10.20.0.0/16"]  # type: ignore[attr-defined]
    assert Client(REMOTE_ADDR="10.20.4.7").get(path).status_code == 200


def test_en_produccion_health_sigue_siendo_publico(settings: object) -> None:
    settings.APP_ENV = "production"  # type: ignore[attr-defined]
    settings.INTERNAL_NETWORKS = ["10.20.0.0/16"]  # type: ignore[attr-defined]
    assert Client(REMOTE_ADDR="192.168.1.50").get("/api/v1/health/").status_code == 200


@pytest.fixture
def settings_override(settings: object) -> None:
    settings.APP_ENV = "test"  # type: ignore[attr-defined]
    settings.APP_BUILD_SHA = "abc1234"  # type: ignore[attr-defined]
