"""Sesiones: HMAC de la clave, rotación, revocación inmediata y última actividad limitada."""

from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.security.models import UserSession
from apps.security.sessions import hash_session_key

from .conftest import PASSWORD, client_for, csrf, login, make_user


def session_key(client: APIClient) -> str:
    return client.cookies["sessionid"].value


@pytest.fixture
def worker(db: None) -> Any:
    return make_user("turno")


def test_inicio_de_sesion_registra_solo_el_hmac(api: APIClient, worker: Any) -> None:
    assert login(api, "turno").status_code == 200
    key = session_key(api)
    row = UserSession.objects.get(user=worker)
    assert row.key_hash == hash_session_key(key) and len(row.key_hash) == 64
    assert key not in row.key_hash
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM security_usersession")
        assert all(key not in str(value) for record in cursor.fetchall() for value in record)
    assert row.user_agent is not None and row.revoked_at is None


def test_sesion_revocada_se_rechaza_en_la_siguiente_solicitud(api: APIClient, worker: Any) -> None:
    login(api, "turno")
    assert api.get("/api/v1/me/").status_code == 200
    UserSession.objects.filter(user=worker).update(revoked_at=timezone.now(), revoke_reason="x")
    assert api.get("/api/v1/me/").status_code == 401
    # La cookie se invalida: tampoco sirve para otra ruta.
    assert api.get("/api/v1/companies/").status_code == 401


def test_refresh_rota_la_clave_y_conserva_la_autenticacion(api: APIClient, worker: Any) -> None:
    login(api, "turno")
    old_key = session_key(api)
    row = UserSession.objects.get(user=worker)
    response = api.post("/api/v1/auth/refresh/", HTTP_X_CSRFTOKEN=csrf(api))
    assert response.status_code == 200 and response.json()["username"] == "turno"
    new_key = session_key(api)
    assert new_key != old_key
    assert api.get("/api/v1/me/").status_code == 200
    row.refresh_from_db()
    assert row.key_hash == hash_session_key(new_key)  # misma fila, nueva clave
    old = APIClient()
    old.cookies["sessionid"] = old_key
    assert old.get("/api/v1/me/").status_code == 401
    assert AuditEvent.objects.filter(action=AuditEvent.Action.SESSION_REFRESHED).exists()


def test_refresh_sin_sesion_responde_401_y_se_audita(api: APIClient, db: None) -> None:
    response = api.post("/api/v1/auth/refresh/", HTTP_X_CSRFTOKEN=csrf(api))
    assert response.status_code == 401
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.SESSION_REFRESHED, outcome="denied"
    ).exists()


def test_refresh_exige_csrf(worker: Any) -> None:
    client = APIClient(enforce_csrf_checks=True)
    login(client, "turno")
    assert client.post("/api/v1/auth/refresh/").status_code == 403


def test_ultima_actividad_se_actualiza_con_frecuencia_limitada(
    api: APIClient, worker: Any, settings: Any
) -> None:
    settings.SESSION_ACTIVITY_INTERVAL = 60
    login(api, "turno")
    row = UserSession.objects.get(user=worker)
    first = row.last_seen_at
    api.get("/api/v1/me/")
    api.get("/api/v1/me/")
    row.refresh_from_db()
    assert row.last_seen_at == first
    UserSession.objects.filter(pk=row.pk).update(last_seen_at=first - timedelta(minutes=5))
    api.get("/api/v1/me/")
    row.refresh_from_db()
    assert row.last_seen_at > first - timedelta(minutes=5)


def test_mis_sesiones_cerrar_otras_y_cerrar_una(worker: Any) -> None:
    phone, desk = APIClient(), APIClient()
    login(phone, "turno")
    login(desk, "turno")
    body = desk.get("/api/v1/me/sessions/").json()
    assert body["count"] == 2
    assert sum(1 for s in body["results"] if s["current"]) == 1
    revoked = desk.post("/api/v1/me/sessions/revoke-others/").json()["revoked"]
    assert revoked == 1
    assert phone.get("/api/v1/me/").status_code == 401
    assert desk.get("/api/v1/me/").status_code == 200
    current = next(s for s in desk.get("/api/v1/me/sessions/").json()["results"] if s["current"])
    assert desk.delete(f"/api/v1/me/sessions/{current['id']}/").status_code == 204
    assert desk.get("/api/v1/me/").status_code == 401


