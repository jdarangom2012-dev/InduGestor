"""API de administración de seguridad: usuarios, roles, asignaciones, escalamiento y alcance."""

import re
from datetime import timedelta
from typing import Any

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.security.models import Role, RoleAssignment, UserSession

from .conftest import PASSWORD, assign, client_for, csrf, login, make_role, make_user

USERS = "/api/v1/security/users/"
ROLES = "/api/v1/security/roles/"
ASSIGNMENTS = "/api/v1/security/assignments/"
NEW_PASSWORD = "Turno-Nuevo-2027!"


def role_id(name: str) -> str:
    return str(Role.objects.get(group__name=name).pk)


@pytest.fixture
def corp_b(org: dict[str, Any]) -> User:
    return make_user("corp.b", "Administrador corporativo", access=((org["b"], None),))


@pytest.fixture
def operator(org: dict[str, Any]) -> User:
    return make_user("operario.a1", "Operario", access=((org["a"], org["plant_a1"]),))


@pytest.fixture
def operator_a2(org: dict[str, Any]) -> User:
    return make_user("operario.a2", "Operario", access=((org["a"], org["plant_a2"]),))


def invite_payload(org: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    data = {
        "username": "Nueva.Supervisora",
        "email": "Nueva@Planta.test",
        "first_name": "Laura",
        "last_name": "Gómez",
        "timezone": "America/Bogota",
        "assignments": [{"role": role_id("Supervisor"), "plant": str(org["plant_a1"].id)}],
    }
    data.update(overrides)
    return data


# --- 401 / 403 / 404 / 200 ---------------------------------------------------------------------


NEW_ROUTES = [
    "/api/v1/me/",
    "/api/v1/me/sessions/",
    USERS,
    ROLES,
    ASSIGNMENTS,
    "/api/v1/security/permissions/",
    "/api/v1/security/sessions/",
    "/api/v1/audit/events/",
    "/api/v1/audit/events/export/?date_from=2027-01-01&date_to=2027-01-02",
]


@pytest.mark.django_db
@pytest.mark.parametrize("url", NEW_ROUTES)
def test_sin_sesion_401(url: str) -> None:
    response = APIClient().get(url, HTTP_X_REQUEST_ID="sin-sesion-0001")
    assert response.status_code == 401
    assert response["X-Request-ID"] == "sin-sesion-0001"
    assert response.json()["code"] == "not_authenticated"


@pytest.mark.parametrize("url", NEW_ROUTES[2:])
def test_sin_permiso_403(url: str, operator: User) -> None:
    response = client_for(operator).get(url)
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"


def test_fuera_de_alcance_404_y_dentro_200(
    corp_a: User, corp_b: User, operator: User, org: dict[str, Any]
) -> None:
    url = f"{USERS}{operator.public_id}/"
    assert client_for(corp_a).get(url).status_code == 200
    assert client_for(corp_b).get(url).status_code == 404
    assert client_for(corp_b).get(f"{USERS}no-es-uuid/").status_code == 400


def test_aislamiento_entre_empresas_en_listas(
    corp_a: User, corp_b: User, operator: User, org: dict[str, Any]
) -> None:
    b_user = make_user("operario.b", "Operario", access=((org["b"], org["plant_b"]),))
    names_a = {u["username"] for u in client_for(corp_a).get(USERS).json()["results"]}
    names_b = {u["username"] for u in client_for(corp_b).get(USERS).json()["results"]}
    assert "operario.a1" in names_a and "operario.b" not in names_a
    assert "operario.b" in names_b and "operario.a1" not in names_b
    rows_b = client_for(corp_b).get(ASSIGNMENTS).json()["results"]
    assert {r["user"]["username"] for r in rows_b} == {"corp.b", "operario.b"}
    assert b_user.public_id


def test_las_respuestas_no_exponen_el_pk_entero(corp_a: User, operator: User) -> None:
    body = client_for(corp_a).get(f"{USERS}{operator.public_id}/").json()
    assert body["id"] == str(operator.public_id)
    assert "pk" not in body and str(operator.pk) != body["id"]


# --- Invitación -----------------------------------------------------------------------------------


def test_invitar_crea_usuario_invitado_con_asignacion_y_correo(
    corp_a: User, org: dict[str, Any], django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        response = client_for(corp_a).post(USERS, invite_payload(org), format="json")
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["username"] == "nueva.supervisora" and body["email"] == "nueva@planta.test"
    assert body["status"] == "invited" and body["roles"] == ["Supervisor"]
    user = User.objects.get(username="nueva.supervisora")
    assert not user.has_usable_password() and not user.is_active
    assert RoleAssignment.objects.filter(user=user, plant=org["plant_a1"]).count() == 1
    assert len(mail.outbox) == 1 and "#/activar?token=" in mail.outbox[0].body
    event = AuditEvent.objects.get(action=AuditEvent.Action.USER_INVITED)
    assert event.outcome == "success" and event.entity_id == str(user.public_id)
    assert event.company_id == org["a"].id and event.plant_id == org["plant_a1"].id


def test_aceptar_invitacion_activa_la_cuenta_una_sola_vez(
    corp_a: User, org: dict[str, Any], api: APIClient, django_capture_on_commit_callbacks: Any
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        client_for(corp_a).post(USERS, invite_payload(org), format="json")
    token = re.search(r"token=(\S+)", mail.outbox[0].body).group(1)  # type: ignore[union-attr]
    csrf_token = csrf(api)
    url = "/api/v1/auth/invitation/accept/"
    ok = api.post(
        url,
        {"token": token, "new_password": NEW_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert ok.status_code == 200, ok.json()
    user = User.objects.get(username="nueva.supervisora")
    assert user.status == "active" and user.activated_at is not None
    again = api.post(
        url,
        {"token": token, "new_password": NEW_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert again.status_code == 400 and again.json()["code"] == "invalid_token"
    assert login(api, "nueva.supervisora", NEW_PASSWORD).status_code == 200
    assert AuditEvent.objects.filter(
        action=AuditEvent.Action.INVITATION_FAILED, outcome="failure"
    ).exists()


def test_invitacion_vencida_no_sirve(
    corp_a: User,
    org: dict[str, Any],
    api: APIClient,
    settings: Any,
    django_capture_on_commit_callbacks: Any,
) -> None:
    with django_capture_on_commit_callbacks(execute=True):
        client_for(corp_a).post(USERS, invite_payload(org), format="json")
    token = re.search(r"token=(\S+)", mail.outbox[0].body).group(1)  # type: ignore[union-attr]
    settings.INVITATION_TIMEOUT = -1
    response = api.post(
        "/api/v1/auth/invitation/accept/",
        {"token": token, "new_password": NEW_PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=csrf(api),
    )
    assert response.status_code == 400


def test_invitar_fuera_del_alcance_se_rechaza_y_no_crea_nada(
    plant_admin: User, org: dict[str, Any]
) -> None:
    payload = invite_payload(
        org, assignments=[{"role": role_id("Supervisor"), "company": str(org["a"].id)}]
    )
    response = client_for(plant_admin).post(USERS, payload, format="json")
    assert response.status_code == 403
    assert not User.objects.filter(username="nueva.supervisora").exists()
    denied = AuditEvent.objects.get(action=AuditEvent.Action.USER_INVITED, outcome="denied")
    assert denied.details["reason_code"] == "scope_exceeded"


def test_invitar_exige_al_menos_una_asignacion(corp_a: User, org: dict[str, Any]) -> None:
    response = client_for(corp_a).post(USERS, invite_payload(org, assignments=[]), format="json")
    assert response.status_code == 400 and "assignments" in response.json()["fields"]


def test_invitar_usuario_duplicado_sin_mayusculas(corp_a: User, org: dict[str, Any]) -> None:
    response = client_for(corp_a).post(USERS, invite_payload(org, username="CORP.A"), format="json")
    assert response.status_code == 400 and "username" in response.json()["fields"]


# --- Escalamiento ---------------------------------------------------------------------------------


def test_admin_de_planta_no_escala_a_corporativo(
    plant_admin: User, operator: User, org: dict[str, Any]
) -> None:
    client = client_for(plant_admin)
    corporate = client.post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Supervisor"),
            "company": str(org["a"].id),
        },
        format="json",
    )
    assert corporate.status_code == 403
    other_plant = client.post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Supervisor"),
            "plant": str(org["plant_a2"].id),
        },
        format="json",
    )
    assert other_plant.status_code == 403
    in_plant = client.post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Supervisor"),
            "plant": str(org["plant_a1"].id),
        },
        format="json",
    )
    assert in_plant.status_code == 201, in_plant.json()


def test_no_se_asigna_un_rol_con_permisos_que_el_admin_no_tiene(
    plant_admin: User, operator: User, org: dict[str, Any]
) -> None:
    make_role("borrador.areas", "organization.delete_area", name="Borrador de áreas")
    response = client_for(plant_admin).post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Borrador de áreas"),
            "plant": str(org["plant_a1"].id),
        },
        format="json",
    )
    assert response.status_code == 403
    event = AuditEvent.objects.get(action=AuditEvent.Action.ASSIGNMENT_CREATED, outcome="denied")
    assert event.details["reason_code"] == "privilege_exceeded"


