"""Destinos opcionales del perfil de importación (Sprint 08). Datos ficticios con forma AORD/AMAT."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.imports.models import CodeMapping
from apps.orders.models import OrderRequirement, ProductionOrder

from .imports_support import aord_amat_definition, dtl_line, files, hdr_line, masters
from .orders_support import API, REASON, approve_raw, get, post, sequence, users
from .recipes_support import line, recipe, unit, version

pytestmark = pytest.mark.django_db
TRIM = [{"op": "trim"}]


def _definition() -> dict[str, Any]:
    definition = aord_amat_definition()
    header = definition["fields"]["header"]
    header["erp_batch_code"] = {"source": {"column": 10}, "transforms": TRIM}
    header["planned_cycles"] = {"source": {"column": 11}, "transforms": TRIM}
    header["recipe"] = {"source": {"column": 13}, "transforms": TRIM, "lookup": "mapping"}
    detail = definition["fields"]["detail"]
    detail["lot"] = {"source": {"column": 11}, "transforms": TRIM}
    detail["phase"] = {"source": {"column": 7}, "transforms": TRIM}
    return definition


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    from .conftest import make_user

    clients = users(org)
    data = masters(org["a"])
    sequence(org["a"], org["plant_a1"])
    item = recipe(org["a"], "R-PT", product=data["product"])
    ver = version(item, effective_from=date(2020, 1, 1))
    line(ver, 1, data["mats"][0], "600")
    line(ver, 2, data["mats"][1], "400")
    approve_raw(ver, make_user("apr-imp"))
    CodeMapping.objects.create(
        company=org["a"], system="ERPX", kind="recipe", external_code="123", internal_id=item.pk
    )
    created = post(
        clients["corp"],
        "import-profiles/",
        {
            "company": str(org["a"].pk),
            "code": "ERP-S08",
            "name": "Órdenes con destinos opcionales",
            "source_system": "ERPX",
            "definition": _definition(),
        },
    )
    assert created.status_code == 201, created.json()
    vid = created.json()["versions"][0]["id"]
    approved = post(clients["corp"], f"import-profile-versions/{vid}/approve/", {"reason": REASON})
    assert approved.status_code == 200, approved.json()
    return {**org, **clients, **data, "version": vid, "recipe": item, "recipe_version": ver}


def upload(env: dict[str, Any], header: list[str], detail: list[str], suffix: str) -> Any:
    body = {
        "plant": str(env["plant_a1"].pk),
        "profile_version": env["version"],
        **files(header, detail, suffix),
    }
    return env["plan"].post(f"{API}/imports/", body, format="multipart")


def _codes(env: dict[str, Any], batch_id: str) -> set[str]:
    rows = get(env["plan"], f"imports/{batch_id}/messages/").json()["results"]
    return {m["code"] for m in rows}


def test_optional_targets_are_imported_and_snapshotted(env: dict[str, Any]) -> None:
    header = [hdr_line("000000000011", "10.000")]
    detail = [
        dtl_line("000000000011", "0010", "Z0001", "3.000", "LOTE-A"),
        dtl_line("000000000011", "0010", "Z0001", "3.000", "LOTE-B"),
        dtl_line("000000000011", "0020", "Z0002", "4.000", "LOTE-C"),
    ]
    response = upload(env, header, detail, "0100202701011300")
    assert response.status_code == 201, response.json()
    batch = response.json()
    assert batch["status"] == "preview", _codes(env, batch["id"])
    confirmed = post(env["plan"], f"imports/{batch['id']}/confirm/")
    assert confirmed.status_code == 200, confirmed.json()
    order = ProductionOrder.objects.get(external_no="000000000011")
    assert order.erp_batch_code == "0000000001"
    assert order.erp_planned_cycles == 1
    assert order.erp_recipe_code == "123"
    assert order.recipe_version_id == env["recipe_version"].pk
    lines = list(OrderRequirement.objects.filter(order=order).order_by("line_no"))
    assert [(r.position, r.planned_lot, r.phase) for r in lines] == [
        ("0010", "LOTE-A", "0010"),
        ("0010", "LOTE-B", "0010"),
        ("0020", "LOTE-C", "0010"),
    ]
    assert sum(r.quantity for r in lines) == Decimal(10)
    detail_view = get(env["plan"], f"production-orders/{order.pk}/").json()
    assert detail_view["erp"]["batch_code"] == "0000000001"
    reqs = get(env["plan"], f"production-orders/{order.pk}/requirements/").json()["results"]
    assert reqs[0]["planned_lot"] == "LOTE-A"


def test_repeated_erp_batch_code_is_an_error(env: dict[str, Any]) -> None:
    header = [hdr_line("000000000012", "4.000"), hdr_line("000000000013", "4.000")]
    detail = [
        dtl_line("000000000012", "0010", "Z0001", "4.000"),
        dtl_line("000000000013", "0010", "Z0001", "4.000"),
    ]
    response = upload(env, header, detail, "0100202701011301")
    assert response.status_code == 201, response.json()
    assert response.json()["status"] == "with_errors"
    assert "batch_code_taken" in _codes(env, response.json()["id"])


def test_recipe_of_other_product_is_an_error(env: dict[str, Any]) -> None:
    other = recipe(env["a"], "R-OTRA")
    CodeMapping.objects.create(
        company=env["a"], system="ERPX", kind="recipe", external_code="999", internal_id=other.pk
    )
    line_text = hdr_line("000000000014", "4.000").rsplit(";", 1)[0] + ";999"
    response = upload(
        env, [line_text], [dtl_line("000000000014", "0010", "Z0001", "4.000")], "0100202701011302"
    )
    assert response.status_code == 201, response.json()
    assert "recipe_product_mismatch" in _codes(env, response.json()["id"])


def test_unknown_recipe_code_is_an_error(env: dict[str, Any]) -> None:
    line_text = hdr_line("000000000015", "4.000").rsplit(";", 1)[0] + ";555"
    response = upload(
        env, [line_text], [dtl_line("000000000015", "0010", "Z0001", "4.000")], "0100202701011303"
    )
    assert response.status_code == 201, response.json()
    assert "unknown_recipe" in _codes(env, response.json()["id"])


def test_mapping_can_be_corrected(env: dict[str, Any]) -> None:
    wrong = CodeMapping.objects.create(
        company=env["a"],
        system="ERPX",
        kind="unit",
        external_code="la unidad (LTS)",
        internal_id=unit("L").pk,
    )
    path = f"{API}/code-mappings/{wrong.pk}/"
    fixed = env["corp"].patch(path, {"external_code": "LTS", "system": "ERPY"}, format="json")
    assert fixed.status_code == 200, fixed.json()
    assert (fixed.json()["system"], fixed.json()["external_code"]) == ("ERPY", "LTS")
    event = AuditEvent.objects.filter(entity_id=str(wrong.pk)).latest("created_at")
    assert event.changes["external_code"] == {
        "before": "la unidad (LTS)",
        "after": "LTS",
    }

    CodeMapping.objects.create(
        company=env["a"],
        system="ERPY",
        kind="unit",
        external_code="KGS",
        internal_id=unit("kg").pk,
    )
    repeated = env["corp"].patch(path, {"external_code": "KGS"}, format="json")
    assert repeated.status_code == 409
    assert repeated.json()["code"] == "duplicate_mapping"
