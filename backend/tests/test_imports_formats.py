"""Formatos, transformaciones, validaciones, seguridad del perfil y del XML, y modos."""

import json
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.imports.definition import DefinitionErrors, validate
from apps.imports.models import CodeMapping, StagedOrderLine
from apps.orders.models import ProductionOrder

from .imports_support import (
    aord_amat_definition,
    approved_profile,
    dtl_line,
    files,
    hdr_line,
    masters,
    sample,
)
from .orders_support import API, get, post, sequence, unit, users


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    data = masters(org["a"])
    sequence(org["a"], org["plant_a1"])
    return {**org, **clients, **data}


def upload(env: dict[str, Any], version: Any, payload: dict[str, Any], **extra: Any) -> Any:
    body = {
        "plant": str(env["plant_a1"].pk),
        "profile_version": str(version.pk),
        **payload,
        **extra,
    }
    return env["plan"].post(f"{API}/imports/", body, format="multipart")


def single(name: str, content: bytes) -> dict[str, Any]:
    return {"file": SimpleUploadedFile(name, content, "application/octet-stream")}


def messages(env: dict[str, Any], batch: dict[str, Any]) -> set[str]:
    rows = get(env["plan"], f"imports/{batch['id']}/messages/").json()["results"]
    return {m["code"] for m in rows}


# --- Formatos ---------------------------------------------------------------------------------


def test_fixed_width_single_file_with_record_types(env: dict[str, Any]) -> None:
    def field(start: int, length: int) -> dict[str, Any]:
        return {"source": {"start": start, "length": length}, "transforms": [{"op": "trim"}]}

    definition = {
        "schema": 1,
        "format": "txt_fixed",
        "layout": "single",
        "records": {"type_field": {"start": 1, "length": 1}, "header": "H", "detail": "D"},
        "numbers": {"decimal_separator": ","},
        "fields": {
            "header": {
                "external_no": field(2, 5),
                "product": field(7, 5),
                "quantity": field(12, 8),
                "uom": field(20, 2),
            },
            "detail": {
                "external_no": field(2, 5),
                "material": field(7, 5),
                "quantity": field(12, 8),
                "uom": field(20, 2),
            },
        },
    }
    version = approved_profile(env["a"], definition, "FIJO")
    content = b"HFX00110001    12,5KG\nDFX001Z0001     7,5KG\nDFX001Z0002       5KG"
    batch = upload(env, version, single("fijo.txt", content)).json()
    assert batch["status"] == "preview", messages(env, batch)
    staged = get(env["plan"], f"imports/{batch['id']}/orders/").json()["results"][0]
    assert staged["data"]["quantity"] == "12.5"


def test_csv_flat_rows_repeat_header_fields(env: dict[str, Any]) -> None:
    CodeMapping.objects.create(
        company=env["a"], system="ERPX", kind="unit", external_code="kg", internal_id=unit("kg").pk
    )
    definition = {
        "schema": 1,
        "format": "csv",
        "layout": "single",
        "read": {"has_header": True},
        "fields": {
            "header": {
                "external_no": {"source": {"header": "orden"}},
                "product": {"source": {"header": "producto"}},
                "quantity": {"source": {"header": "cantidad"}},
                "uom": {"source": {"header": "unidad"}},
                "planned_start": {"source": {"header": "inicio"}},
                "planned_end": {"source": {"header": "fin"}},
            },
            "detail": {
                "material": {"source": {"header": "insumo"}},
                "quantity": {"source": {"header": "consumo"}},
                "uom": {"source": {"header": "unidad"}},
            },
        },
        "dates": {"format": "%Y-%m-%d %H:%M", "timezone": "America/Bogota"},
    }
    version = approved_profile(env["a"], definition, "CSV")
    content = (
        b"orden,producto,cantidad,unidad,inicio,fin,insumo,consumo\r\n"
        b"A-1,10001,3,kg,2027-03-01 06:00,2027-03-01 08:00,Z0001,2\r\n"
        b'A-1,10001,3,kg,2027-03-01 06:00,2027-03-01 08:00,"Z0002",1\r\n'
    )
    batch = upload(env, version, single("ordenes.csv", content)).json()
    assert batch["status"] == "preview", messages(env, batch)
    data = get(env["plan"], f"imports/{batch['id']}/orders/").json()["results"][0]["data"]
    assert data["planned_start"] == "2027-03-01T06:00:00-05:00"
    assert len(data["lines"]) == 2
    post(env["plan"], f"imports/{batch['id']}/confirm/")
    order = ProductionOrder.objects.get(external_no="A-1")
    assert order.planned_start.isoformat() == "2027-03-01T11:00:00+00:00"


