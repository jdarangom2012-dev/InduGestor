import pytest
from django.test import Client
from rest_framework.test import APIClient

ERROR_KEYS = {"code", "message", "fields", "correlation_id"}


def test_toda_respuesta_lleva_correlation_id() -> None:
    response = Client().get("/api/v1/health/")
    assert len(response["X-Request-ID"]) == 32


def test_se_respeta_un_correlation_id_valido_recibido() -> None:
    response = Client().get("/api/v1/health/", HTTP_X_REQUEST_ID="proxy-req-0001")
    assert response["X-Request-ID"] == "proxy-req-0001"


@pytest.mark.parametrize("value", ["corto", "con espacios no válidos", "x" * 65, "<script>"])
def test_se_reemplaza_un_correlation_id_invalido(value: str) -> None:
    response = Client().get("/api/v1/health/", HTTP_X_REQUEST_ID=value)
    assert response["X-Request-ID"] != value
    assert len(response["X-Request-ID"]) == 32


def test_ruta_api_inexistente_responde_404_en_formato_estandar() -> None:
    response = Client().get("/api/v1/no-existe/", HTTP_X_REQUEST_ID="trace-404-check")
    assert response.status_code == 404
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "not_found"
    assert body["correlation_id"] == "trace-404-check"


def test_metodo_no_permitido_usa_formato_estandar() -> None:
    response = Client().post("/api/v1/health/")
    assert response.status_code == 405
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "method_not_allowed"
    assert body["correlation_id"] == response["X-Request-ID"]


@pytest.mark.django_db
def test_sin_sesion_responde_401_en_formato_estandar() -> None:
    # Sprint 02: toda la API distingue «sin sesión» (401) de «sin permiso» (403).
    response = APIClient().get("/api/v1/auth/me/")
    assert response.status_code == 401
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "not_authenticated"


@pytest.mark.django_db
def test_validacion_devuelve_campos() -> None:
    response = APIClient().post("/api/v1/auth/login/", {}, format="json")
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "validation_error"
    assert set(body["fields"]) == {"username", "password"}
    assert all(isinstance(messages, list) for messages in body["fields"].values())


@pytest.mark.urls("tests.urls_error")
def test_error_inesperado_no_filtra_trazas() -> None:
    response = Client(raise_request_exception=False).get("/api/v1/falla/")
    assert response.status_code == 500
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "server_error"
    assert "Traceback" not in response.content.decode()
    assert "detalle-interno" not in response.content.decode()
    assert body["correlation_id"] == response["X-Request-ID"]


@pytest.mark.django_db
def test_errores_de_acceso_usan_el_formato_estandar() -> None:
    from django.conf import settings

    from apps.accounts.models import User

    from .conftest import PASSWORD, login

    User.objects.create_user(username="formato1", email="formato1@planta.test", password=PASSWORD)
    client = APIClient(enforce_csrf_checks=True)

    invalid = login(client, "formato1", "mala")
    assert invalid.status_code == 400
    assert set(invalid.json()) == ERROR_KEYS
    assert invalid.json()["code"] == "invalid_credentials"
    assert invalid.json()["fields"] == {}
    assert invalid.json()["correlation_id"] == invalid["X-Request-ID"]

    for _ in range(settings.AUTH_LOCKOUT_ATTEMPTS):
        locked = login(client, "formato1", "mala")
    assert locked.status_code == 429
    assert set(locked.json()) == ERROR_KEYS
    assert locked.json()["code"] == "locked"

    token = client.cookies["csrftoken"].value
    bad_token = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": "xx", "token": "falso", "new_password": "Otra-Clave-Planta-7"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert bad_token.status_code == 400
    assert set(bad_token.json()) == ERROR_KEYS
    assert bad_token.json()["code"] == "invalid_token"


@pytest.mark.django_db
def test_rechazo_csrf_usa_el_formato_estandar() -> None:
    client = APIClient(enforce_csrf_checks=True)
    response = client.post("/api/v1/auth/login/", {"username": "x", "password": "y"}, format="json")
    assert response.status_code == 403
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "csrf_failed"
