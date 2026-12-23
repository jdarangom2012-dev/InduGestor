"""Ejecución (Sprint 07): relevo de turno, ciclos, lotes e integridad directa en PostgreSQL."""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.execution.models import (
    Batch,
    BatchNumberSequence,
    ExecutionEvent,
    ExecutionPolicy,
    ProductionDeclaration,
    ProductionRun,
)
from apps.orders.models import ExecutionRoute

from .execution_support import (
    Clock,
    build,
    clock,  # noqa: F401
    cycles_line,
    extra_shifts,
    get,
    released_order,
    run_act,
    start,
    started,
)


@pytest.fixture
def env(org: dict[str, Any], clock: Clock) -> dict[str, Any]:  # noqa: F811
    return build(org)


def declare(env: dict[str, Any], run: dict[str, Any], client: str = "op", **body: Any) -> Any:
    return run_act(env, run, "declare", client, body)


def raises(constraint: str | tuple[str, ...], sql: str, params: Any = ()) -> None:
    names = (constraint,) if isinstance(constraint, str) else constraint
    with pytest.raises(IntegrityError) as error, transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql, params)
    assert error.value.__cause__.diag.constraint_name in names  # type: ignore[union-attr]


# --- Turnos y relevo ------------------------------------------------------------------------------