def test_json_profile_of_another_company(org: dict[str, Any]) -> None:
    clients = users(org)
    b = org["b"]
    masters(b, system="OTRO")
    sequence(b, org["plant_b"], prefix="B-")
    definition = {
        "schema": 1,
        "format": "json",
        "layout": "single",
        "records": {"header_path": "data.orders", "detail_path": "items"},
        "fields": {
            "header": {
                "external_no": {"source": {"path": "id"}},
                "product": {"source": {"path": "sku"}},
                "quantity": {"source": {"path": "qty"}},
                "uom": {"source": {"path": "unit"}},
                "priority": {"source": {"path": "meta.priority"}},
            },
            "detail": {
                "material": {"source": {"path": "code"}},
                "quantity": {"source": {"path": "qty"}},
                "uom": {"source": {"path": "unit"}},
            },
        },
    }
    version = approved_profile(b, definition, "JSON", system="OTRO")
    document = {
        "data": {
            "orders": [
                {
                    "id": "J-77",
                    "sku": "10001",
                    "qty": 4.25,
                    "unit": "KG",
                    "meta": {"priority": "2"},
                    "items": [
                        {"code": "Z0001", "qty": "4.000", "unit": "KG"},
                        {"code": "Z0002", "qty": 0.25, "unit": "KG"},
                    ],
                }
            ]
        }
    }
    body = {
        "plant": str(org["plant_b"].pk),
        "profile_version": str(version.pk),
        "file": SimpleUploadedFile("o.json", json.dumps(document).encode(), "application/json"),
    }
    batch = clients["b"].post(f"{API}/imports/", body, format="multipart").json()
    assert batch["status"] == "preview", batch
    post(clients["b"], f"imports/{batch['id']}/confirm/")
    order = ProductionOrder.objects.get(external_no="J-77")
    assert order.order_no == "B-00001" and order.priority == 2
    # La empresa A no ve el lote ni el perfil de B.
    assert get(clients["corp"], f"imports/{batch['id']}/").status_code == 404
    assert get(clients["corp"], f"import-profiles/{version.profile_id}/").status_code == 404


XML_DEFINITION = {
    "schema": 1,
    "format": "xml",
    "layout": "single",
    "records": {"header_path": "order", "detail_path": "components/component"},
    "fields": {
        "header": {
            "external_no": {"source": {"path": "@number"}},
            "product": {"source": {"path": "product"}},
            "quantity": {"source": {"path": "quantity"}},
            "uom": {"source": {"path": "quantity/@unit"}},
        },
        "detail": {
            "material": {"source": {"path": "@code"}},
            "quantity": {"source": {"path": "@qty"}},
            "uom": {"source": {"path": "@unit"}},
            "position": {"source": {"path": "@pos"}},
        },
    },
}


def test_xml_nested_orders(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], XML_DEFINITION, "XML")
    content = b"""<?xml version="1.0" encoding="utf-8"?>
<orders>
  <order number="X-1"><product>10001</product><quantity unit="KG">3</quantity>
    <components>
      <component pos="10" code="Z0001" qty="1" unit="KG"/>
      <component pos="20" code="Z0003" qty="2" unit="KG"/>
    </components>
  </order>
</orders>"""
    batch = upload(env, version, single("o.xml", content)).json()
    assert batch["status"] == "preview", messages(env, batch)


@pytest.mark.parametrize(
    "payload",
    [
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><orders>&x;</orders>',
        b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><orders>&b;</orders>',
        b"<orders>" + b"<a>" * 40 + b"</a>" * 40 + b"</orders>",
    ],
)
def test_xml_rejects_dtd_entities_and_depth(env: dict[str, Any], payload: bytes) -> None:
    version = approved_profile(env["a"], XML_DEFINITION, "XMLSEC")
    batch = upload(env, version, single("o.xml", payload)).json()
    assert batch["status"] == "with_errors"
    assert messages(env, batch) & {"unsafe_xml", "too_deep", "invalid_xml"}


def test_binary_and_oversized_files_rejected(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], XML_DEFINITION, "BIN")
    response = upload(env, version, single("o.xml", b"PK\x03\x04binario"))
    assert response.status_code == 400
    definition = {**XML_DEFINITION, "limits": {"max_file_bytes": 10}}
    small = approved_profile(env["a"], definition, "SMALL")
    response = upload(env, small, single("o.xml", b"<orders></orders>"))
    assert response.status_code == 400


