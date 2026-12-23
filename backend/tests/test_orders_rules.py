"""Reglas de órdenes: secuencias, máquina de estados, receta, conflictos, desviación y outbox."""

from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.orders.models import (
    ExecutionOutbox,
    ExecutionRoute,
    OrderNumberSequence,
    PlanningConstraint,
    ProductionOrder,
)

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
    unit,
    users,
)


def raises(constraint: str | tuple[str, ...], sql: str, params: Any = ()) -> None:
    names = (constraint,) if isinstance(constraint, str) else constraint
    with pytest.raises(IntegrityError) as error, transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql, params)
    assert error.value.__cause__.diag.constraint_name in names  # type: ignore[union-attr]


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    clients = users(org)
    rec = approved_recipe(org["a"])
    seq = sequence(org["a"], org["plant_a1"])
    return {**org, **clients, **rec, "seq": seq}


def new_order(env: dict[str, Any], client: str = "plan", **extra: Any) -> dict[str, Any]:
    body = order_body(
        env,
        env["product"],
        recipe_version=str(env["version"].pk),
        line=str(env["line_a"].pk),
        planned_start=iso(START),
        planned_end=iso(END),
    )
    body.update(extra)
    response = post(env[client], "production-orders/", body)
    assert response.status_code == 201, response.json()
    return response.json()


def act(
    env: dict[str, Any], order: dict[str, Any], name: str, client: str = "plan", **body: Any
) -> Any:
    return post(env[client], f"production-orders/{order['id']}/{name}/", body or None)


# --- Secuencias ------------------------------------------------------------------------------------


def seq_post(env: dict[str, Any], path: str, body: dict[str, Any] | None = None) -> Any:
    return post(env["corp"], f"order-number-sequences/{path}", body)


def test_plant_to_company_transition_without_collision(env: dict[str, Any]) -> None:
    first = new_order(env)
    created = seq_post(env, "", {"company": str(env["a"].pk), "prefix": "CORP-"})
    assert created.status_code == 201, created.json()
    corp = created.json()
    assert seq_post(env, f"{corp['id']}/activate/", {"reason": REASON}).status_code == 200
    retired = seq_post(env, f"{env['seq'].pk}/retire/", {"reason": REASON})
    assert retired.status_code == 200, retired.json()
    a1 = new_order(env)
    a2 = new_order(env, "corp", plant=str(env["plant_a2"].pk), line=None)
    assert (a1["order_no"], a2["order_no"]) == ("CORP-00001", "CORP-00002")
    # El número histórico no cambia.
    assert ProductionOrder.objects.get(pk=first["id"]).order_no == "OPM-00001"


def test_collision_returns_409_and_changes_nothing(env: dict[str, Any]) -> None:
    new_order(env)
    # Una corporativa con el mismo espacio de números: retirar la de planta colisionaría.
    corp = seq_post(env, "", {"company": str(env["a"].pk), "prefix": "OPM-"}).json()
    assert seq_post(env, f"{corp['id']}/activate/", {"reason": REASON}).status_code == 200
    response = seq_post(env, f"{env['seq'].pk}/retire/", {"reason": REASON})
    assert response.status_code == 409
    assert response.json()["code"] == "sequence_collision"
    assert OrderNumberSequence.objects.get(pk=env["seq"].pk).status == "active"
    # Reemplazar la de planta por otra que repetiría OPM-00001 también es 409.
    clone = seq_post(env, f"{env['seq'].pk}/clone/", {"next_value": 1}).json()
    response = seq_post(env, f"{clone['id']}/activate/", {"reason": REASON})
    assert response.status_code == 409
    fixed = patch(env["corp"], f"order-number-sequences/{clone['id']}/", {"next_value": 2})
    assert fixed.status_code == 200
    assert seq_post(env, f"{clone['id']}/activate/", {"reason": REASON}).status_code == 200
    assert OrderNumberSequence.objects.get(pk=env["seq"].pk).status == "retired"
    assert new_order(env)["order_no"] == "OPM-00002"


