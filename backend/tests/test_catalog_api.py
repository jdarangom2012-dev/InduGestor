"""API del catálogo: flujo principal, permisos y aislamiento multiempresa."""

import pytest

from apps.audit.models import AuditEvent
from apps.catalog.models import AlternateCode, Material, Product

from .catalog_support import REASON, material, mcat, pcat, product, seed_roles, unit
from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db

BASE = "/api/v1/catalog"


@pytest.fixture(autouse=True)
def _roles(db: None) -> None:
    seed_roles()


@pytest.fixture
def corp(org):  # type: ignore[no-untyped-def]
    return client_for(
        make_user("cat.corp", "Administrador corporativo", access=((org["a"], None),))
    )


@pytest.fixture
def plant(org):  # type: ignore[no-untyped-def]
    return client_for(
        make_user("cat.planta", "Administrador de planta", access=((org["a"], org["plant_a1"]),))
    )


@pytest.fixture
def operator(org):  # type: ignore[no-untyped-def]
    return client_for(make_user("cat.op", "Operario", access=((org["a"], None),)))


def test_requires_authentication(api) -> None:  # type: ignore[no-untyped-def]
    for path in ("units/", "materials/", "products/", "material-categories/", "dimensions/"):
        response = api.get(f"{BASE}/{path}")
        assert response.status_code == 401, path