def test_shift_change_requires_handover(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    extra_shifts(env["plant_a1"])
    run = started(env)
    pause_reason = str(env["reasons"]["pause"].pk)
    clock.advance(hours=7)  # 15:00 local: turno T2
    state = get(env["op"], f"terminals/{env['line_a'].pk}/state/").json()
    assert state["current_shift"]["code"] == "T2"
    assert state["active_run"]["handover_required"] is True
    blocked = declare(env, run, good_qty="1")
    assert blocked.status_code == 409 and blocked.json()["code"] == "handover_required"
    for name, body in (
        ("complete", {"confirm_summary": True}),
        ("operators", {"add": [str(env["users"]["op2"].public_id)], "reason": "Cambio de equipo"}),
    ):
        response = run_act(env, run, name, "sup", body)
        assert response.json()["code"] == "handover_required", name
    # Pausar sigue permitido; reanudar no.
    assert run_act(env, run, "pause", body={"reason": pause_reason}).status_code == 200
    assert run_act(env, run, "resume").json()["code"] == "handover_required"
    assert (
        run_act(
            env, run, "handover", "op", {"operators": [str(env["users"]["op2"].public_id)]}
        ).status_code
        == 403
    )
    relief = run_act(
        env, run, "handover", "sup", {"operators": [str(env["users"]["op2"].public_id)]}
    )
    assert relief.status_code == 200, relief.json()
    data = relief.json()
    assert data["current_shift"]["code"] == "T2" and data["handover_required"] is False
    assert [o["user"]["username"] for o in data["operators"] if o["assigned_to"] is None] == [
        "x.op2"
    ]
    assert data["shift"]["code"] == "T1"  # el turno de inicio no cambia
    assert run_act(env, run, "resume", "op2").status_code == 200
    assert declare(env, run, "op2", good_qty="1").json()["declaration"]["shift"] == "T2"
    assert declare(env, run, "op", good_qty="1").status_code == 403
    types = list(
        ExecutionEvent.objects.filter(run_id=run["id"]).values_list("event_type", flat=True)
    )
    assert "shift_changed" in types and "handover_completed" in types


def test_midnight_shift_belongs_to_start_date(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    extra_shifts(env["plant_a1"])
    clock.set(clock.moment.replace(hour=4))  # 23:00 local del 28 de febrero
    run = started(env)
    assert run["shift"]["code"] == "T3" and run["shift"]["date"] == "2027-02-28"
    clock.advance(hours=3)  # 02:00 local del 1 de marzo: mismo turno T3
    assert declare(env, run, good_qty="1").status_code == 201


def test_gap_without_shift_is_not_a_change(env: dict[str, Any], clock: Clock) -> None:  # noqa: F811
    run = started(env)
    clock.advance(hours=4)  # 12:00 local, aún T1
    assert declare(env, run, good_qty="1").status_code == 201
    clock.advance(hours=4)  # 16:00 local: sin turno vigente
    assert declare(env, run, good_qty="1").status_code == 201


# --- Ciclos (baches) ------------------------------------------------------------------------------


def test_cycles_planned_and_declared(env: dict[str, Any]) -> None:
    cycles_line(env, "400", "kg")
    run = started(env)
    assert run["line_mode"] == "cycles" and run["planned_cycles"] == 3
    assert run["snapshot"]["cycles"]["capacity_in_order_uom"] == "400.000000"
    assert declare(env, run, good_qty="400").json()["fields"].get("cycle_no")
    assert declare(env, run, good_qty="400", cycle_no=4).status_code == 400
    first = declare(env, run, good_qty="400", cycle_no=1)
    assert first.status_code == 201, first.json()
    assert first.json()["run"]["summary"]["cycles"]["declared"] == 1


def test_cycles_capacity_converted(env: dict[str, Any]) -> None:
    cycles_line(env, "0.25", "t")
    assert started(env)["planned_cycles"] == 4


def test_cycles_capacity_missing_or_incompatible(env: dict[str, Any]) -> None:
    equipment = cycles_line(env, "400", "L")
    order = released_order(env)
    wrong = start(env, order)
    assert wrong.status_code == 409 and wrong.json()["code"] == "cycle_capacity_incompatible_uom"
    equipment.cycle_capacity = None
    equipment.cycle_capacity_uom = None
    equipment.save()
    missing = start(env, order)
    assert missing.status_code == 409 and missing.json()["code"] == "cycle_capacity_missing"


def test_continuous_line_rejects_cycle_no(env: dict[str, Any]) -> None:
    run = started(env)
    assert declare(env, run, good_qty="1", cycle_no=1).status_code == 400


def test_line_config_locked_with_open_run(env: dict[str, Any]) -> None:
    started(env)
    response = env["planner"].put(
        f"/api/v1/production-lines/{env['line_a'].pk}/execution-config/",
        {"mode": "continuous"},
        format="json",
    )
    assert response.status_code == 409 and response.json()["code"] == "active_run"


# --- Lotes ----------------------------------------------------------------------------------------


def test_external_batch_code_policy(env: dict[str, Any]) -> None:
    ExecutionPolicy.objects.create(company=env["a"], allow_external_batch_code=True)
    run = started(env, batch_code="CLIENTE-77")
    assert run["batch"]["code"] == "CLIENTE-77"
    order = released_order(env)
    run_act(
        env, run, "abort", "sup", {"reason": str(env["reasons"]["abort"].pk), "comment": "Prueba"}
    )
    duplicate = start(env, order, batch_code="cliente-77")
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "duplicate_batch_code"


def test_yearly_sequence_reset(env: dict[str, Any]) -> None:
    BatchNumberSequence.objects.create(
        company=env["a"], plant=env["plant_a1"], next_value=42, reset="yearly", period_year=2026
    )
    # Con reinicio anual, el código lleva el año para no repetirse.
    assert started(env)["batch"]["code"] == "LOT-2027-00001"


# --- Integridad directa en PostgreSQL ---------------------------------------------------------


def test_sql_cannot_break_execution_history(env: dict[str, Any]) -> None:
    run = started(env)
    declare(env, run, good_qty="10")
    declaration = ProductionDeclaration.objects.get(run_id=run["id"])
    raises(
        "exe_insert_only",
        "UPDATE execution_productiondeclaration SET good_qty = 1 WHERE id = %s",
        [declaration.pk],
    )
    raises(
        "exe_insert_only",
        "DELETE FROM execution_productiondeclaration WHERE id = %s",
        [declaration.pk],
    )
    raises(
        "exe_insert_only",
        "UPDATE execution_executionevent SET payload = '{}' WHERE run_id = %s",
        [run["id"]],
    )
    raises("exe_insert_only", "DELETE FROM execution_executionevent WHERE run_id = %s", [run["id"]])
    raises("exe_run_immutable", "DELETE FROM execution_productionrun WHERE id = %s", [run["id"]])
    raises(
        "exe_run_snapshot",
        "UPDATE execution_productionrun SET snapshot = '{}' WHERE id = %s",
        [run["id"]],
    )
    # Una ejecución cerrada es inmutable.
    run_act(
        env,
        run,
        "complete",
        "sup",
        {"confirm_summary": True, "short_close": True, "reason": "Cierre de prueba"},
    )
    raises(
        ("exe_run_immutable", "exe_run_transition"),
        "UPDATE execution_productionrun SET status = 'running' WHERE id = %s",
        [run["id"]],
    )
    assert ProductionRun.objects.get(pk=run["id"]).status == "completed"
    batch = Batch.objects.get(pk=run["batch"]["id"])
    raises("exe_batch_immutable", "UPDATE execution_batch SET code = 'X' WHERE id = %s", [batch.pk])


def test_sql_route_trigger_blocks_with_open_run(env: dict[str, Any]) -> None:
    started(env)
    raises(
        "exe_route_active_run",
        "INSERT INTO orders_executionroute (id, company_id, plant_id, line_id, target, created_at, updated_at)"
        " VALUES (gen_random_uuid(), %s, %s, %s, 'hmi_lite', now(), now())",
        [env["a"].pk, env["plant_a1"].pk, env["line_a"].pk],
    )
    assert not ExecutionRoute.objects.exists()


def test_quantities_never_float(env: dict[str, Any]) -> None:
    run = started(env)
    response = env["op"].post(
        f"/api/v1/production-runs/{run['id']}/declare/",
        data='{"good_qty": 0.1}',
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="f-1",
    )
    assert response.status_code == 201, response.json()
    assert ProductionDeclaration.objects.get(run_id=run["id"]).good_qty == Decimal("0.1")


def test_other_company_sees_nothing(env: dict[str, Any]) -> None:
    run = started(env)
    assert get(env["b"], f"production-runs/{run['id']}/").status_code == 404
    assert get(env["b"], "batches/").json()["count"] == 0
    assert get(env["b"], f"terminals/{env['line_a'].pk}/state/").status_code == 404
    assert get(env["other"], f"production-runs/{run['id']}/").status_code == 404


# --- Baches por SQL directo, extensión de inicio y pausa abierta -------------------------------


def clone_raises(constraint: str, obj: Any, **changes: Any) -> None:
    obj.pk = None
    obj._state.adding = True
    for name, value in changes.items():
        setattr(obj, name, value)
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        obj.save()
    assert error.value.__cause__.diag.constraint_name == constraint  # type: ignore[union-attr]


def test_sql_cycles_rules(env: dict[str, Any]) -> None:
    cycles_line(env, "400", "kg")
    run = started(env)
    declare(env, run, good_qty="400", cycle_no=1)
    raises(
        "exe_run_snapshot",
        "UPDATE execution_productionrun SET planned_cycles = 9 WHERE id = %s",
        [run["id"]],
    )
    original = ProductionDeclaration.objects.get(run_id=run["id"])
    clone_raises(
        "exe_decl_cycle_range", ProductionDeclaration.objects.get(pk=original.pk), cycle_no=4
    )
    clone_raises(
        "exe_decl_cycle_range", ProductionDeclaration.objects.get(pk=original.pk), cycle_no=None
    )
    clone_raises(
        "exe_decl_correction",
        ProductionDeclaration.objects.get(pk=original.pk),
        kind="correction",
        corrects_id=original.pk,
        cycle_no=2,
        good_qty=Decimal(-1),
        correction_reason=env["reasons"]["correction"],
    )
    # Una corrección por API conserva el bache de la original.
    fixed = declare(
        env,
        run,
        "sup",
        corrects=str(original.pk),
        good_qty="-10",
        reason=str(env["reasons"]["correction"].pk),
    )
    assert fixed.status_code == 201, fixed.json()
    assert fixed.json()["declaration"]["cycle_no"] == 1


def test_short_close_with_undeclared_cycles(env: dict[str, Any]) -> None:
    cycles_line(env, "400", "kg")
    run = started(env)
    declare(env, run, good_qty="400", cycle_no=1)
    closed = run_act(
        env,
        run,
        "complete",
        "sup",
        {"confirm_summary": True, "short_close": True, "reason": "Se detiene tras el primer bache"},
    )
    assert closed.status_code == 200, closed.json()
    assert closed.json()["summary"]["cycles"]["declared"] == 1
    assert closed.json()["summary"]["cycles"]["planned"] == 3


def test_continuous_line_rejects_cycle_no_by_sql(env: dict[str, Any]) -> None:
    run = started(env)
    declare(env, run, good_qty="1")
    original = ProductionDeclaration.objects.get(run_id=run["id"])
    clone_raises("exe_decl_cycle_range", original, cycle_no=1)


def test_start_restriction_extension_point(env: dict[str, Any]) -> None:
    from apps.common.errors import Conflict
    from apps.execution import services

    seen: list[Any] = []

    def blocked(context: services.StartContext) -> None:
        seen.append(context.order.order_no)
        raise Conflict("Secuencia de producción no permitida.", code="sequence_blocked")

    order = released_order(env)
    services.register_start_restriction(blocked)
    try:
        response = start(env, order)
    finally:
        services.unregister_start_restriction(blocked)
    assert response.status_code == 409 and response.json()["code"] == "sequence_blocked"
    assert seen == [order["order_no"]]
    assert not ProductionRun.objects.exists()
    assert not Batch.objects.exists()
    assert start(env, order).status_code == 201


def test_sql_one_open_pause(env: dict[str, Any]) -> None:
    from apps.execution.models import RunPause

    run = started(env)
    run_act(env, run, "pause", body={"reason": str(env["reasons"]["pause"].pk)})
    pause = RunPause.objects.get(run_id=run["id"])
    pause.pk = None
    pause._state.adding = True
    with pytest.raises(IntegrityError) as error, transaction.atomic():
        pause.save()
    assert error.value.__cause__.diag.constraint_name in (
        "exe_pause_one_open",
        "exe_pause_immutable",
    )  # type: ignore[union-attr]


def test_sql_run_must_match_order_line(env: dict[str, Any]) -> None:
    from apps.organization.models import ProductionLine

    run = started(env)
    other = ProductionLine.objects.create(
        plant=env["plant_a1"], area=env["area_a"], code="L-X", name="Otra"
    )
    raises(
        "exe_run_snapshot",
        "UPDATE execution_productionrun SET line_id = %s WHERE id = %s",
        [other.pk, run["id"]],
    )


def test_two_batches_for_one_order(env: dict[str, Any]) -> None:
    order = released_order(env)
    first = started(env, order, quantity="300")
    declare(env, first, good_qty="300")
    run_act(env, first, "complete", body={"confirm_summary": True})
    second = started(env, order)
    assert second["batch"]["code"] == "LOT-00002" and second["assigned_quantity"] == "700.000000"
    assert get(env["aud"], f"production-orders/{order['id']}/runs/").json()["count"] == 2
