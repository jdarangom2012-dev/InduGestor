"""Contexto activo, árbol organizacional, catálogos y flujo completo (E2E de API)."""

import uuid
from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.organization.models import Area

from .conftest import client_for, make_user


def test_contexto_por_defecto_y_cambio_auditado(viewer: Any, org: dict[str, Any]) -> None:
    client = client_for(viewer)
    context = client.get("/api/v1/me/context/").json()
    assert {c["code"] for c in context["companies"]} == {"EMP-A", "EMP-B"}
    assert context["company"]["code"] == "EMP-A"
    assert {"country", "timezone"} <= set(context["company"])
    assert context["plant"]["code"] in {"P1", "P2"}
    assert "organization.view_company" in context["permissions"]

    response = client.put(
        "/api/v1/me/context/",
        {"company": str(org["b"].id), "plant": str(org["plant_b"].id)},
        format="json",
    )
    assert response.status_code == 200
    assert response.json()["plant"]["timezone"] == "America/Mexico_City"
    event = AuditEvent.objects.get(action=AuditEvent.Action.CONTEXT_CHANGED)
    assert event.plant_id == org["plant_b"].id
    assert client.get("/api/v1/me/context/").json()["company"]["code"] == "EMP-B"


def test_contexto_rechaza_planta_ajena_o_de_otra_empresa(corp_a: Any, org: dict[str, Any]) -> None:
    client = client_for(corp_a)
    response = client.put("/api/v1/me/context/", {"company": str(org["b"].id)}, format="json")
    assert response.status_code == 400
    assert "company" in response.json()["fields"]
    response = client.put(
        "/api/v1/me/context/",
        {"company": str(org["a"].id), "plant": str(org["plant_b"].id)},
        format="json",
    )
    assert response.status_code == 400
    assert "plant" in response.json()["fields"]


def test_contexto_excluye_plantas_inactivas(
    admin_client: APIClient, corp_a: Any, org: dict[str, Any]
) -> None:
    admin_client.post(
        f"/api/v1/plants/{org['plant_a2'].id}/deactivate/", {"reason": "Cierre"}, format="json"
    )
    context = client_for(corp_a).get("/api/v1/me/context/").json()
    assert [p["code"] for p in context["plants"]] == ["P1"]


def test_arbol_completo_y_aislado(
    corp_a: Any, org: dict[str, Any], django_assert_max_num_queries: Any
) -> None:
    Area.objects.create(
        plant=org["plant_a1"], parent=org["area_a"], code="H", name="Hija", sort_order=1
    )
    client = client_for(corp_a)
    with django_assert_max_num_queries(14):  # constante: sesión, permisos, alcance y 5 niveles
        tree = client.get("/api/v1/organization/tree/").json()["companies"]
    assert [c["code"] for c in tree] == ["EMP-A"]
    plant = next(p for p in tree[0]["sites"][0]["plants"] if p["code"] == "P1")
    area = plant["areas"][0]
    assert area["code"] == "PROD"
    assert [line["code"] for line in area["lines"]] == ["L1"]
    assert [child["code"] for child in area["children"]] == ["H"]
    assert client.get(f"/api/v1/organization/tree/?company={org['b'].id}").status_code == 404
    only = client.get(f"/api/v1/organization/tree/?plant={org['plant_a1'].id}").json()["companies"]
    assert [p["code"] for p in only[0]["sites"][0]["plants"]] == ["P1"]


def test_catalogos(admin_client: APIClient) -> None:
    body = admin_client.get("/api/v1/organization/catalogs/").json()
    assert "CO" in body["countries"] and len(body["countries"]) == 249
    assert "America/Bogota" in body["timezones"]


@pytest.mark.django_db
def test_flujo_completo_empresa_sede_planta_area_linea_turno() -> None:
    """E2E de API: el superusuario crea empresa y sede; su administrador corporativo, el resto."""
    from apps.organization.models import Company

    root = client_for(make_user("raiz.e2e", superuser=True))
    response = root.post(
        "/api/v1/companies/",
        {
            "code": "E2E",
            "legal_name": "E2E S.A.S.",
            "trade_name": "E2E",
            "tax_id": "1",
            "country": "CO",
            "timezone": "America/Bogota",
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    company = response.json()
    user = make_user(
        "e2e", "Administrador corporativo", access=((Company.objects.get(code="E2E"), None),)
    )
    client = client_for(user)

    def post(url: str, data: dict[str, Any], client: Any = client) -> dict[str, Any]:
        response = client.post(url, data, format="json")
        assert response.status_code == 201, (url, response.json())
        return response.json()

    site = post(
        "/api/v1/sites/",
        {"company": company["id"], "code": "S1", "name": "Sede", "city": "C"},
        root,
    )
    plant = post("/api/v1/plants/", {"site": site["id"], "code": "P1", "name": "Planta"})
    parent = post("/api/v1/areas/", {"plant": plant["id"], "code": "PROD", "name": "Producción"})
    child = post(
        "/api/v1/areas/",
        {"plant": plant["id"], "parent": parent["id"], "code": "MEZ", "name": "Mezcla"},
    )
    line = post(
        "/api/v1/lines/",
        {
            "area": child["id"],
            "code": "L1",
            "name": "Línea",
            "nominal_capacity": "100",
            "capacity_unit": "kg/h",
        },
    )
    post(
        "/api/v1/shifts/",
        {
            "plant": plant["id"],
            "code": "T1",
            "name": "Día",
            "start_time": "06:00",
            "end_time": "18:00",
            "effective_from": "2027-01-01",
        },
    )
    post(
        "/api/v1/shifts/",
        {
            "plant": plant["id"],
            "code": "T2",
            "name": "Noche",
            "start_time": "18:00",
            "end_time": "06:00",
            "effective_from": "2027-01-01",
        },
    )
    tree = client.get(f"/api/v1/organization/tree/?plant={plant['id']}").json()["companies"]
    node = tree[0]["sites"][0]["plants"][0]["areas"][0]["children"][0]["lines"][0]
    assert node["id"] == line["id"]
    assert client.get(f"/api/v1/shifts/?plant={plant['id']}").json()["count"] == 2
    created = AuditEvent.objects.filter(action=AuditEvent.Action.ORG_CREATED, actor=user)
    # Planta, 2 áreas, línea y 2 turnos (empresa y sede las creó el superusuario).
    assert created.count() == 6
    assert set(created.values_list("company_id", flat=True)) == {uuid.UUID(company["id"])}