def test_nadie_se_asigna_roles_a_si_mismo(corp_a: User, org: dict[str, Any]) -> None:
    response = client_for(corp_a).post(
        ASSIGNMENTS,
        {"user": str(corp_a.public_id), "role": role_id("Auditor"), "company": str(org["a"].id)},
        format="json",
    )
    assert response.status_code == 403


def test_admin_de_planta_no_administra_a_quien_tiene_alcance_mayor(
    plant_admin: User, operator: User, org: dict[str, Any]
) -> None:
    assign(operator, "Operario", org["a"], org["plant_a2"])
    client = client_for(plant_admin)
    body = client.get(f"{USERS}{operator.public_id}/").json()
    assert body["capabilities"]["block"] is False
    response = client.post(f"{USERS}{operator.public_id}/block/", {"reason": "x"}, format="json")
    assert response.status_code == 403


def test_asignacion_valida_fechas_y_coherencia(
    corp_a: User, operator: User, org: dict[str, Any]
) -> None:
    client = client_for(corp_a)
    now = timezone.now()
    bad = client.post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Supervisor"),
            "plant": str(org["plant_a1"].id),
            "valid_from": now.isoformat(),
            "valid_until": (now - timedelta(days=1)).isoformat(),
        },
        format="json",
    )
    assert bad.status_code == 400 and "valid_until" in bad.json()["fields"]
    mixed = client.post(
        ASSIGNMENTS,
        {
            "user": str(operator.public_id),
            "role": role_id("Supervisor"),
            "company": str(org["b"].id),
            "plant": str(org["plant_a1"].id),
        },
        format="json",
    )
    assert mixed.status_code == 400