# --- Perfil ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "path"),
    [
        ({"fields": {"header": {}, "detail": {}}}, "definition.fields.header.external_no"),
        ({"script": "import os"}, "definition.script"),
        ({"limits": {"max_rows": 10**9}}, "definition.limits.max_rows"),
        ({"pairing": {"header": "(a+)+$", "detail": "x"}}, "definition.pairing.header"),
        ({"mode": "fast"}, "definition.mode"),
    ],
)
def test_definition_rejects_unsafe_or_unknown(change: dict[str, Any], path: str) -> None:
    definition = {**aord_amat_definition(), **change}
    with pytest.raises(DefinitionErrors) as error:
        validate(definition)
    assert path in error.value.errors


def test_definition_rejects_free_expressions() -> None:
    definition = json.loads(json.dumps(XML_DEFINITION))
    definition["fields"]["header"]["product"]["source"]["path"] = "count(//product)"
    definition["fields"]["detail"]["material"]["transforms"] = [{"op": "eval", "code": "1"}]
    with pytest.raises(DefinitionErrors) as error:
        validate(definition)
    assert "definition.fields.header.product.source.path" in error.value.errors
    assert "definition.fields.detail.material.transforms[0]" in error.value.errors


def test_approved_version_is_immutable(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], aord_amat_definition(), "INM")
    response = env["corp"].patch(
        f"{API}/import-profile-versions/{version.pk}/",
        {"change_summary": "x"},
        format="json",
    )
    assert response.status_code == 409
    clone = post(env["corp"], f"import-profile-versions/{version.pk}/clone/")
    assert clone.status_code == 201 and clone.json()["version_no"] == 2


# --- Modos y duplicados ---------------------------------------------------------------------------


def test_partial_mode_imports_valid_orders(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], aord_amat_definition(mode="partial"), "PARCIAL")
    header = [hdr_line("000000000010", "1.000"), hdr_line("000000000011", "1.000")]
    detail = [
        dtl_line("000000000010", "0010", "Z0001", "1.000"),
        dtl_line("000000000011", "0010", "Z0009", "1.000"),
    ]
    batch = upload(env, version, files(header, detail)).json()
    assert batch["status"] == "preview"
    result = post(env["plan"], f"imports/{batch['id']}/confirm/").json()
    assert result["status"] == "completed_with_rejections"
    assert result["counts"]["confirm"] == {"created": 1, "updated": 0, "skipped": 0, "rejected": 1}


def test_duplicate_lines_and_same_position_other_lot(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], aord_amat_definition(), "DUP")
    header = [hdr_line("000000000020", "2.000")]
    same = dtl_line("000000000020", "0010", "Z0001", "1.000")
    batch = upload(env, version, files(header, [same, same])).json()
    assert batch["status"] == "with_errors"
    assert "duplicate_line" in messages(env, batch)
    other_lot = dtl_line("000000000020", "0010", "Z0001", "1.000", "LOTE-B")
    batch = upload(env, version, files(header, [same, other_lot], "2")).json()
    assert batch["status"] == "preview"
    lines = StagedOrderLine.objects.filter(batch_id=batch["id"])
    assert {line.raw["fields"][10] for line in lines} == {"LOTE-A", "LOTE-B"}


def test_changed_resend_updates_draft_and_conflicts_when_planned(env: dict[str, Any]) -> None:
    version = approved_profile(env["a"], aord_amat_definition(), "RESEND")
    header, detail = sample()
    first = upload(env, version, files(header, detail)).json()
    post(env["plan"], f"imports/{first['id']}/confirm/")
    changed = [hdr_line("000000000001", "11.000"), header[1]]
    detail2 = [dtl_line("000000000001", "0010", "Z0001", "7.000"), *detail[1:]]
    second = upload(env, version, files(changed, detail2, "2")).json()
    comparisons = {
        s["external_no"]: s["comparison"]
        for s in get(env["plan"], f"imports/{second['id']}/orders/").json()["results"]
    }
    assert comparisons == {"000000000001": "changed", "000000000002": "unchanged"}
    post(env["plan"], f"imports/{second['id']}/confirm/")
    order = ProductionOrder.objects.get(external_no="000000000001")
    assert str(order.planned_quantity) == "11.000000"
    # Planeada: un nuevo cambio es conflicto y no se modifica.
    order.planned_start = order.created_at
    order.planned_end = order.created_at.replace(year=order.created_at.year + 1)
    order.status = "planned"
    order.save()
    detail3 = [dtl_line("000000000001", "0010", "Z0001", "8.000"), *detail[1:]]
    changed3 = [hdr_line("000000000001", "12.000"), header[1]]
    third = upload(env, version, files(changed3, detail3, "3")).json()
    assert third["status"] == "with_errors"
    assert "order_conflict" in messages(env, third)
