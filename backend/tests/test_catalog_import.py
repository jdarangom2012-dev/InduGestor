"""Importación CSV: validación sin escrituras, ejecución atómica e idempotente, seguridad."""

import threading
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection

from apps.audit.models import AuditEvent
from apps.catalog.models import AlternateCode, CatalogImport, Material, Product

from .catalog_support import material, mcat, seed_roles
from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db

BASE = "/api/v1/catalog/imports"
HEADER = "code,name,base_uom,material_type,lot_control,expiry_control,shelf_life_days,category_code,alternate_system,alternate_code"


@pytest.fixture(autouse=True)
def _roles(db: None) -> None:
    seed_roles()


@pytest.fixture
def corp(org):  # type: ignore[no-untyped-def]
    return client_for(
        make_user("imp.corp", "Administrador corporativo", access=((org["a"], None),))
    )


def rows(count: int, errors: int = 0) -> str:
    lines = [HEADER]
    for index in range(count):
        unit = "kg" if index >= errors else "zz"
        lines.append(f"M-{index:04d},Material {index},{unit},raw_material,true,false,,,,")
    return "\n".join(lines) + "\n"


def upload(client, company, text: str | bytes, kind: str = "materials", name: str = "m.csv"):  # type: ignore[no-untyped-def]
    content = text.encode("utf-8") if isinstance(text, str) else text
    return client.post(
        f"{BASE}/validate/",
        {
            "company": str(company.pk),
            "catalog_type": kind,
            "file": SimpleUploadedFile(name, content, content_type="text/csv"),
        },
        format="multipart",
    )


def test_validation_writes_nothing_and_reports_errors(corp, org) -> None:  # type: ignore[no-untyped-def]
    response = upload(corp, org["a"], rows(100, errors=5))
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["status"] == "invalid"
    assert (body["total_rows"], body["valid_rows"], body["invalid_rows"]) == (100, 95, 5)
    assert Material.objects.count() == 0
    errors = corp.get(f"{BASE}/{body['id']}/rows/", {"status": "invalid"})
    assert errors.json()["count"] == 5
    csv = corp.get(f"{BASE}/{body['id']}/errors.csv")
    assert csv.status_code == 200
    assert csv["Content-Type"].startswith("text/csv")
    assert b"unknown_unit" in csv.content
    blocked = corp.post(f"{BASE}/{body['id']}/execute/")
    assert blocked.status_code == 409
    assert Material.objects.count() == 0


def test_execute_creates_and_updates_atomically(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    existing = material(a, "M-0000", name="Viejo")
    mcat(a, "MP")
    text = (
        f"{HEADER}\n"
        "m-0000,Nuevo nombre,kg,raw_material,true,false,,MP,,\n"
        "M-0001,Uno,g,packaging,0,1,30,,ERP,X-1\n"
    )
    validated = upload(corp, a, text).json()
    assert validated["status"] == "validated", validated
    assert (validated["planned_creates"], validated["planned_updates"]) == (1, 1)
    done = corp.post(f"{BASE}/{validated['id']}/execute/", HTTP_X_REQUEST_ID="req-import-01")
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "completed"
    assert (done.json()["created_rows"], done.json()["updated_rows"]) == (1, 1)
    existing.refresh_from_db()
    assert existing.name == "Nuevo nombre" and existing.category.code == "MP"
    assert existing.code == "M-0000"  # el código original se conserva
    created = Material.objects.get(code="M-0001")
    assert created.shelf_life_days == 30 and created.material_type == "packaging"
    assert AlternateCode.objects.get(material=created).code == "X-1"
    replay = corp.post(f"{BASE}/{validated['id']}/execute/")
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert Material.objects.count() == 2
    assert AuditEvent.objects.filter(action="catalog.import_executed").count() == 1
    assert AuditEvent.objects.filter(
        action="catalog.material_created", correlation_id="req-import-01"
    ).exists()


def test_concurrent_change_after_validation_conflicts(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    existing = material(a, "M-0000")
    validated = upload(corp, a, rows(3)).json()
    existing.name = "Cambiado por otro"
    existing.save()  # otra edición posterior a la validación (cambia la versión)
    response = corp.post(f"{BASE}/{validated['id']}/execute/")
    assert response.status_code == 409
    assert response.json()["code"] == "stale_validation"
    assert Material.objects.count() == 1
    assert CatalogImport.objects.get(pk=validated["id"]).status == "failed"


def test_inactive_match_is_error(corp, org) -> None:  # type: ignore[no-untyped-def]
    material(org["a"], "M-0000", is_active=False)
    body = upload(corp, org["a"], rows(1)).json()
    assert body["status"] == "invalid"


def test_duplicate_code_in_file(corp, org) -> None:  # type: ignore[no-untyped-def]
    text = rows(1) + "m-0000,Repetido,kg,raw_material,true,false,,,,\n"
    body = upload(corp, org["a"], text).json()
    assert body["invalid_rows"] == 1


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (b"", 400, "empty_file"),
        (b"PK\x03\x04binario", 415, "unsupported_format"),
        ("code,name\n".encode("utf-16"), 415, "unsupported_format"),
        (b"code,name,extra\nA,B,C\n", 400, "invalid_header"),
        (b"\xff\xfe\xfa,code\n", 415, "invalid_encoding"),
    ],
)
def test_rejected_files(corp, org, content, status, code) -> None:  # type: ignore[no-untyped-def]
    response = upload(corp, org["a"], content)
    assert response.status_code == status, response.json()
    assert response.json()["code"] == code
    assert CatalogImport.objects.count() == 0
    assert AuditEvent.objects.filter(action="catalog.import_failed").count() == 1