def test_retirar_asignacion_exige_motivo_y_se_audita(
    corp_a: User, operator: User, org: dict[str, Any]
) -> None:
    row = RoleAssignment.objects.get(user=operator)
    client = client_for(corp_a)
    url = f"{ASSIGNMENTS}{row.pk}/revoke/"
    assert client.post(url, {}, format="json").status_code == 400
    response = client.post(url, {"reason": "Cambio de área"}, format="json")
    assert response.status_code == 200 and response.json()["status"] == "revoked"
    event = AuditEvent.objects.get(action=AuditEvent.Action.ASSIGNMENT_REVOKED)
    assert event.details["reason"] == "Cambio de área"
    assert event.changes["status"] == {"before": "active", "after": "revoked"}


def test_filtros_de_asignaciones(corp_a: User, operator: User, org: dict[str, Any]) -> None:
    client = client_for(corp_a)
    rows = client.get(ASSIGNMENTS, {"plant": str(org["plant_a1"].id), "effective": "true"}).json()
    assert {r["user"]["username"] for r in rows["results"]} == {"operario.a1"}
    assert client.get(ASSIGNMENTS, {"status": "otra"}).status_code == 400
    assert client.get(ASSIGNMENTS, {"ordering": "password"}).status_code == 400


# --- Bloqueo --------------------------------------------------------------------------------------


