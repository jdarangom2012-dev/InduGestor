"""Autenticación (401), permisos (403), aislamiento entre empresas (404) y auditoría de rechazos."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.organization.models import Company

from .conftest import client_for, login, make_role, make_user

ERROR_KEYS = {"code", "message", "fields", "correlation_id"}
ENDPOINTS = ["companies", "sites", "plants", "areas", "lines", "shifts"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url", [*ENDPOINTS, "organization/tree", "organization/catalogs", "me/context"]
)
def test_sin_sesion_responde_401(url: str) -> None:
    response = APIClient().get(f"/api/v1/{url}/", HTTP_X_REQUEST_ID="anonimo-0001")
    assert response.status_code == 401
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "not_authenticated"
    assert body["correlation_id"] == "anonimo-0001"
    assert response["X-Request-ID"] == "anonimo-0001"


@pytest.mark.django_db
def test_usuario_sin_permiso_de_lectura_recibe_403(org: dict[str, Any]) -> None:
    client = client_for(make_user("sin.rol", access=((org["a"], None),)))
    for url in ENDPOINTS:
        response = client.get(f"/api/v1/{url}/")
        assert response.status_code == 403, url
        assert response.json()["code"] == "permission_denied"


@pytest.mark.django_db
def test_escrituras_exigen_csrf(corp_a: Any, org: dict[str, Any]) -> None:
    client = APIClient(enforce_csrf_checks=True)
    login(client, corp_a.username)
    response = client.patch(f"/api/v1/companies/{org['a'].id}/", {"trade_name": "X"}, format="json")
    assert response.status_code == 403
    assert response.json()["code"] in {"permission_denied", "csrf_failed"}


# --- Aislamiento entre empresas ----------------------------------------------------------------


def codes(response: Any) -> set[str]:
    return {item["code"] for item in response.json()["results"]}


def test_aislamiento_de_listados(corp_a: Any, org: dict[str, Any]) -> None:
    client = client_for(corp_a)
    assert codes(client.get("/api/v1/companies/")) == {"EMP-A"}
    sites = client.get("/api/v1/sites/").json()["results"]
    assert {s["company"] for s in sites} == {str(org["a"].id)}
    assert codes(client.get(f"/api/v1/sites/?company={org['b'].id}")) == set()
    plants = client.get("/api/v1/plants/").json()["results"]
    assert {p["company"] for p in plants} == {str(org["a"].id)}
    areas = client.get("/api/v1/areas/").json()["results"]
    assert {a["company"] for a in areas} == {str(org["a"].id)}


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("companies", "b"),
        ("sites", "site_b"),
        ("plants", "plant_b"),
        ("areas", "area_b"),
    ],
)
def test_objetos_de_otra_empresa_no_existen_para_el_usuario(
    corp_a: Any, org: dict[str, Any], url: str, key: str
) -> None:
    client = client_for(corp_a)
    obj = org[key]
    for method, path in [
        ("get", f"/api/v1/{url}/{obj.id}/"),
        ("patch", f"/api/v1/{url}/{obj.id}/"),
        ("delete", f"/api/v1/{url}/{obj.id}/"),
        ("post", f"/api/v1/{url}/{obj.id}/deactivate/"),
        ("get", f"/api/v1/{url}/{obj.id}/history/"),
    ]:
        response = getattr(client, method)(path, {"reason": "prueba de aislamiento"}, format="json")
        assert response.status_code == 404, (method, path)
        assert response.json()["code"] == "not_found"


def test_no_se_crean_hijos_bajo_un_padre_de_otra_empresa(corp_a: Any, org: dict[str, Any]) -> None:
    client = client_for(corp_a)
    foreign = org["b"].sites.get()
    response = client.post(
        "/api/v1/plants/",
        {"site": str(foreign.id), "code": "INTRUSA", "name": "X"},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["fields"]["site"] == ["No existe o no tienes acceso."]
    assert not foreign.plants.filter(code="INTRUSA").exists()


# --- Permisos de modificación ------------------------------------------------------------------


def test_usuario_restringido_recibe_403_al_modificar_otra_empresa(
    viewer: Any, org: dict[str, Any]
) -> None:
    """Demostración: ve la empresa B (solo lectura) e intenta modificarla."""
    client = client_for(viewer)
    assert client.get(f"/api/v1/companies/{org['b'].id}/").status_code == 200
    response = client.patch(
        f"/api/v1/companies/{org['b'].id}/", {"trade_name": "Hackeada"}, format="json"
    )
    assert response.status_code == 403
    assert response.json()["code"] == "permission_denied"
    org["b"].refresh_from_db()
    assert org["b"].trade_name == "Empresa B"
    event = AuditEvent.objects.get(action=AuditEvent.Action.ORG_DENIED)
    assert event.actor == viewer
    assert event.entity_id == str(org["b"].id)
    assert event.company_id == org["b"].id
    assert event.details["result"] == "denied"
    assert event.details["operation"] == "update"


def test_administrador_corporativo_gestiona_su_empresa(corp_a: Any, org: dict[str, Any]) -> None:
    client = client_for(corp_a)
    assert (
        client.patch(
            f"/api/v1/companies/{org['a'].id}/", {"trade_name": "A2"}, format="json"
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/plants/",
        {"site": str(org["site_a"].id), "code": "P9", "name": "Nueva"},
        format="json",
    )
    assert response.status_code == 201
    # No puede crear empresas (add_company reservado).
    response = client.post(
        "/api/v1/companies/",
        {
            "code": "Z",
            "legal_name": "Z",
            "trade_name": "Z",
            "tax_id": "1",
            "country": "CO",
            "timezone": "UTC",
        },
        format="json",
    )
    assert response.status_code == 403


def test_crear_empresas_queda_reservado_al_superusuario(org: dict[str, Any]) -> None:
    """add_company ya no se otorga por permisos individuales ni por roles (Sprint 02)."""
    from django.contrib.auth.models import Permission

    make_role("creador", "organization.add_company", "organization.view_company")
    user = make_user("creador", "creador", "Administrador corporativo", access=((org["a"], None),))
    user.user_permissions.add(Permission.objects.get(codename="add_company"))
    client = client_for(user)
    response = client.post(
        "/api/v1/companies/",
        {
            "code": "NUEVA",
            "legal_name": "N",
            "trade_name": "N",
            "tax_id": "1",
            "country": "CO",
            "timezone": "UTC",
        },
        format="json",
    )
    assert response.status_code == 403
    assert not Company.objects.filter(code="NUEVA").exists()


def test_administrador_de_planta_solo_modifica_su_planta(
    plant_admin: Any, org: dict[str, Any]
) -> None:
    client = client_for(plant_admin)
    # Ve su planta y, en solo lectura, su sede y su empresa; no ve la otra planta.
    assert codes(client.get("/api/v1/plants/")) == {"P1"}
    assert codes(client.get("/api/v1/companies/")) == {"EMP-A"}
    assert client.get(f"/api/v1/plants/{org['plant_a2'].id}/").status_code == 404
    company = client.get(f"/api/v1/companies/{org['a'].id}/").json()
    assert company["capabilities"]["change"] is False
    assert (
        client.patch(
            f"/api/v1/companies/{org['a'].id}/", {"trade_name": "X"}, format="json"
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/api/v1/sites/{org['site_a'].id}/", {"name": "X"}, format="json").status_code
        == 403
    )
    # Puede modificar su planta y crear áreas, líneas y turnos en ella.
    assert (
        client.patch(
            f"/api/v1/plants/{org['plant_a1'].id}/", {"name": "Planta 1"}, format="json"
        ).status_code
        == 200
    )
    response = client.post(
        "/api/v1/areas/",
        {"plant": str(org["plant_a1"].id), "code": "ENV", "name": "Envasado"},
        format="json",
    )
    assert response.status_code == 201
    # No puede crear plantas.
    response = client.post(
        "/api/v1/plants/", {"site": str(org["site_a"].id), "code": "P9", "name": "X"}, format="json"
    )
    assert response.status_code == 403


def test_lectura_sin_gestion_no_modifica(viewer: Any, org: dict[str, Any]) -> None:
    client = client_for(viewer)
    item = client.get(f"/api/v1/lines/{org['line_a'].id}/").json()
    assert item["capabilities"] == {"change": False, "change_status": False, "delete": False}
    for method, path, data in [
        ("post", "/api/v1/areas/", {"plant": str(org["plant_a1"].id), "code": "X", "name": "X"}),
        ("patch", f"/api/v1/lines/{org['line_a'].id}/", {"name": "X"}),
        ("post", f"/api/v1/lines/{org['line_a'].id}/deactivate/", {"reason": "sin permiso"}),
        ("delete", f"/api/v1/shifts/{org['shift_a'].id}/", None),
    ]:
        response = getattr(client, method)(path, data, format="json")
        assert response.status_code == 403, (method, path)
        assert set(response.json()) == ERROR_KEYS


def test_cambio_de_estado_requiere_permiso_especifico(org: dict[str, Any]) -> None:

    # Un rol propio con manage_plant pero sin deactivate_structure, en toda la empresa A.
    make_role("gestor", "organization.view_productionline", "organization.manage_plant")
    user = make_user("gestor", "gestor", access=((org["a"], None),))
    client = client_for(user)
    url = f"/api/v1/lines/{org['line_a'].id}/"
    assert client.patch(url, {"name": "Editada"}, format="json").status_code == 200
    assert (
        client.post(f"{url}deactivate/", {"reason": "parada larga"}, format="json").status_code
        == 403
    )


def test_superusuario_ve_todas_las_empresas(admin_client: APIClient, org: dict[str, Any]) -> None:
    assert codes(admin_client.get("/api/v1/companies/")) == {"EMP-A", "EMP-B"}
    assert Company.objects.count() == 2
