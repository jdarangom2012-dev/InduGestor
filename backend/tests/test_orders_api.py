"""API de órdenes manuales: numeración, ciclo de vida, receta, bandeja de salida y alcance."""

from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.orders.models import ExecutionOutbox, ExecutionRoute, OrderRequirement, ProductionOrder

from .orders_support import (
    END,
    REASON,
    START,
    approved_recipe,
    get,
    iso,
    order_body,
    patch,
    post,
    sequence,
    users,
)


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    rec = approved_recipe(org["a"])
    sequence(org["a"], org["plant_a1"])
    return {**org, **clients, **rec}


def create(env: dict[str, Any], **extra: Any) -> dict[str, Any]:
    body = order_body(
        env,
        env["product"],
        recipe_version=str(env["version"].pk),
        line=str(env["line_a"].pk),
        planned_start=iso(START),
        planned_end=iso(END),
        **extra,
    )
    response = post(env["plan"], "production-orders/", body)
    assert response.status_code == 201, response.json()
    return response.json()


def test_manual_order_numbering_and_scaled_requirements(env: dict[str, Any]) -> None:
    first = create(env)
    second = create(env)
    assert first["order_no"] == "OPM-00001"
    assert second["order_no"] == "OPM-00002"
    assert first["status"] == "draft"
    reqs = get(env["plan"], f"production-orders/{first['id']}/requirements/").json()
    assert [r["quantity"] for r in reqs["results"]] == ["1200", "800"]
    assert AuditEvent.objects.filter(action="orders.order_created").count() == 2


def test_full_lifecycle_with_outbox(env: dict[str, Any]) -> None:
    ExecutionRoute.objects.create(company=env["a"], plant=env["plant_a1"], target="existing_scada")
    order = create(env)
    oid = order["id"]
    assert post(env["plan"], f"production-orders/{oid}/validate/").status_code == 200
    released = post(env["plan"], f"production-orders/{oid}/release/")
    assert released.status_code == 200, released.json()
    data = released.json()
    assert data["status"] == "released"
    assert data["integration"]["label"] == "Pendiente de integración; no transmitida"
    message = get(env["plan"], f"production-orders/{oid}/execution-message/").json()
    assert message["transmitted"] is False
    assert message["payload"]["order"]["order_no"] == "OPM-00001"
    assert message["payload"]["contract_version"] == "1.0"
    assert len(message["payload"]["components"]) == 2
    queue = get(env["op"], f"production-lines/{env['line_a'].pk}/queue/").json()
    assert [o["order_no"] for o in queue["results"]] == ["OPM-00001"]
    held = post(env["plan"], f"production-orders/{oid}/hold/", {"reason": REASON})
    assert held.json()["status"] == "held"
    assert ExecutionOutbox.objects.get().status == "cancelled"
    assert (
        post(env["plan"], f"production-orders/{oid}/resume/", {"reason": REASON}).json()["status"]
        == "planned"
    )
    assert post(env["plan"], f"production-orders/{oid}/release/").status_code == 200
    assert ExecutionOutbox.objects.filter(status="pending").count() == 1
    cancelled = post(env["plan"], f"production-orders/{oid}/cancel/", {"reason": REASON})
    assert cancelled.json()["status"] == "cancelled"
    assert not ExecutionOutbox.objects.filter(status="pending").exists()
    history = get(env["plan"], f"production-orders/{oid}/history/").json()["results"]
    assert [h["action"] for h in history][:2] == ["cancelled", "released"]


def test_release_requires_recipe_and_dates(env: dict[str, Any]) -> None:
    response = post(env["plan"], "production-orders/", order_body(env, env["product"]))
    oid = response.json()["id"]
    response = post(env["plan"], f"production-orders/{oid}/validate/")
    assert response.status_code == 409
    assert set(response.json()["fields"]) == {"planned_start", "planned_end"}


def test_split_preserves_totals(env: dict[str, Any]) -> None:
    order = create(env)
    response = post(
        env["plan"],
        f"production-orders/{order['id']}/split/",
        {"parts": [{"quantity": "700"}, {"quantity": "300.5"}], "reason": REASON},
    )
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["order"]["planned_quantity"] == "999.5"
    assert [c["order_no"] for c in body["children"]] == ["OPM-00002", "OPM-00003"]
    for mat in env["mats"]:
        total = sum((r.quantity for r in OrderRequirement.objects.filter(material=mat)), Decimal(0))
        assert total == Decimal("1200" if mat == env["mats"][0] else "800")


def test_scope_and_permissions(env: dict[str, Any]) -> None:
    order = create(env)
    oid = order["id"]
    assert get(env["b"], f"production-orders/{oid}/").status_code == 404
    assert get(env["plan2"], f"production-orders/{oid}/").status_code == 404
    assert post(env["op"], f"production-orders/{oid}/validate/").status_code == 403
    assert AuditEvent.objects.filter(action="orders.denied").exists()
    # Referencia ajena en el cuerpo: 400 neutral.
    foreign = post(
        env["plan"],
        "production-orders/",
        order_body(env, env["product"], plant=str(env["plant_b"].pk)),
    )
    assert foreign.status_code == 400
    assert foreign.json()["fields"]["plant"] == ["No existe o no tienes acceso."]
    response = patch(env["plan"], f"production-orders/{oid}/", {"order_no": "X"})
    assert response.status_code == 400


def test_order_no_unique_per_plant_but_not_across_plants(env: dict[str, Any]) -> None:
    sequence(env["a"], env["plant_a2"])
    create(env)
    other = post(
        env["corp"],
        "production-orders/",
        order_body(env, env["product"], plant=str(env["plant_a2"].pk)),
    )
    assert other.status_code == 201, other.json()
    assert other.json()["order_no"] == "OPM-00001"
    assert ProductionOrder.objects.filter(order_no="OPM-00001").count() == 2