def test_bloquear_revoca_todas_las_sesiones_y_rechaza_la_siguiente_solicitud(
    corp_a: User, operator: User, org: dict[str, Any]
) -> None:
    first, second = APIClient(), APIClient()
    assert login(first, "operario.a1").status_code == 200
    assert login(second, "operario.a1").status_code == 200
    assert first.get("/api/v1/me/").status_code == 200
    response = client_for(corp_a).post(
        f"{USERS}{operator.public_id}/block/", {"reason": "Retiro de la empresa"}, format="json"
    )
    assert response.status_code == 200 and response.json()["status"] == "blocked"
    assert not UserSession.objects.filter(user=operator, revoked_at__isnull=True).exists()
    assert first.get("/api/v1/me/").status_code == 401
    assert second.get("/api/v1/companies/").status_code == 401
    operator.refresh_from_db()
    assert operator.blocked_by == corp_a and operator.block_reason == "Retiro de la empresa"
    event = AuditEvent.objects.get(action=AuditEvent.Action.USER_BLOCKED)
    assert event.details["sessions_revoked"] == 2


def test_bloqueo_exige_motivo_y_desbloqueo_vuelve_a_activo(corp_a: User, operator: User) -> None:
    client = client_for(corp_a)
    url = f"{USERS}{operator.public_id}/"
    assert client.post(f"{url}block/", {"reason": ""}, format="json").status_code == 400
    assert client.post(f"{url}block/", {"reason": "Prueba"}, format="json").status_code == 200
    assert client.post(f"{url}block/", {"reason": "Otra vez"}, format="json").status_code == 403
    response = client.post(f"{url}unblock/", {"reason": "Regresa"}, format="json")
    assert response.status_code == 200 and response.json()["status"] == "active"
    assert login(APIClient(), "operario.a1").status_code == 200


def test_editar_usuario_registra_cambios(corp_a: User, operator: User) -> None:
    response = client_for(corp_a).patch(
        f"{USERS}{operator.public_id}/",
        {"first_name": "Mario", "email": "MARIO@planta.test", "username": "otro"},
        format="json",
    )
    assert response.status_code == 200
    operator.refresh_from_db()
    assert operator.email == "mario@planta.test" and operator.username == "operario.a1"
    event = AuditEvent.objects.get(action=AuditEvent.Action.USER_UPDATED)
    assert event.changes["email"]["after"] == "mario@planta.test"


def test_no_se_administra_la_propia_cuenta_desde_administracion(corp_a: User) -> None:
    client = client_for(corp_a)
    url = f"{USERS}{corp_a.public_id}/block/"
    assert client.post(url, {"reason": "x"}, format="json").status_code == 403


# --- Roles ----------------------------------------------------------------------------------------