def test_used_sequence_is_immutable(env: dict[str, Any]) -> None:
    new_order(env)
    response = patch(env["corp"], f"order-number-sequences/{env['seq'].pk}/", {"prefix": "NEW-"})
    assert response.status_code == 409
    table = "orders_ordernumbersequence"
    for assignment in (
        "prefix = 'X-'",
        "padding = 7",
        "reset = 'yearly', period_year = 2027",
        "scope = 'company', plant_id = NULL",
        "issued_count = 0",
    ):
        raises(
            ("ord_seq_immutable", "ord_seq_scope_plant", "ord_seq_one_active_company"),
            f"UPDATE {table} SET {assignment} WHERE id = %s",
            [env["seq"].pk],
        )
    raises(
        "ord_seq_transition", f"UPDATE {table} SET status = 'draft' WHERE id = %s", [env["seq"].pk]
    )


def test_company_sequence_does_not_repeat_between_plants(org: dict[str, Any]) -> None:
    clients = users(org)
    rec = approved_recipe(org["a"])
    sequence(org["a"], None, "EMP-")
    env = {**org, **clients, **rec}
    numbers = [
        new_order(env, "corp", plant=str(org["plant_a1"].pk), line=None)["order_no"],
        new_order(env, "corp", plant=str(org["plant_a2"].pk), line=None)["order_no"],
        new_order(env, "corp", plant=str(org["plant_a1"].pk), line=None)["order_no"],
    ]
    assert numbers == ["EMP-00001", "EMP-00002", "EMP-00003"]


def test_same_order_no_same_plant_rejected_by_postgresql(env: dict[str, Any]) -> None:
    order = ProductionOrder.objects.get(pk=new_order(env)["id"])
    raises(
        "ord_order_no_uniq",
        "INSERT INTO orders_productionorder (id, company_id, plant_id, order_no, origin, product_id,"
        " planned_quantity, produced_quantity, uom_id, priority, status, deviation_status,"
        " deviation_summary, notes, status_reason, deviation_reason, source_system, external_no,"
        " external_type, content_hash, erp_batch_code, erp_recipe_code, created_at, updated_at)"
        " SELECT gen_random_uuid(), company_id, plant_id, order_no, origin, product_id,"
        " planned_quantity, 0, uom_id, priority, 'draft', 'none', '[]', '', '', '', '', '', '', '',"
        " '', '', now(), now() FROM orders_productionorder WHERE id = %s",
        [order.pk],
    )


def test_no_sequence_is_409(org: dict[str, Any]) -> None:
    clients = users(org)
    rec = approved_recipe(org["a"])
    response = post(clients["corp"], "production-orders/", order_body(org, rec["product"]))
    assert response.status_code == 409
    assert response.json()["code"] == "no_sequence"


# --- Máquina de estados -----------------------------------------------------------------------------


def test_invalid_transitions(env: dict[str, Any]) -> None:
    order = new_order(env)
    assert act(env, order, "release").status_code == 409
    assert act(env, order, "resume", reason=REASON).status_code == 409
    assert act(env, order, "hold", reason=REASON).status_code == 409
    assert act(env, order, "cancel").status_code == 400  # motivo obligatorio
    assert act(env, order, "cancel", reason=REASON).status_code == 200
    assert act(env, order, "cancel", reason=REASON).status_code == 409
    assert act(env, order, "validate").status_code == 409
    table = "orders_productionorder"
    other = new_order(env)
    raises(
        "ord_order_transition",
        f"UPDATE {table} SET status = 'completed' WHERE id = %s",
        [other["id"]],
    )
    raises(
        "ord_order_identity", f"UPDATE {table} SET order_no = 'X-1' WHERE id = %s", [other["id"]]
    )