def test_limits(corp, org) -> None:  # type: ignore[no-untyped-def]
    long_line = HEADER + "\n" + "A," + "x" * (33 * 1024) + ",kg,raw_material,true,false,,,,\n"
    assert upload(corp, org["a"], long_line).status_code == 413
    big = b"a" * (5 * 1024 * 1024 + 1)
    assert upload(corp, org["a"], big).status_code == 413
    too_many = rows(10_001)
    assert upload(corp, org["a"], too_many).status_code == 413


def test_bom_and_csv_injection_neutralized(corp, org) -> None:  # type: ignore[no-untyped-def]
    text = "﻿" + HEADER + "\n=HYPERLINK(1),Malo,kg,raw_material,true,false,,,,\n"
    body = upload(corp, org["a"], text).json()
    assert body["invalid_rows"] == 1
    csv = corp.get(f"{BASE}/{body['id']}/errors.csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK(1)" in csv
    assert ",=HYPERLINK" not in csv


def test_other_company_import_not_found(corp, org) -> None:  # type: ignore[no-untyped-def]
    other = make_user("imp.b", "Administrador corporativo", access=((org["b"], None),))
    body = upload(client_for(other), org["b"], rows(2)).json()
    assert corp.get(f"{BASE}/{body['id']}/").status_code == 404
    assert corp.post(f"{BASE}/{body['id']}/execute/").status_code == 404
    assert corp.get(f"{BASE}/{body['id']}/errors.csv").status_code == 404
    response = upload(corp, org["b"], rows(2))
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    # Una empresa inexistente responde igual que una ajena.
    assert upload(corp, type("C", (), {"pk": uuid.uuid4()})(), rows(2)).status_code == 404
    assert CatalogImport.objects.filter(company=org["a"]).count() == 0


def test_plant_cannot_import(org) -> None:  # type: ignore[no-untyped-def]
    plant = client_for(
        make_user("imp.planta", "Administrador de planta", access=((org["a"], org["plant_a1"]),))
    )
    assert upload(plant, org["a"], rows(2)).status_code == 403


def test_products_import(corp, org) -> None:  # type: ignore[no-untyped-def]
    text = (
        "code,name,base_uom,lot_control,expiry_control,presentation_quantity,presentation_uom\n"
        "P-1,Caja,ea,false,false,12,ea\n"
        "P-2,Sin unidad,ea,false,false,12,\n"
    )
    body = upload(corp, org["a"], text, kind="products").json()
    assert (body["valid_rows"], body["invalid_rows"]) == (1, 1)
    fixed = upload(
        corp, org["a"], text.splitlines()[0] + "\nP-1,Caja,ea,false,false,12,ea\n", kind="products"
    ).json()
    done = corp.post(f"{BASE}/{fixed['id']}/execute/")
    assert done.status_code == 200, done.json()
    assert str(Product.objects.get(code="P-1").presentation_quantity) == "12.000000000000"


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_duplicate_execute_requests_are_idempotent(org) -> None:  # type: ignore[no-untyped-def]
    seed_roles()
    user = make_user("imp.conc", "Administrador corporativo", access=((org["a"], None),))
    body = upload(client_for(user), org["a"], rows(50)).json()
    results: list[int] = []

    def run() -> None:
        try:
            results.append(client_for(user).post(f"{BASE}/{body['id']}/execute/").status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [200, 200, 200]
    assert Material.objects.count() == 50
    assert AuditEvent.objects.filter(action="catalog.import_executed").count() == 1