def test_crear_rol_con_permisos_propios(corp_a: User) -> None:
    client = client_for(corp_a)
    response = client.post(
        ROLES,
        {
            "code": "lector-planta",
            "name": "Lector de planta",
            "description": "Solo lectura",
            "permissions": ["organization.view_plant", "organization.view_area"],
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    assert response.json()["permissions"] == ["organization.view_area", "organization.view_plant"]
    assert AuditEvent.objects.filter(action=AuditEvent.Action.ROLE_CREATED).exists()
    denied = client.post(
        ROLES,
        {"code": "borrar", "name": "Borrar", "permissions": ["organization.delete_company"]},
        format="json",
    )
    assert denied.status_code == 403
    unknown = client.post(
        ROLES, {"code": "x", "name": "X", "permissions": ["auth.add_user"]}, format="json"
    )
    assert unknown.status_code == 400


def test_permisos_de_rol_del_sistema_solo_el_superusuario(
    corp_a: User, admin_client: APIClient
) -> None:
    url = f"{ROLES}{role_id('Supervisor')}/"
    body = {"permissions": ["organization.view_company"], "reason": "Ajuste"}
    assert client_for(corp_a).patch(url, body, format="json").status_code == 403
    assert admin_client.patch(url, {"permissions": []}, format="json").status_code == 400
    response = admin_client.patch(url, body, format="json")
    assert response.status_code == 200 and response.json()["permissions"] == [
        "organization.view_company"
    ]
    event = AuditEvent.objects.get(
        action=AuditEvent.Action.ROLE_PERMISSIONS_CHANGED, outcome="success"
    )
    assert event.details["reason"] == "Ajuste"
    assert "organization.view_plant" in event.changes["permissions"]["before"]


def test_cambio_de_permisos_es_transaccional(admin_client: APIClient) -> None:
    role = make_role("transaccional", "organization.view_plant")
    response = admin_client.patch(
        f"{ROLES}{role.pk}/",  # type: ignore[attr-defined]
        {"permissions": ["organization.view_area", "no.existe"], "reason": "x"},
        format="json",
    )
    assert response.status_code == 400
    assert Role.objects.get(code="transaccional").group.permissions.count() == 1


def test_rol_usado_fuera_del_alcance_no_se_modifica(
    corp_a: User, corp_b: User, org: dict[str, Any]
) -> None:
    role = make_role("compartido", "organization.view_plant", name="Compartido")
    make_user("x.b", "Compartido", access=((org["b"], None),))
    response = client_for(corp_a).patch(
        f"{ROLES}{role.pk}/",
        {"description": "Cambio"},
        format="json",  # type: ignore[attr-defined]
    )
    assert response.status_code == 403


def test_rol_con_asignaciones_no_se_elimina(admin_client: APIClient, org: dict[str, Any]) -> None:
    role = make_role("usado", "organization.view_plant", name="Usado")
    make_user("con.rol", "Usado", access=((org["a"], None),))
    url = f"{ROLES}{role.pk}/"  # type: ignore[attr-defined]
    assert admin_client.delete(url, {"reason": "x"}, format="json").status_code == 403
    libre = make_role("libre", name="Libre")
    assert (
        admin_client.delete(
            f"{ROLES}{libre.pk}/", {"reason": "Ya no se usa"}, format="json"
        ).status_code
        == 204
    )  # type: ignore[attr-defined]
    sistema = f"{ROLES}{role_id('Operario')}/"
    assert admin_client.delete(sistema, {"reason": "x"}, format="json").status_code == 403


def test_catalogo_de_permisos(corp_a: User) -> None:
    body = client_for(corp_a).get("/api/v1/security/permissions/").json()
    codes = {p["code"]: p["scope_level"] for p in body["results"]}
    assert codes["security.manage_roles"] == "company"
    assert codes["organization.add_company"] == "superuser"
    assert codes["organization.view_plant"] == "plant"
    assert not any(code.startswith("auth.") for code in codes)


# --- Menús por rol --------------------------------------------------------------------------------


def test_capacidades_por_perfil(corp_a: User, plant_admin: User, operator: User) -> None:
    caps = {
        name: client_for(user).get("/api/v1/me/").json()["capabilities"]
        for name, user in (("corp", corp_a), ("planta", plant_admin), ("op", operator))
    }
    assert caps["corp"]["manage_roles"] and caps["corp"]["export_audit"]
    assert caps["planta"]["manage_users"] and not caps["planta"]["manage_roles"]
    assert not caps["planta"]["export_audit"]
    assert not any(v for k, v in caps["op"].items() if k != "view_organization")


@pytest.mark.django_db
def test_login_tras_invitacion_no_revela_estado(api: APIClient) -> None:
    user = make_user("estado.oculto")
    User.objects.filter(pk=user.pk).update(status="invited", is_active=False)
    assert login(api, "estado.oculto", PASSWORD).json()["code"] == "invalid_credentials"