def test_released_order_is_immutable_in_the_database(env: dict[str, Any]) -> None:
    order = new_order(env)
    act(env, order, "validate")
    assert act(env, order, "release").status_code == 200
    table = "orders_productionorder"
    raises(
        "ord_order_immutable",
        f"UPDATE {table} SET planned_quantity = 5 WHERE id = %s",
        [order["id"]],
    )
    raises("ord_order_immutable", f"UPDATE {table} SET priority = 1 WHERE id = %s", [order["id"]])
    assert (
        patch(env["plan"], f"production-orders/{order['id']}/", {"priority": 1}).status_code == 409
    )
    response = act(
        env,
        order,
        "reschedule",
        planned_start=iso(START + timedelta(days=1)),
        planned_end=iso(END + timedelta(days=1)),
        reason=REASON,
    )
    assert response.status_code == 409


def test_release_requires_effective_recipe(env: dict[str, Any]) -> None:
    early = START.replace(year=2026)
    order = new_order(env, planned_start=iso(early), planned_end=iso(early + timedelta(hours=2)))
    act(env, order, "validate")
    response = act(env, order, "release")
    assert response.status_code == 409
    assert response.json()["code"] == "recipe_not_effective"
    # Versión obsoleta: error claro.
    order2 = new_order(env)
    act(env, order2, "validate")
    version = env["version"]
    version.status = "obsolete"
    version.obsoleted_at = timezone.now()
    version.obsoleted_by = version.approved_by
    version.save()
    response = act(env, order2, "release")
    assert response.status_code == 409
    assert response.json()["code"] == "recipe_not_approved"


def test_recipe_of_another_product_rejected(env: dict[str, Any]) -> None:
    other = approved_recipe(env["a"], "REC-2")
    body = order_body(env, env["product"], recipe_version=str(other["version"].pk))
    response = post(env["plan"], "production-orders/", body)
    assert response.status_code == 409
    assert response.json()["code"] == "recipe_product_mismatch"


# --- Conflictos -------------------------------------------------------------------------------------


def test_overlap_informs_and_blocking_window_blocks_release(env: dict[str, Any]) -> None:
    first = new_order(env)
    second = new_order(env)
    act(env, first, "validate")
    act(env, second, "validate")
    conflicts = get(
        env["plan"],
        "planning/conflicts/",
        plant=str(env["plant_a1"].pk),
        **{"from": iso(START - timedelta(days=1)), "to": iso(END + timedelta(days=1))},
    )
    assert conflicts.status_code == 200, conflicts.json()
    kinds = [c["kind"] for c in conflicts.json()["results"]]
    assert kinds.count("overlap") == 1
    assert act(env, first, "release").status_code == 200  # el solape solo informa
    PlanningConstraint.objects.create(
        company=env["a"],
        plant=env["plant_a1"],
        line=env["line_a"],
        kind="unavailable",
        starts_at=START,
        ends_at=END,
        blocks_release=True,
        description="Mantenimiento",
    )
    response = act(env, second, "release")
    assert response.status_code == 409 and response.json()["code"] == "planning_conflict"
    moved = act(
        env,
        second,
        "reschedule",
        planned_start=iso(END),
        planned_end=iso(END + timedelta(hours=8)),
        reason=REASON,
    )
    assert moved.status_code == 200
    assert act(env, second, "release").status_code == 200
    queue = get(env["op"], f"production-lines/{env['line_a'].pk}/queue/").json()["results"]
    assert [o["id"] for o in queue] == [first["id"], second["id"]]


def test_capacity_constraint(env: dict[str, Any]) -> None:
    order = new_order(env)  # 2000 kg en 8 h = 250 kg/h
    act(env, order, "validate")
    PlanningConstraint.objects.create(
        company=env["a"],
        plant=env["plant_a1"],
        line=env["line_a"],
        kind="capacity",
        starts_at=START - timedelta(days=1),
        ends_at=END + timedelta(days=1),
        capacity_per_hour=200,
        capacity_uom=unit("kg"),
        blocks_release=True,
    )
    response = act(env, order, "release")
    assert response.status_code == 409
    assert "250" in response.json()["fields"]["planning"][0]


