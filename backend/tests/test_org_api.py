"""CRUD, unicidad, jerarquía, filtros, ordenamiento y paginación de los maestros."""

from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.organization.models import Area, Company, Plant, ProductionLine, Site

ERROR_KEYS = {"code", "message", "fields", "correlation_id"}


def company_payload(code: str = "NUEVA", **extra: Any) -> dict[str, Any]:
    return {
        "code": code,
        "legal_name": "Nueva Empresa S.A.S.",
        "trade_name": "Nueva",
        "tax_id": "900123",
        "country": "co",
        "timezone": "America/Bogota",
        **extra,
    }


# --- Empresa -----------------------------------------------------------------------------------


def test_crear_empresa_normaliza_y_audita(admin_client: APIClient) -> None:
    response = admin_client.post("/api/v1/companies/", company_payload(), format="json")
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["country"] == "CO"
    assert body["is_active"] is True
    assert body["created_by"] == "raiz"
    assert body["capabilities"] == {"change": True, "change_status": True, "delete": True}
    event = AuditEvent.objects.get(action=AuditEvent.Action.ORG_CREATED, entity_id=body["id"])
    assert event.entity_type == "company"
    assert str(event.company_id) == body["id"]
    assert event.details["values"]["code"] == "NUEVA"
    assert event.details["correlation_id"] == response["X-Request-ID"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("country", "XX"), ("timezone", "Marte/Base"), ("code", "con espacio"), ("code", "")],
)
def test_empresa_rechaza_valores_invalidos(admin_client: APIClient, field: str, value: str) -> None:
    response = admin_client.post(
        "/api/v1/companies/", company_payload(**{field: value}), format="json"
    )
    assert response.status_code == 400
    body = response.json()
    assert set(body) == ERROR_KEYS
    assert body["code"] == "validation_error"
    assert field in body["fields"]


