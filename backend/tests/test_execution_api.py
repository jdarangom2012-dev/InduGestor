"""Ejecución manual (Sprint 07): inicio, pausa, declaraciones, correcciones, cierre y aborto."""

from decimal import Decimal
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.execution.models import ExecutionEvent, ProductionDeclaration, ProductionRun
from apps.orders.models import ExecutionOutbox, ExecutionRoute, ProductionOrder

from .conftest import client_for
from .execution_support import (
    Clock,
    act,
    build,
    clock,  # noqa: F401
    get,
    released_order,
    run_act,
    start,
    started,
)
from .orders_support import post, unit


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:  # noqa: F811
    return build(org)


def reason(env: dict[str, Any], category: str) -> str:
    return str(env["reasons"][category].pk)


def declare(env: dict[str, Any], run: dict[str, Any], client: str = "op", **body: Any) -> Any:
    return run_act(env, run, "declare", client, body)


def complete(env: dict[str, Any], run: dict[str, Any], client: str = "op", **body: Any) -> Any:
    return run_act(env, run, "complete", client, {"confirm_summary": True, **body})


# --- Inicio --------------------------------------------------------------------------------------


def test_start_creates_run_batch_snapshot_and_moves_order(env: dict[str, Any]) -> None:
    order = released_order(env)
    response = start(env, order)
    assert response.status_code == 201, response.json()
    run = response.json()
    assert run["status"] == "running"
    assert run["batch"]["code"] == "LOT-00001"
    assert run["batch"]["quality_status"] == "pending"
    assert run["assigned_quantity"] == "1000.000000"
    assert run["shift"]["code"] == "T1"
    assert run["line_mode"] == "continuous" and run["planned_cycles"] is None
    assert run["snapshot"]["recipe"]["content_hash"] == env["version"].content_hash
    assert [r["material"]["code"] for r in run["snapshot"]["requirements"]] == [
        "REC-1-M1",
        "REC-1-M2",
    ]
    assert [o["user"]["username"] for o in run["operators"]] == ["x.op"]
    assert ProductionOrder.objects.get(pk=order["id"]).status == "in_progress"
    events = ExecutionEvent.objects.filter(run_id=run["id"])
    assert [e.event_type for e in events] == ["run_started"]
    assert AuditEvent.objects.filter(action="execution.run_started").count() == 1
    # La bandeja de salida del Sprint 06 no cambia.
    assert not ExecutionOutbox.objects.exclude(status="pending").exists()