# --- Desviación de una orden importada ------------------------------------------------------------


def test_imported_deviation_blocks_until_accepted(env: dict[str, Any]) -> None:
    from apps.orders import services
    from apps.orders.models import OrderRequirement

    order = ProductionOrder.objects.create(
        company=env["a"],
        plant=env["plant_a1"],
        order_no="IMP-1",
        origin="file_import",
        source_system="ERPX",
        external_no="E-1",
        product=env["product"],
        planned_quantity=1000,
        uom=unit("kg"),
        line=env["line_a"],
        planned_start=START,
        planned_end=END,
    )
    OrderRequirement.objects.create(
        company=env["a"],
        order=order,
        line_no=1,
        material=env["mats"][0],
        quantity=700,
        uom=unit("kg"),
        source="import",
    )
    OrderRequirement.objects.create(
        company=env["a"],
        order=order,
        line_no=2,
        material=env["mats"][1],
        quantity=300,
        uom=unit("kg"),
        source="import",
    )
    response = patch(
        env["plan"], f"production-orders/{order.pk}/", {"recipe_version": str(env["version"].pk)}
    )
    assert response.status_code == 200, response.json()
    detail = get(env["plan"], f"production-orders/{order.pk}/").json()
    assert detail["deviation"]["status"] == "pending"
    assert {d["difference"] for d in detail["deviation"]["differences"]} == {"100", "-100"}
    assert act(env, {"id": str(order.pk)}, "validate").status_code == 200
    blocked = act(env, {"id": str(order.pk)}, "release")
    assert blocked.status_code == 409 and "deviation" in blocked.json()["fields"]
    assert act(env, {"id": str(order.pk)}, "accept-deviation", reason=REASON).status_code == 200
    assert act(env, {"id": str(order.pk)}, "release").status_code == 200
    # Los requerimientos importados mandan: la receta no se tocó.
    assert sorted(r.quantity for r in OrderRequirement.objects.filter(order=order)) == [300, 700]
    assert services is not None


# --- Bandeja de salida --------------------------------------------------------------------------------


def test_outbox_only_pending_or_cancelled(env: dict[str, Any]) -> None:
    ExecutionRoute.objects.create(
        company=env["a"], plant=env["plant_a1"], line=env["line_a"], target="hmi_lite"
    )
    order = new_order(env)
    act(env, order, "validate")
    act(env, order, "release")
    message = ExecutionOutbox.objects.get()
    assert message.target == "hmi_lite" and message.status == "pending"
    table = "orders_executionoutbox"
    raises(
        ("ord_outbox_status_valid", "ord_outbox_transition"),
        f"UPDATE {table} SET status = 'published' WHERE id = %s",
        [message.pk],
    )
    raises(
        ("ord_outbox_immutable", "ord_outbox_transition"),
        f"UPDATE {table} SET payload = '{{}}' WHERE id = %s",
        [message.pk],
    )
    raises(
        "ord_outbox_one_pending",
        f"INSERT INTO {table} (id, company_id, plant_id, order_id, message_id, contract_version,"
        " target, payload, payload_sha256, status, correlation_id, cancel_reason, created_at)"
        " SELECT gen_random_uuid(), company_id, plant_id, order_id, gen_random_uuid(),"
        " contract_version, target, payload, payload_sha256, 'pending', '', '', now()"
        f" FROM {table} WHERE id = %s",
        [message.pk],
    )


def test_release_without_route_creates_no_message(env: dict[str, Any]) -> None:
    order = new_order(env)
    act(env, order, "validate")
    assert act(env, order, "release").status_code == 200
    assert ExecutionOutbox.objects.count() == 0
    response = get(env["plan"], f"production-orders/{order['id']}/execution-message/")
    assert response.status_code == 404