def test_codigo_de_empresa_unico_sin_distinguir_mayusculas(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    response = admin_client.post("/api/v1/companies/", company_payload("emp-a"), format="json")
    assert response.status_code == 400
    assert response.json()["fields"]["code"] == ["Ya existe una empresa con este código."]


def test_editar_empresa_registra_cambios(admin_client: APIClient, org: dict[str, Any]) -> None:
    company = org["a"]
    response = admin_client.patch(
        f"/api/v1/companies/{company.id}/", {"trade_name": "Empresa A Renombrada"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["updated_by"] == "raiz"
    event = AuditEvent.objects.get(action=AuditEvent.Action.ORG_UPDATED, entity_id=str(company.id))
    assert event.details["changes"] == {"trade_name": ["Empresa A", "Empresa A Renombrada"]}


# --- Unicidad por ámbito -----------------------------------------------------------------------


def test_mismo_codigo_de_sede_en_otra_empresa_es_valido(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    # S1 existe en A y en B: el código es único solo dentro de la empresa.
    response = admin_client.post(
        "/api/v1/sites/",
        {"company": str(org["a"].id), "code": "s1", "name": "Otra", "city": "X"},
        format="json",
    )
    assert response.status_code == 400
    assert "code" in response.json()["fields"]
    response = admin_client.post(
        "/api/v1/sites/",
        {"company": str(org["a"].id), "code": "S2", "name": "Sede Dos", "city": "X"},
        format="json",
    )
    assert response.status_code == 201
    # Hereda país y zona horaria de la empresa como valor inicial.
    assert response.json()["country"] == "CO"
    assert response.json()["timezone"] == "America/Bogota"


@pytest.mark.parametrize(
    ("url", "payload_fn"),
    [
        ("/api/v1/plants/", lambda o: {"site": str(o["site_a"].id), "code": "p1", "name": "X"}),
        ("/api/v1/areas/", lambda o: {"plant": str(o["plant_a1"].id), "code": "prod", "name": "X"}),
        ("/api/v1/lines/", lambda o: {"area": str(o["area_a"].id), "code": "l1", "name": "X"}),
        (
            "/api/v1/shifts/",
            lambda o: {
                "plant": str(o["plant_a1"].id),
                "code": "t1",
                "name": "X",
                "start_time": "14:00",
                "end_time": "22:00",
                "effective_from": "2027-01-01",
            },
        ),
    ],
)
def test_codigo_duplicado_en_su_ambito(
    admin_client: APIClient, org: dict[str, Any], url: str, payload_fn: Any
) -> None:
    response = admin_client.post(url, payload_fn(org), format="json")
    assert response.status_code == 400, response.json()
    assert "code" in response.json()["fields"]


def test_linea_con_codigo_repetido_en_otra_area_de_la_misma_planta(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    other = Area.objects.create(plant=org["plant_a1"], code="ENV", name="Envasado")
    response = admin_client.post(
        "/api/v1/lines/", {"area": str(other.id), "code": "L1", "name": "Copia"}, format="json"
    )
    assert response.status_code == 400
    assert response.json()["fields"]["code"] == [
        "Ya existe una línea con este código en la planta."
    ]


def test_mismo_codigo_de_linea_en_otra_planta_es_valido(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    area = Area.objects.create(plant=org["plant_a2"], code="PROD", name="Producción 2")
    response = admin_client.post(
        "/api/v1/lines/", {"area": str(area.id), "code": "L1", "name": "Línea"}, format="json"
    )
    assert response.status_code == 201
    assert response.json()["plant"] == str(org["plant_a2"].id)


# --- Jerarquía ---------------------------------------------------------------------------------


def test_planta_hereda_zona_de_la_sede_y_no_cambia_de_sede(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    response = admin_client.post(
        "/api/v1/plants/",
        {"site": str(org["site_a"].id), "code": "P3", "name": "Tres"},
        format="json",
    )
    assert response.status_code == 201
    plant = response.json()
    assert plant["timezone"] == "America/Bogota"
    assert plant["company"] == str(org["a"].id)
    other_site = Site.objects.create(
        company=org["a"], code="S9", name="Nueve", city="C", country="CO", timezone="UTC"
    )
    response = admin_client.patch(
        f"/api/v1/plants/{plant['id']}/", {"site": str(other_site.id)}, format="json"
    )
    assert response.status_code == 400
    assert "site" in response.json()["fields"]


def test_area_superior_debe_ser_de_la_misma_planta(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    response = admin_client.post(
        "/api/v1/areas/",
        {
            "plant": str(org["plant_a2"].id),
            "parent": str(org["area_a"].id),
            "code": "X",
            "name": "X",
        },
        format="json",
    )
    assert response.status_code == 400
    assert "parent" in response.json()["fields"]


def test_deteccion_de_ciclos_entre_areas(admin_client: APIClient, org: dict[str, Any]) -> None:
    root = org["area_a"]
    child = Area.objects.create(plant=root.plant, parent=root, code="H1", name="Hija")
    grandchild = Area.objects.create(plant=root.plant, parent=child, code="N1", name="Nieta")
    for parent in (root, child, grandchild):
        response = admin_client.patch(
            f"/api/v1/areas/{root.id}/", {"parent": str(parent.id)}, format="json"
        )
        assert response.status_code == 400, parent.code
        assert "parent" in response.json()["fields"]
    # Mover una hoja a la raíz y volver a anidar es válido.
    response = admin_client.patch(
        f"/api/v1/areas/{grandchild.id}/", {"parent": None}, format="json"
    )
    assert response.status_code == 200
    response = admin_client.patch(
        f"/api/v1/areas/{grandchild.id}/", {"parent": str(root.id)}, format="json"
    )
    assert response.status_code == 200


def test_linea_solo_se_mueve_dentro_de_su_planta(
    admin_client: APIClient, org: dict[str, Any]
) -> None:
    line = org["line_a"]
    same = Area.objects.create(plant=line.plant, code="ENV", name="Envasado")
    other = Area.objects.create(plant=org["plant_a2"], code="ENV", name="Envasado")
    assert (
        admin_client.patch(
            f"/api/v1/lines/{line.id}/", {"area": str(same.id)}, format="json"
        ).status_code
        == 200
    )
    response = admin_client.patch(
        f"/api/v1/lines/{line.id}/", {"area": str(other.id)}, format="json"
    )
    assert response.status_code == 400
    assert "area" in response.json()["fields"]


def test_capacidad_nominal_decimal_con_unidad(admin_client: APIClient, org: dict[str, Any]) -> None:
    url = f"/api/v1/lines/{org['line_a'].id}/"
    response = admin_client.patch(url, {"nominal_capacity": "1250.5"}, format="json")
    assert response.status_code == 400
    assert "capacity_unit" in response.json()["fields"]
    response = admin_client.patch(
        url, {"nominal_capacity": "1250.5", "capacity_unit": "kg/h"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["nominal_capacity"] == "1250.5000"
    response = admin_client.patch(url, {"nominal_capacity": "-1"}, format="json")
    assert response.status_code == 400


# --- Filtros, búsqueda, ordenamiento y paginación ----------------------------------------------


def make_sites(company: Company, count: int) -> None:
    Site.objects.bulk_create(
        Site(
            company=company,
            code=f"X{i:02}",
            name=f"Sede {i:02}",
            city="C",
            country="CO",
            timezone="UTC",
        )
        for i in range(count)
    )


def test_paginacion_del_servidor(admin_client: APIClient, org: dict[str, Any]) -> None:
    make_sites(org["a"], 30)
    response = admin_client.get(f"/api/v1/sites/?company={org['a'].id}&page_size=10&page=2")
    body = response.json()
    assert response.status_code == 200
    assert body["count"] == 31
    assert body["page"] == 2
    assert body["page_size"] == 10
    assert body["total_pages"] == 4
    assert len(body["results"]) == 10
    assert admin_client.get("/api/v1/sites/?page=99").status_code == 404
    capped = admin_client.get("/api/v1/sites/?page_size=500").json()
    assert capped["page_size"] == 100


def test_filtro_por_padre_estado_y_busqueda(admin_client: APIClient, org: dict[str, Any]) -> None:
    make_sites(org["a"], 3)
    Site.objects.filter(code="X01").update(is_active=False)
    ids = lambda r: {item["code"] for item in r.json()["results"]}
    assert ids(admin_client.get(f"/api/v1/sites/?company={org['b'].id}")) == {"S1"}
    assert ids(admin_client.get(f"/api/v1/sites/?company={org['a'].id}&is_active=false")) == {"X01"}
    assert ids(admin_client.get("/api/v1/sites/?search=sede 02")) == {"X02"}
    assert ids(admin_client.get(f"/api/v1/plants/?site={org['site_a'].id}")) == {"P1", "P2"}
    assert ids(admin_client.get(f"/api/v1/areas/?plant={org['plant_b'].id}")) == {"PROD"}
    assert ids(admin_client.get(f"/api/v1/lines/?area={org['area_a'].id}")) == {"L1"}
    child = Area.objects.create(plant=org["plant_a1"], parent=org["area_a"], code="H", name="Hija")
    assert ids(admin_client.get(f"/api/v1/areas/?parent={org['area_a'].id}")) == {child.code}
    assert ids(admin_client.get(f"/api/v1/areas/?plant={org['plant_a1'].id}&root=true")) == {"PROD"}


def test_ordenamiento_permitido_y_rechazado(admin_client: APIClient, org: dict[str, Any]) -> None:
    make_sites(org["a"], 3)
    codes = [s["code"] for s in admin_client.get("/api/v1/sites/?ordering=-code").json()["results"]]
    assert codes == sorted(codes, reverse=True)
    response = admin_client.get("/api/v1/sites/?ordering=tax_id")
    assert response.status_code == 400
    assert "ordering" in response.json()["fields"]


@pytest.mark.parametrize("query", ["company=no-es-uuid", "is_active=quizas", "plant=123"])
def test_filtros_invalidos_responden_validacion(admin_client: APIClient, query: str) -> None:
    response = admin_client.get(
        f"/api/v1/sites/?{query}" if "plant" not in query else f"/api/v1/areas/?{query}"
    )
    assert response.status_code == 400
    assert response.json()["code"] == "validation_error"


def test_turnos_por_fecha(admin_client: APIClient, org: dict[str, Any]) -> None:
    shift = org["shift_a"]
    shift.effective_to = shift.effective_from.replace(month=6, day=30)
    shift.save()
    assert admin_client.get("/api/v1/shifts/?date=2027-03-01").json()["count"] == 1
    assert admin_client.get("/api/v1/shifts/?date=2027-07-01").json()["count"] == 0
    assert admin_client.get("/api/v1/shifts/?date=2026-12-31").json()["count"] == 0
    assert admin_client.get("/api/v1/shifts/?date=31-12-2026").status_code == 400


def test_listados_responden_con_x_request_id(admin_client: APIClient, org: dict[str, Any]) -> None:
    for url in ("companies", "sites", "plants", "areas", "lines", "shifts"):
        response = admin_client.get(f"/api/v1/{url}/", HTTP_X_REQUEST_ID="lista-org-0001")
        assert response.status_code == 200
        assert response["X-Request-ID"] == "lista-org-0001"


def test_consultas_no_crecen_con_el_numero_de_registros(
    admin_client: APIClient, org: dict[str, Any], django_assert_max_num_queries: Any
) -> None:
    for i in range(20):
        ProductionLine.objects.create(
            plant=org["plant_a1"], area=org["area_a"], code=f"N{i}", name=f"Nueva {i}"
        )
    with django_assert_max_num_queries(8):
        admin_client.get("/api/v1/lines/?page_size=50")
    assert Plant.objects.count() == 3
