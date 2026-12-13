"""Recuperación de contraseña (rutas del Sprint 02): neutral, con vencimiento y de un solo uso."""

import re
from typing import Any

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.security.models import UserSession

from .conftest import csrf, login, make_user

REQUEST = "/api/v1/auth/password-reset/"
CONFIRM = "/api/v1/auth/password-reset/confirm/"
NEW = "Recuperada-Segura-2027"


def request_link(api: APIClient, email: str) -> Any:
    return api.post(REQUEST, {"email": email}, format="json", HTTP_X_CSRFTOKEN=csrf(api))


def link_params() -> tuple[str, str]:
    match = re.search(r"uid=([^&\s]+)&token=(\S+)", mail.outbox[-1].body)
    assert match is not None
    return match.group(1), match.group(2)


@pytest.mark.django_db
def test_respuesta_neutral_exista_o_no_el_correo(api: APIClient) -> None:
    make_user("existe")
    yes = request_link(api, "existe@planta.test")
    no = request_link(api, "nadie@planta.test")
    assert yes.status_code == no.status_code == 202
    assert yes.json() == no.json()
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_el_enlace_usa_el_public_id_y_no_el_pk(api: APIClient) -> None:
    user = make_user("enlace")
    request_link(api, "enlace@planta.test")
    uid, _ = link_params()
    import base64

    decoded = base64.urlsafe_b64decode(uid + "=" * (-len(uid) % 4)).decode()
    assert decoded == str(user.public_id)


@pytest.mark.django_db
def test_token_de_un_solo_uso_y_revoca_sesiones(api: APIClient) -> None:
    user = make_user("unico")
    other = APIClient()
    login(other, "unico")
    request_link(api, "unico@planta.test")
    uid, token = link_params()
    token_csrf = csrf(api)
    body = {"uid": uid, "token": token, "new_password": NEW}
    assert api.post(CONFIRM, body, format="json", HTTP_X_CSRFTOKEN=token_csrf).status_code == 200
    again = api.post(CONFIRM, body, format="json", HTTP_X_CSRFTOKEN=token_csrf)
    assert again.status_code == 400 and again.json()["code"] == "invalid_token"
    assert other.get("/api/v1/me/").status_code == 401
    assert not UserSession.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.PASSWORD_RESET_FAILED, outcome="failure"
    ).exists()


@pytest.mark.django_db
def test_token_vencido_no_sirve(api: APIClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import datetime, timedelta

    make_user("vencido")
    request_link(api, "vencido@planta.test")
    uid, token = link_params()
    later = datetime.now() + timedelta(hours=3)
    monkeypatch.setattr(default_token_generator, "_now", lambda: later)
    response = api.post(
        CONFIRM,
        {"uid": uid, "token": token, "new_password": NEW},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(api),
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_usuario_bloqueado_no_recibe_enlace_ni_puede_usarlo(api: APIClient) -> None:
    user = make_user("bloq.reset")
    request_link(api, "bloq.reset@planta.test")
    uid, token = link_params()
    user.is_active = False
    user.save()
    mail.outbox.clear()
    request_link(api, "bloq.reset@planta.test")
    assert mail.outbox == []
    response = api.post(
        CONFIRM,
        {"uid": uid, "token": token, "new_password": NEW},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(api),
    )
    assert response.status_code == 400