def test_start_requires_idempotency_key(env: dict[str, Any]) -> None:
    order = released_order(env)
    response = env["op"].post(
        f"/api/v1/production-orders/{order['id']}/start-run/",
        {"line": str(env["line_a"].pk)},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["code"] == "idempotency_key_required"


def test_start_rejections(env: dict[str, Any]) -> None:
    order = released_order(env)
    assert start(env, order, quantity="1500").json()["code"] == "quantity_exceeds_pending"
    assert start(env, order, "aud").status_code == 403
    assert start(env, order, "other").status_code == 404
    assert start(env, order, "b").status_code == 404
    other_line = act(
        env["op"],
        f"production-orders/{order['id']}/start-run/",
        {"line": str(env["line_a"].pk), "batch_code": "EXT-1"},
    )
    assert other_line.json()["code"] == "external_batch_code_not_allowed"
    started(env, order)
    second = released_order(env)
    assert start(env, second).json()["code"] == "line_busy"


def test_no_active_shift_and_supervisor_choice(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    order = released_order(env)
    clock.advance(hours=8)  # 16:00 local, sin turno
    response = start(env, order)
    assert response.status_code == 409 and response.json()["code"] == "no_active_shift"
    shift = str(env["shift_a"].pk)
    assert start(env, order, shift=shift, shift_reason="Turno extendido").status_code == 403
    missing = start(env, order, "sup", shift=shift)
    assert missing.status_code == 400 and "shift_reason" in missing.json()["fields"]
    chosen = start(env, order, "sup", shift=shift, shift_reason="Turno extendido")
    assert chosen.status_code == 201, chosen.json()
    assert chosen.json()["shift"]["code"] == "T1"


def test_scada_line_is_read_only(env: dict[str, Any]) -> None:
    order = released_order(env)
    ExecutionRoute.objects.create(
        company=env["a"], plant=env["plant_a1"], line=env["line_a"], target="existing_scada"
    )
    response = start(env, order)
    assert response.status_code == 409
    assert response.json()["code"] == "execution_owned_externally"
    state = get(env["op"], f"terminals/{env['line_a'].pk}/state/")
    assert state.status_code == 200
    assert state.json()["manual"] is False
    assert state.json()["mode_label"] == "Control externo; solo consulta."


def test_route_change_blocked_with_open_run(env: dict[str, Any]) -> None:
    started(env)
    body = {"plant": str(env["plant_a1"].pk), "line": str(env["line_a"].pk), "target": "hmi_lite"}
    response = post(env["planner"], "execution-routes/", body)
    assert response.status_code == 409 and response.json()["code"] == "active_run"
    plant_route = post(
        env["planner"],
        "execution-routes/",
        {"plant": str(env["plant_a1"].pk), "target": "hmi_lite"},
    )
    assert plant_route.status_code == 409 and plant_route.json()["code"] == "active_run"


# --- Declaraciones y correcciones ---------------------------------------------------------------


def test_declare_and_compensate(env: dict[str, Any]) -> None:
    run = started(env)
    bad = declare(env, run, good_qty="0", rejected_qty="0")
    assert bad.status_code == 400
    negative = declare(env, run, good_qty="-1")
    assert negative.status_code == 400
    first = declare(env, run, good_qty="600", rejected_qty="5")
    assert first.status_code == 201, first.json()
    declaration = first.json()["declaration"]
    assert first.json()["run"]["summary"]["good"] == "600.000000"
    assert ProductionOrder.objects.get(pk=run["order"]["id"]).produced_quantity == Decimal(600)
    # Corrección sin permiso reforzado (operario).
    denied = declare(
        env, run, corrects=declaration["id"], good_qty="-50", reason=reason(env, "correction")
    )
    assert denied.status_code == 403
    too_much = declare(
        env,
        run,
        "sup",
        corrects=declaration["id"],
        rejected_qty="-6",
        reason=reason(env, "correction"),
    )
    assert too_much.status_code == 409 and too_much.json()["code"] == "negative_total"
    fixed = declare(
        env,
        run,
        "sup",
        corrects=declaration["id"],
        good_qty="-50",
        reason=reason(env, "correction"),
    )
    assert fixed.status_code == 201, fixed.json()
    assert fixed.json()["declaration"]["kind"] == "correction"
    assert fixed.json()["run"]["summary"]["good"] == "550.000000"
    original = ProductionDeclaration.objects.get(pk=declaration["id"])
    assert original.good_qty == Decimal(600)
    assert ProductionOrder.objects.get(pk=run["order"]["id"]).produced_quantity == Decimal(550)
    types = list(
        ExecutionEvent.objects.filter(run_id=run["id"]).values_list("event_type", flat=True)
    )
    assert types == ["run_started", "quantity_declared", "declaration_corrected"]


def test_unit_conversion_and_dimension(env: dict[str, Any]) -> None:
    run = started(env)
    converted = declare(env, run, good_qty="0.5", uom=str(unit("t").pk))
    assert converted.status_code == 201, converted.json()
    assert converted.json()["declaration"]["good_qty"] == "500.000000"
    wrong = declare(env, run, good_qty="1", uom=str(unit("L").pk))
    assert wrong.status_code == 409 and wrong.json()["code"] == "uom_not_convertible"


def test_overproduction_tolerance(env: dict[str, Any]) -> None:
    run = started(env)
    over = declare(env, run, good_qty="1000.000001")
    assert over.status_code == 409 and over.json()["code"] == "overproduction_exceeded"
    from apps.execution.models import ExecutionPolicy

    ExecutionPolicy.objects.create(company=env["a"], overproduction_tolerance=Decimal(5))
    assert declare(env, run, good_qty="1050").status_code == 201


# --- Pausa, cierre y aborto ----------------------------------------------------------------------


def test_pause_resume_and_complete(env: dict[str, Any]) -> None:
    run = started(env)
    needs = run_act(env, run, "pause", body={"reason": reason(env, "pause_comment")})
    assert needs.status_code == 400 and "comment" in needs.json()["fields"]
    paused = run_act(env, run, "pause", body={"reason": reason(env, "pause")})
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    assert paused.json()["open_pause"]["reason"]["code"] == "PAUSE-1"
    assert declare(env, run, good_qty="1").json()["code"] == "pause_open"
    assert complete(env, run).json()["code"] == "pause_open"
    assert (
        run_act(env, run, "pause", body={"reason": reason(env, "pause")}).json()["code"]
        == "pause_open"
    )
    resumed = run_act(env, run, "resume")
    assert resumed.status_code == 200 and resumed.json()["status"] == "running"
    assert complete(env, run).json()["code"] == "no_declarations"
    declare(env, run, good_qty="1000")
    missing = run_act(env, run, "complete", body={})
    assert missing.status_code == 400 and "confirm_summary" in missing.json()["fields"]
    done = complete(env, run)
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "completed"
    order = ProductionOrder.objects.get(pk=run["order"]["id"])
    assert order.status == "completed" and order.produced_quantity == Decimal(1000)
    assert run_act(env, run, "resume").json()["code"] == "run_closed"


def test_short_close_rules_and_second_run(env: dict[str, Any]) -> None:
    run = started(env)
    declare(env, run, good_qty="600")
    assert complete(env, run).json()["code"] == "quantity_not_reached"
    assert complete(env, run, "sup").json()["code"] == "quantity_not_reached"
    no_reason = complete(env, run, "sup", short_close=True)
    assert no_reason.status_code == 400 and "reason" in no_reason.json()["fields"]
    closed = complete(env, run, "sup", short_close=True, reason="Falta materia prima")
    assert closed.status_code == 200, closed.json()
    assert closed.json()["short_closed"] and closed.json()["deviation"]
    order = ProductionOrder.objects.get(pk=run["order"]["id"])
    assert order.status == "in_progress" and order.produced_quantity == Decimal(600)
    second = started(env, {"id": str(order.pk)})
    assert second["run_no"] == 2 and second["assigned_quantity"] == "400.000000"
    assert second["batch"]["code"] == "LOT-00002"
    declare(env, second, good_qty="400")
    assert complete(env, second).status_code == 200
    assert ProductionOrder.objects.get(pk=order.pk).status == "completed"


def test_short_close_within_tolerance(env: dict[str, Any]) -> None:
    from apps.execution.models import ExecutionPolicy

    ExecutionPolicy.objects.create(company=env["a"], short_close_tolerance=Decimal(2))
    run = started(env)
    declare(env, run, good_qty="985")
    closed = complete(env, run, "sup", short_close=True)
    assert closed.status_code == 200, closed.json()
    assert closed.json()["short_closed"] and not closed.json()["deviation"]


def test_abort_holds_order_then_resume_and_cancel(env: dict[str, Any]) -> None:
    run = started(env)
    run_act(env, run, "pause", body={"reason": reason(env, "pause")})
    denied = run_act(env, run, "abort", body={"reason": reason(env, "abort"), "comment": "x"})
    assert denied.status_code == 403, denied.json()
    needs = run_act(env, run, "abort", "sup", {"reason": reason(env, "abort")})
    assert needs.status_code == 400
    aborted = run_act(
        env, run, "abort", "sup", {"reason": reason(env, "abort"), "comment": "Falla"}
    )
    assert aborted.status_code == 200, aborted.json()
    assert aborted.json()["status"] == "aborted" and aborted.json()["open_pause"] is None
    order = ProductionOrder.objects.get(pk=run["order"]["id"])
    assert order.status == "held"
    resumed = post(
        env["planner"],
        f"production-orders/{order.pk}/resume/",
        {"reason": "Revisado por supervisión"},
    )
    assert resumed.status_code == 200 and resumed.json()["status"] == "planned"
    cancelled = post(
        env["planner"],
        f"production-orders/{order.pk}/cancel/",
        {"reason": "Sin material disponible"},
    )
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"


def test_operators_assigned_only_can_operate(env: dict[str, Any]) -> None:
    run = started(env)
    assert declare(env, run, "op2", good_qty="1").status_code == 403
    assert (
        run_act(
            env,
            run,
            "operators",
            "op",
            {"add": [str(env["users"]["op2"].public_id)], "reason": "Apoyo en la línea"},
        ).status_code
        == 403
    )
    added = run_act(
        env,
        run,
        "operators",
        "sup",
        {"add": [str(env["users"]["op2"].public_id)], "reason": "Apoyo en la línea"},
    )
    assert added.status_code == 200, added.json()
    assert declare(env, run, "op2", good_qty="1").status_code == 201
    outsider = run_act(
        env,
        run,
        "operators",
        "sup",
        {"add": [str(env["users"]["other"].public_id)], "reason": "Apoyo en la línea"},
    )
    assert outsider.status_code == 400
    removed = run_act(
        env,
        run,
        "operators",
        "sup",
        {"remove": [str(env["users"]["op2"].public_id)], "reason": "Fin del apoyo"},
    )
    assert removed.status_code == 200
    assert declare(env, run, "op2", good_qty="1").status_code == 403


def test_timeline_and_lists(env: dict[str, Any]) -> None:
    run = started(env)
    declare(env, run, good_qty="10")
    timeline = get(env["aud"], f"production-runs/{run['id']}/timeline/")
    assert timeline.status_code == 200
    assert [e["seq"] for e in timeline.json()["results"]] == [1, 2]
    assert get(env["b"], f"production-runs/{run['id']}/timeline/").status_code == 404
    runs = get(env["aud"], f"production-orders/{run['order']['id']}/runs/")
    assert runs.status_code == 200 and runs.json()["count"] == 1
    batches = get(env["aud"], "batches/")
    assert batches.json()["results"][0]["code"] == "LOT-00001"
    state = get(env["op"], f"terminals/{env['line_a'].pk}/state/")
    assert state.json()["active_run"]["id"] == run["id"]
    assert state.json()["assigned"] is True


def test_device_time_never_orders_events(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    run = started(env)
    declare(env, run, good_qty="1", device_time="2020-01-01T00:00:00Z")
    events = ExecutionEvent.objects.filter(run_id=run["id"]).order_by("seq")
    assert events[1].device_time.year == 2020
    assert events[1].occurred_at >= events[0].occurred_at
    assert ProductionRun.objects.get(pk=run["id"]).next_event_seq == 3


def test_idempotent_replay_and_conflict(env: dict[str, Any]) -> None:
    run = started(env)
    first = run_act(env, run, "declare", body={"good_qty": "5"}, idem="k-1")
    again = run_act(env, run, "declare", body={"good_qty": "5"}, idem="k-1")
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert first.json() == again.json()
    assert ProductionDeclaration.objects.filter(run_id=run["id"]).count() == 1
    other = run_act(env, run, "declare", body={"good_qty": "6"}, idem="k-1")
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
    # Otro usuario con la misma clave: alcance independiente.
    run_act(
        env,
        run,
        "operators",
        "sup",
        {"add": [str(env["users"]["op2"].public_id)], "reason": "Apoyo en la línea"},
    )
    mine = run_act(env, run, "declare", "op2", {"good_qty": "5"}, idem="k-1")
    assert mine.status_code == 201 and mine.headers.get("Idempotent-Replayed") is None


def test_idempotency_key_expires(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    run = started(env)
    run_act(env, run, "declare", body={"good_qty": "5"}, idem="k-exp")
    clock.advance(hours=25)
    # Otro día: nuevas sesiones y primero el relevo de turno pendiente.
    env["sup"] = client_for(env["users"]["sup"])
    env["op"] = client_for(env["users"]["op"])
    relief = run_act(
        env, run, "handover", "sup", {"operators": [str(env["users"]["op"].public_id)]}
    )
    assert relief.status_code == 200, relief.json()
    again = run_act(env, run, "declare", body={"good_qty": "5"}, idem="k-exp")
    assert again.status_code == 201 and again.headers.get("Idempotent-Replayed") is None
    assert ProductionDeclaration.objects.filter(run_id=run["id"]).count() == 2
