"""Volumen del catálogo (Sprint 03 §15): 10.000 materiales, 5.000 productos, 1.000 códigos alternos
e importación de 10.000 filas. Mide consultas SQL y tiempo; falla si aparece un N+1.

Es lenta (≈1-2 min), así que solo corre con ``CATALOG_VOLUME=1``:
    CATALOG_VOLUME=1 python -m pytest -q -s tests/test_catalog_volume.py
"""

import os
import time
from collections.abc import Callable
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.catalog.models import AlternateCode, Material, Product

from .catalog_support import mcat, seed_roles, unit
from .conftest import client_for, make_user
from .test_catalog_import import upload

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(not os.environ.get("CATALOG_VOLUME"), reason="Define CATALOG_VOLUME=1."),
]

BASE = "/api/v1/catalog"
RESULTS: list[str] = []


def measure(label: str, call: Callable[[], Any], max_queries: int) -> Any:
    with CaptureQueriesContext(connection) as ctx:
        start = time.perf_counter()
        result = call()
        elapsed = (time.perf_counter() - start) * 1000
    line = f"{label}: {len(ctx.captured_queries)} consultas, {elapsed:.0f} ms"
    RESULTS.append(line)
    print(line)
    assert len(ctx.captured_queries) <= max_queries, line
    return result


@pytest.fixture
def corp(org):  # type: ignore[no-untyped-def]
    seed_roles()
    return client_for(
        make_user("vol.corp", "Administrador corporativo", access=((org["a"], None),))
    )


def test_lists_search_and_export_scale(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    kg, ea = unit("kg"), unit("ea")
    cat = mcat(a, "VOL")
    Material.objects.bulk_create(
        Material(
            company=a,
            code=f"VM-{i:05d}",
            name=f"Material de volumen {i}",
            base_uom=kg,
            material_type="raw_material",
            category=cat if i % 2 else None,
        )
        for i in range(10_000)
    )
    products = Product.objects.bulk_create(
        Product(company=a, code=f"VP-{i:05d}", name=f"Producto de volumen {i}", base_uom=ea)
        for i in range(5_000)
    )
    AlternateCode.objects.bulk_create(
        AlternateCode(
            company=a, catalog_type="product", product=p, system="EAN", code=f"77{i:011d}"
        )
        for i, p in enumerate(products[:1_000])
    )
    company = str(a.pk)
    for kind in ("materials", "products"):
        response = measure(
            f"Lista de {kind} (página de 100)",
            lambda kind=kind: corp.get(f"{BASE}/{kind}/", {"company": company, "page_size": 100}),
            max_queries=12,
        )
        assert response.status_code == 200 and len(response.json()["results"]) == 100
    response = measure(
        "Lista de materiales filtrada (buscar + categoría + orden)",
        lambda: corp.get(
            f"{BASE}/materials/",
            {"company": company, "search": "VM-09", "category": str(cat.pk), "ordering": "-name"},
        ),
        max_queries=12,
    )
    assert response.json()["count"] == 500
    response = measure(
        "Búsqueda unificada por código alterno",
        lambda: corp.get(f"{BASE}/search/", {"company": company, "q": "7700000000"}),
        max_queries=12,
    )
    assert response.json()["results"]
    response = measure(
        "Códigos alternos de un producto",
        lambda: corp.get(f"{BASE}/products/{products[0].pk}/alternate-codes/"),
        max_queries=12,
    )
    assert response.json()["count"] == 1
    response = measure(
        "Exportación de 10.000 materiales",
        lambda: corp.get(f"{BASE}/materials/export/", {"company": company}),
        max_queries=14,
    )
    assert response.status_code == 200
    assert len(response.content.decode("utf-8-sig").splitlines()) == 10_001
    response = measure(
        "Exportación de 5.000 productos (1.000 con código alterno)",
        lambda: corp.get(f"{BASE}/products/export/", {"company": company}),
        max_queries=14,
    )
    assert len(response.content.decode("utf-8-sig").splitlines()) == 5_001


def test_import_of_ten_thousand_rows(corp, org) -> None:  # type: ignore[no-untyped-def]
    a = org["a"]
    header = "code,name,base_uom,material_type,lot_control,expiry_control,alternate_system,alternate_code"
    lines = [header]
    for i in range(10_000):
        alt = f"ERP,E{i:05d}" if i < 1_000 else ","
        lines.append(f"IM-{i:05d},Importado {i},kg,raw_material,true,false,{alt}")
    content = "\n".join(lines) + "\n"
    response = measure(
        "Validación de 10.000 filas", lambda: upload(corp, a, content), max_queries=40
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["invalid_rows"] == 0 and body["total_rows"] == 10_000
    assert Material.objects.filter(company=a).count() == 0
    response = measure(
        "Ejecución de 10.000 filas",
        lambda: corp.post(f"{BASE}/imports/{body['id']}/execute/"),
        max_queries=60,
    )
    assert response.status_code == 200, response.content
    assert Material.objects.filter(company=a).count() == 10_000
    assert AlternateCode.objects.filter(company=a).count() == 1_000
    print("\n".join(RESULTS))
