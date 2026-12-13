import re

import pytest
from django.contrib.auth.models import Group
from django.core import mail
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent

from .conftest import PASSWORD, assign, csrf, login

pytestmark = pytest.mark.django_db


def test_roles_base_existen() -> None:
    names = set(Group.objects.values_list("name", flat=True))
    assert {"Administrador", "Supervisor", "Operario", "Calidad"} <= names


def test_login_con_usuario_y_consulta_de_perfil(api: APIClient, user: User, org: dict) -> None:
    # Los roles salen de asignaciones vigentes, no de pertenecer al grupo.
    user.groups.add(Group.objects.get(name="Operario"))
    assign(user, "Operario", org["a"])
    response = login(api, "operario1")
    assert response.status_code == 200
    assert response.json()["display_name"] == "Ana Pérez"
    me = api.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.json()["roles"] == ["Operario"]
    assert me.json()["initials"] == "AP"
    assert AuditEvent.objects.filter(action=AuditEvent.Action.LOGIN_SUCCESS, actor=user).exists()


def test_login_con_correo_sin_distinguir_mayusculas(api: APIClient, user: User) -> None:
    assert login(api, "Operario1@Planta.TEST").status_code == 200


def test_login_requiere_csrf(user: User) -> None:
    client = APIClient(enforce_csrf_checks=True)
    response = client.post(
        "/api/v1/auth/login/", {"username": "operario1", "password": PASSWORD}, format="json"
    )
    assert response.status_code == 403


def test_contrasena_incorrecta_no_revela_si_el_usuario_existe(api: APIClient, user: User) -> None:
    wrong = login(api, "operario1", "otra-clave")
    missing = login(APIClient(enforce_csrf_checks=True), "no-existe", "otra-clave")
    assert wrong.status_code == missing.status_code == 400
    assert wrong.json()["message"] == missing.json()["message"]
    assert wrong.json()["code"] == missing.json()["code"] == "invalid_credentials"
    assert AuditEvent.objects.filter(action=AuditEvent.Action.LOGIN_FAILED).count() == 2


def test_bloqueo_tras_cinco_intentos(api: APIClient, user: User) -> None:
    for _ in range(4):
        assert login(api, "operario1", "mala").status_code == 400
    assert login(api, "operario1", "mala").status_code == 429
    # Bloqueado incluso con la contraseña correcta.
    locked = login(api, "operario1")
    assert locked.status_code == 429
    assert locked.json()["code"] == "locked"


def test_usuario_inactivo_no_entra(api: APIClient, user: User) -> None:
    user.is_active = False
    user.save()
    assert login(api, "operario1").status_code == 400


def test_endpoints_protegidos_sin_sesion(api: APIClient) -> None:
    assert api.get("/api/v1/auth/me/").status_code == 401
    assert api.get("/api/v1/me/").status_code == 401
    token = csrf(api)
    assert api.post("/api/v1/auth/logout/", HTTP_X_CSRFTOKEN=token).status_code == 401


def test_logout_cierra_la_sesion(api: APIClient, user: User) -> None:
    login(api, "operario1")
    token = api.cookies["csrftoken"].value
    assert api.post("/api/v1/auth/logout/", HTTP_X_CSRFTOKEN=token).status_code == 204
    assert api.get("/api/v1/auth/me/").status_code == 401
    assert AuditEvent.objects.filter(action=AuditEvent.Action.LOGOUT).exists()


def test_cambio_de_contrasena_valida_politica(api: APIClient, user: User) -> None:
    login(api, "operario1")
    token = api.cookies["csrftoken"].value
    weak = api.post(
        "/api/v1/auth/password/change/",
        {"current_password": PASSWORD, "new_password": "123"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert weak.status_code == 400
    ok = api.post(
        "/api/v1/auth/password/change/",
        {"current_password": PASSWORD, "new_password": "Nueva-Clave-Planta-9"},
        format="json",
        HTTP_X_CSRFTOKEN=api.cookies["csrftoken"].value,
    )
    assert ok.status_code == 200
    user.refresh_from_db()
    assert user.check_password("Nueva-Clave-Planta-9")


def test_recuperacion_de_contrasena_completa(api: APIClient, user: User) -> None:
    token = csrf(api)
    unknown = api.post(
        "/api/v1/auth/password/reset/",
        {"email": "nadie@planta.test"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    known = api.post(
        "/api/v1/auth/password/reset/",
        {"email": "operario1@planta.test"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert unknown.status_code == known.status_code == 202
    assert len(mail.outbox) == 1
    match = re.search(r"uid=([^&\s]+)&token=([^\s]+)", mail.outbox[0].body)
    assert match
    uid, reset_token = match.groups()

    bad = api.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": "token-falso", "new_password": "Otra-Clave-Planta-7"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert bad.status_code == 400
    ok = api.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": reset_token, "new_password": "Otra-Clave-Planta-7"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert ok.status_code == 200
    # El enlace no se puede reutilizar.
    again = api.post(
        "/api/v1/auth/password/reset/confirm/",
        {"uid": uid, "token": reset_token, "new_password": "Tercera-Clave-Planta-5"},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert again.status_code == 400
    assert (
        login(APIClient(enforce_csrf_checks=True), "operario1", "Otra-Clave-Planta-7").status_code
        == 200
    )


def test_auditoria_es_inmutable(user: User) -> None:
    event = AuditEvent.objects.create(action=AuditEvent.Action.LOGIN_SUCCESS, actor=user)
    event.details = {"x": 1}
    with pytest.raises(PermissionError):
        event.save()
    with pytest.raises(PermissionError):
        event.delete()
    with pytest.raises(PermissionError):
        AuditEvent.objects.all().update(username="x")
    with pytest.raises(PermissionError):
        AuditEvent.objects.all().delete()