def test_no_se_cierran_sesiones_de_otro_usuario(worker: Any) -> None:
    other = make_user("otro.turno")
    client = APIClient()
    login(client, "otro.turno")
    row_other = UserSession.objects.get(user=other)
    mine = client_for(worker)
    assert mine.delete(f"/api/v1/me/sessions/{row_other.pk}/").status_code == 404


def test_cambio_de_contrasena_conserva_la_sesion_actual_y_revoca_las_demas(worker: Any) -> None:
    phone, desk = APIClient(), APIClient()
    login(phone, "turno")
    login(desk, "turno")
    response = desk.post(
        "/api/v1/auth/password/change/",
        {"current_password": PASSWORD, "new_password": "Otra-Clave-Segura-2027"},
        format="json",
    )
    assert response.status_code == 200
    assert desk.get("/api/v1/me/").status_code == 200
    assert phone.get("/api/v1/me/").status_code == 401
    assert UserSession.objects.filter(user=worker, revoked_at__isnull=True).count() == 1


def test_cambio_de_contrasena_fallido_se_audita(worker: Any) -> None:
    client = client_for(worker)
    response = client.post(
        "/api/v1/auth/password/change/",
        {"current_password": "mala", "new_password": "Otra-Clave-Segura-2027"},
        format="json",
    )
    assert response.status_code == 400
    event = AuditEvent.objects.get(action=AuditEvent.Action.PASSWORD_CHANGE_FAILED)
    assert event.outcome == "failure" and "mala" not in str(event.details)


def test_revocacion_administrativa_exige_permiso_y_motivo(
    corp_a: Any, plant_admin: Any, org: dict[str, Any]
) -> None:
    operator = make_user("op.sesion", "Operario", access=((org["a"], org["plant_a1"]),))
    client = APIClient()
    login(client, "op.sesion")
    url = f"/api/v1/security/users/{operator.public_id}/sessions/"
    viewer = make_user("solo.lectura", "Supervisor", access=((org["a"], None),))
    assert client_for(viewer).post(url, {"reason": "x"}, format="json").status_code == 403
    admin = client_for(plant_admin)
    assert admin.post(url, {}, format="json").status_code == 400
    listed = admin.get(url).json()
    assert listed["count"] == 1 and listed["results"][0]["ip_address"] == "127.0.0.1"
    response = admin.post(url, {"reason": "Equipo extraviado"}, format="json")
    assert response.status_code == 200 and response.json()["revoked"] == 1
    assert client.get("/api/v1/me/").status_code == 401
    row = UserSession.objects.get(user=operator)
    assert row.revoked_by == plant_admin and row.revoke_reason == "Equipo extraviado"
    event = AuditEvent.objects.get(action=AuditEvent.Action.SESSION_REVOKED, outcome="success")
    assert event.details["reason"] == "Equipo extraviado"


def test_lista_administrativa_de_sesiones_respeta_el_alcance(
    corp_a: Any, org: dict[str, Any]
) -> None:
    make_user("op.b", "Operario", access=((org["b"], org["plant_b"]),))
    login(APIClient(), "op.b")
    corp_b = make_user("corp.b2", "Administrador corporativo", access=((org["b"], None),))
    names_a = {
        s["user"]["username"]
        for s in client_for(corp_a).get("/api/v1/security/sessions/").json()["results"]
    }
    names_b = {
        s["user"]["username"]
        for s in client_for(corp_b).get("/api/v1/security/sessions/").json()["results"]
    }
    assert "op.b" not in names_a and "op.b" in names_b