def test_material_full_flow(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    cat = corp.post(
        f"{BASE}/material-categories/",
        {"company": str(a.pk), "code": "MP", "name": "Materias primas"},
        format="json",
    )
    assert cat.status_code == 201, cat.json()
    created = corp.post(
        f"{BASE}/materials/",
        {
            "company": str(a.pk),
            "code": "Azúcar-01",
            "name": "Azúcar refinada",
            "base_uom": str(unit("kg").pk),
            "material_type": "raw_material",
            "category": cat.json()["id"],
            "lot_control": True,
            "expiry_control": True,
            "shelf_life_days": 365,
        },
        format="json",
        HTTP_X_REQUEST_ID="req-mat-1",
    )
    assert created.status_code == 201, created.json()
    body = created.json()
    assert body["code"] == "Azúcar-01"
    assert body["base_uom_detail"]["code"] == "kg"
    assert body["capabilities"]["change"] is True
    # Código duplicado sin distinguir mayúsculas.
    dup = corp.post(
        f"{BASE}/materials/",
        {
            "company": str(a.pk),
            "code": "AZÚCAR-01",
            "name": "Otro",
            "base_uom": str(unit("kg").pk),
            "material_type": "raw_material",
        },
        format="json",
    )
    assert dup.status_code == 409, dup.json()
    pk = body["id"]
    patched = corp.patch(f"{BASE}/materials/{pk}/", {"name": "Azúcar blanca"}, format="json")
    assert patched.status_code == 200, patched.json()
    assert patched.json()["name"] == "Azúcar blanca"
    short = corp.post(f"{BASE}/materials/{pk}/deactivate/", {"reason": "corto"}, format="json")
    assert short.status_code == 400
    off = corp.post(f"{BASE}/materials/{pk}/deactivate/", {"reason": REASON}, format="json")
    assert off.status_code == 200, off.json()
    assert off.json()["is_active"] is False
    history = corp.get(f"{BASE}/materials/{pk}/history/")
    assert history.status_code == 200, history.json()
    actions = [event["action"] for event in history.json()["results"]]
    assert actions == [
        "catalog.material_deactivated",
        "catalog.material_updated",
        "catalog.material_created",
    ]
    created_event = AuditEvent.objects.get(action="catalog.material_created")
    assert created_event.company_id == a.pk
    assert created_event.correlation_id == "req-mat-1"
    assert created_event.changes["name"]["after"] == "Azúcar refinada"


def test_list_filters_and_ordering(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    material(a, "B-2", material_type="packaging")
    material(a, "A-1")
    material(org["b"], "A-1")
    listed = corp.get(f"{BASE}/materials/", {"company": str(a.pk), "ordering": "-code"})
    assert listed.status_code == 200
    assert [row["code"] for row in listed.json()["results"]] == ["B-2", "A-1"]
    typed = corp.get(f"{BASE}/materials/", {"material_type": "packaging"})
    assert [row["code"] for row in typed.json()["results"]] == ["B-2"]
    assert corp.get(f"{BASE}/materials/", {"ordering": "secreto"}).status_code == 400
    assert corp.get(f"{BASE}/materials/", {"desconocido": "1"}).status_code == 400


def test_other_company_is_not_found(corp, org) -> None:  # type: ignore[no-untyped-def]
    other = material(org["b"], "SECRETO")
    assert corp.get(f"{BASE}/materials/{other.pk}/").status_code == 404
    assert corp.get(f"{BASE}/materials/{other.pk}/history/").status_code == 404
    response = corp.patch(f"{BASE}/materials/{other.pk}/", {"name": "x"}, format="json")
    assert response.status_code == 404
    listed = corp.get(f"{BASE}/materials/")
    assert listed.json()["count"] == 0
    create = corp.post(
        f"{BASE}/materials/",
        {
            "company": str(org["b"].pk),
            "code": "X",
            "name": "X",
            "base_uom": str(unit("kg").pk),
            "material_type": "raw_material",
        },
        format="json",
    )
    assert create.status_code == 400
    assert "company" in create.json()["fields"]


def test_plant_reads_active_only_and_cannot_modify(plant, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    active = material(a, "ACT")
    material(a, "OFF", is_active=False)
    listed = plant.get(f"{BASE}/materials/")
    assert [row["code"] for row in listed.json()["results"]] == ["ACT"]
    assert listed.json()["results"][0]["capabilities"]["change"] is False
    denied = plant.patch(f"{BASE}/materials/{active.pk}/", {"name": "Nuevo"}, format="json")
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action="catalog.denied").exists()
    create = plant.post(
        f"{BASE}/materials/",
        {
            "company": str(a.pk),
            "code": "NUEVO",
            "name": "Nuevo",
            "base_uom": str(unit("kg").pk),
            "material_type": "raw_material",
        },
        format="json",
    )
    assert create.status_code == 403


def test_operator_history_requires_permission(operator, org) -> None:  # type: ignore[no-untyped-def]
    item = material(org["a"], "M")
    assert operator.get(f"{BASE}/materials/{item.pk}/").status_code == 200
    assert operator.get(f"{BASE}/materials/{item.pk}/history/").status_code == 403


def test_product_presentation_and_alternate_codes(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    response = corp.post(
        f"{BASE}/products/",
        {
            "company": str(a.pk),
            "code": "GAL-500",
            "name": "Galletas 500 g",
            "base_uom": str(unit("ea").pk),
            "presentation_description": "Caja",
            "presentation_quantity": "12",
        },
        format="json",
    )
    assert response.status_code == 400  # cantidad sin unidad
    response = corp.post(
        f"{BASE}/products/",
        {
            "company": str(a.pk),
            "code": "GAL-500",
            "name": "Galletas 500 g",
            "base_uom": str(unit("ea").pk),
            "presentation_description": "Caja",
            "presentation_quantity": "12.5",
            "presentation_uom": str(unit("ea").pk),
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    assert response.json()["presentation_quantity"] == "12.500000000000"
    pk = response.json()["id"]
    alt = corp.post(
        f"{BASE}/products/{pk}/alternate-codes/",
        {"system": "EAN", "code": "7701234567890"},
        format="json",
    )
    assert alt.status_code == 201, alt.json()
    again = corp.post(
        f"{BASE}/products/{pk}/alternate-codes/",
        {"system": "ean", "code": "7701234567890"},
        format="json",
    )
    assert again.status_code == 409, again.json()
    listed = corp.get(f"{BASE}/products/{pk}/alternate-codes/")
    assert listed.json()["count"] == 1
    alt_id = alt.json()["id"]
    detail = corp.get(f"{BASE}/alternate-codes/{alt_id}/")
    assert detail.status_code == 200
    off = corp.post(
        f"{BASE}/alternate-codes/{alt_id}/deactivate/", {"reason": REASON}, format="json"
    )
    assert off.status_code == 200, off.json()
    found = corp.get(f"{BASE}/search/", {"company": str(a.pk), "q": "77012"})
    assert found.json()["results"] == []
    AlternateCode.objects.create(
        company=a, catalog_type="product", product_id=pk, system="EAN", code="7701234567890"
    )
    found = corp.get(f"{BASE}/search/", {"company": str(a.pk), "q": "77012"})
    assert found.status_code == 200
    assert found.json()["results"][0]["match"]["field"] == "alternate_code"


def test_search_isolation(corp, org) -> None:  # type: ignore[no-untyped-def]
    material(org["b"], "OCULTO")
    response = corp.get(f"{BASE}/search/", {"company": str(org["b"].pk), "q": "OCU"})
    assert response.status_code == 404
    assert corp.get(f"{BASE}/search/", {"company": str(org["a"].pk), "q": "O"}).status_code == 400


def test_category_tree_and_cycle(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    root = pcat(a, "R")
    child = pcat(a, "C", parent=root)
    grand = pcat(a, "G", parent=child)
    cycle = corp.patch(
        f"{BASE}/product-categories/{root.pk}/", {"parent": str(grand.pk)}, format="json"
    )
    assert cycle.status_code == 409, cycle.json()
    tree = corp.get(f"{BASE}/product-categories/tree/", {"company": str(a.pk)})
    assert tree.status_code == 200
    assert tree.json()["results"][0]["children"][0]["children"][0]["code"] == "G"
    blocked = corp.post(
        f"{BASE}/product-categories/{child.pk}/deactivate/", {"reason": REASON}, format="json"
    )
    assert blocked.status_code == 409


def test_units_convert(corp) -> None:  # type: ignore[no-untyped-def]
    cases = [
        ("1", "kg", "g", "1000.000"),
        ("32", "degF", "degC", "0.00"),
        ("0", "degC", "K", "273.15"),
        ("1", "L", "mL", "1000.000"),
    ]
    for value, source, target, expected in cases:
        response = corp.post(
            f"{BASE}/units/convert/",
            {"value": value, "from_uom": source, "to_uom": target},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json()["value"] == expected, (source, target, response.json())
    bad = corp.post(
        f"{BASE}/units/convert/", {"value": "1", "from_uom": "kg", "to_uom": "L"}, format="json"
    )
    assert bad.status_code == 400
    cold = corp.post(
        f"{BASE}/units/convert/",
        {"value": "-300", "from_uom": "degC", "to_uom": "K"},
        format="json",
    )
    assert cold.status_code == 400


def test_dimensions_and_units_listing(operator) -> None:  # type: ignore[no-untyped-def]
    assert operator.get(f"{BASE}/dimensions/").status_code == 200
    units = operator.get(f"{BASE}/units/", {"page_size": 100})
    assert units.status_code == 200
    assert units.json()["count"] == 17
    created = operator.post(
        f"{BASE}/units/",
        {
            "code": "lb",
            "name": "Libra",
            "symbol": "lb",
            "dimension": "mass",
            "factor": "0.45359237",
            "display_decimals": 3,
        },
        format="json",
    )
    assert created.status_code == 403


def test_superuser_creates_unit(admin_client) -> None:  # type: ignore[no-untyped-def]
    created = admin_client.post(
        f"{BASE}/units/",
        {
            "code": "lb",
            "name": "Libra",
            "symbol": "lb",
            "dimension": "mass",
            "factor": "0.45359237",
            "display_decimals": 3,
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    assert created.json()["factor"] == "0.453592370000"
    assert Material.objects.count() == 0 and Product.objects.count() == 0


# --- Exportación CSV (confirmada por el orquestador el 2026-12-16) -----------------------------


def test_export_uses_importer_columns_filters_and_audit(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    cat = mcat(a, "MP")
    first = material(a, "EXP-1", category=cat, expiry_control=True, shelf_life_days=30)
    material(a, "EXP-2", material_type="packaging")
    material(org["b"], "EXP-B")
    AlternateCode.objects.create(
        company=a, catalog_type="material", material=first, system="ERP", code="=CMD"
    )
    response = corp.get(
        f"{BASE}/materials/export/", {"company": str(a.pk), "material_type": "raw_material"}
    )
    assert response.status_code == 200
    assert response["Content-Disposition"].startswith('attachment; filename="materials-')
    lines = response.content.decode("utf-8-sig").splitlines()
    assert lines[0] == (
        "code,name,base_uom,material_type,lot_control,expiry_control,description,"
        "category_code,shelf_life_days,alternate_system,alternate_code"
    )
    assert len(lines) == 2
    assert lines[1].startswith("EXP-1,Material EXP-1,kg,raw_material,false,true,,MP,30,ERP,")
    assert lines[1].endswith("'=CMD")  # inyección CSV neutralizada
    event = AuditEvent.objects.get(action="catalog.exported")
    assert event.company_id == a.pk and event.details["rows"] == 1


def test_export_roundtrips_through_importer(corp, org) -> None:  # type: ignore[no-untyped-def]
    from apps.catalog.imports.service import build_plans, parse_file

    a = org["a"]
    product(
        a,
        "P-EXP",
        presentation_description="Caja",
        presentation_quantity="12.5",
        presentation_uom=unit("ea"),
    )
    content = corp.get(f"{BASE}/products/export/", {"company": str(a.pk)}).content
    plans, _ = build_plans(a.pk, "products", parse_file("products", content))
    assert [plan.valid for plan in plans] == [True]
    assert plans[0].operation == "update"
    assert plans[0].data["presentation_quantity"] == "12.5"


def test_export_permissions_and_isolation(corp, plant, org) -> None:  # type: ignore[no-untyped-def]
    assert corp.get(f"{BASE}/materials/export/").status_code == 400
    assert corp.get(f"{BASE}/materials/export/", {"company": str(org["b"].pk)}).status_code == 404
    denied = plant.get(f"{BASE}/products/export/", {"company": str(org["a"].pk)})
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action="catalog.denied").exists()


def test_export_limit(corp, org, settings) -> None:  # type: ignore[no-untyped-def]
    settings.CATALOG_EXPORT_MAX_ROWS = 1
    material(org["a"], "L-1")
    material(org["a"], "L-2")
    response = corp.get(f"{BASE}/materials/export/", {"company": str(org["a"].pk)})
    assert response.status_code == 400
    assert AuditEvent.objects.get(action="catalog.exported").outcome == "failure"


# --- Unidad base y dependencias protegidas (dependencies.py) -----------------------------------


@pytest.fixture
def blocking_dependency():  # type: ignore[no-untyped-def]
    """Simula un módulo futuro (p. ej. lotes) que usa los elementos con código ``LOCK-*``."""
    from apps.catalog.dependencies import (
        register_base_uom_dependency,
        unregister_base_uom_dependency,
    )

    register_base_uom_dependency("simulated_lots", lambda item: int(item.code.startswith("LOCK-")))
    yield
    unregister_base_uom_dependency("simulated_lots")


def test_dependency_registry_reports_only_items_with_records(org, blocking_dependency) -> None:  # type: ignore[no-untyped-def]
    from apps.catalog.dependencies import can_change_base_uom, protected_dependencies

    free, locked = material(org["a"], "FREE-1"), material(org["a"], "LOCK-1")
    assert protected_dependencies(free) == {} and can_change_base_uom(free)
    assert protected_dependencies(locked) == {"simulated_lots": 1}
    assert not can_change_base_uom(locked)


def test_base_uom_changes_without_dependencies(corp, org) -> None:  # type: ignore[no-untyped-def]
    item = material(org["a"], "FREE-2")
    response = corp.patch(
        f"{BASE}/materials/{item.pk}/", {"base_uom": str(unit("g").pk)}, format="json"
    )
    assert response.status_code == 200
    item.refresh_from_db()
    assert item.base_uom.code == "g"
    event = AuditEvent.objects.get(action="catalog.material_updated", entity_id=str(item.pk))
    assert "base_uom" in event.changes


def test_base_uom_locked_by_registered_dependency(corp, org, blocking_dependency) -> None:  # type: ignore[no-untyped-def]
    item = material(org["a"], "LOCK-2")
    response = corp.patch(
        f"{BASE}/materials/{item.pk}/", {"base_uom": str(unit("g").pk)}, format="json"
    )
    assert response.status_code == 409
    assert response.json()["code"] == "base_uom_locked"
    item.refresh_from_db()
    assert item.base_uom.code == "kg"
    # Otros campos siguen editables y repetir la misma unidad no bloquea.
    response = corp.patch(
        f"{BASE}/materials/{item.pk}/",
        {"name": "Nuevo nombre", "base_uom": str(unit("kg").pk)},
        format="json",
    )
    assert response.status_code == 200


def test_base_uom_locked_during_import(corp, org, blocking_dependency) -> None:  # type: ignore[no-untyped-def]
    from django.core.files.uploadedfile import SimpleUploadedFile

    a = org["a"]
    material(a, "LOCK-3")
    free = material(a, "FREE-3")
    content = (
        b"code,name,base_uom,material_type,lot_control,expiry_control\n"
        b"LOCK-3,Bloqueado,g,raw_material,false,false\n"
        b"FREE-3,Libre,g,raw_material,false,false\n"
    )
    response = corp.post(
        f"{BASE}/imports/validate/",
        {
            "company": str(a.pk),
            "catalog_type": "materials",
            "file": SimpleUploadedFile("m.csv", content, content_type="text/csv"),
        },
        format="multipart",
    )
    assert response.status_code == 201
    body = response.json()
    assert (body["valid_rows"], body["invalid_rows"]) == (1, 1)
    rows = corp.get(f"{BASE}/imports/{body['id']}/rows/", {"status": "invalid"}).json()["results"]
    assert rows[0]["identifier"] == "LOCK-3"
    assert {"field": "base_uom", "code": "base_uom_locked"}.items() <= rows[0]["errors"][0].items()
    free.refresh_from_db()
    assert free.base_uom.code == "kg"  # validar no escribe


def test_alternate_code_validity_edit(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    first, second = product(a, "VIG-1"), product(a, "VIG-2")
    url = f"{BASE}/products/{first.pk}/alternate-codes/"
    old = corp.post(
        url,
        {
            "system": "EAN",
            "code": "7701",
            "valid_from": "2027-01-01T00:00:00Z",
            "valid_until": "2027-06-30T00:00:00Z",
        },
        format="json",
    ).json()
    new = corp.post(
        f"{BASE}/products/{second.pk}/alternate-codes/",
        {"system": "EAN", "code": "7701", "valid_from": "2027-07-01T00:00:00Z"},
        format="json",
    )
    assert new.status_code == 201  # periodos contiguos del mismo código: permitido
    detail = f"{BASE}/alternate-codes/{old['id']}/"
    # Fin antes del inicio.
    response = corp.patch(detail, {"valid_until": "2026-12-01T00:00:00Z"}, format="json")
    assert response.status_code == 400
    # Extender la vigencia hasta solaparse con el otro producto.
    response = corp.patch(detail, {"valid_until": "2027-08-01T00:00:00Z"}, format="json")
    assert response.status_code == 409
    assert response.json()["code"] == "alternate_code_overlap"
    # Acortarla sí se permite y queda auditada con antes y después.
    response = corp.patch(
        detail, {"valid_until": "2027-03-31T00:00:00Z", "system": "GTIN"}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["system"] == "GTIN"
    event = AuditEvent.objects.get(action="catalog.alternate_code_updated")
    assert {"valid_until", "system"} <= set(event.changes)
