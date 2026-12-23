"""Inventario operativo, consumos y trazabilidad (Sprint 08). Datos ficticios."""

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction

from apps.audit.models import AuditEvent
from apps.execution.models import Batch, ProductionRun
from apps.inventory import services as inventory_services
from apps.inventory.access import InventoryAccess
from apps.inventory.models import (
    GenealogyLink,
    InventoryBalance,
    InventoryLot,
    InventoryMovement,
    InventoryPolicy,
    MaterialConsumption,
)

from .execution_support import clock, started  # noqa: F401
from .inventory_support import (
    act,
    balance,
    consume,
    get,
    inventory_env,
    issue,
    location,
    receive,
    vessel,
)
from .orders_support import unit

pytestmark = pytest.mark.django_db


@pytest.fixture
def env(org: dict[str, Any], clock: Any) -> dict[str, Any]:  # noqa: F811
    return inventory_env(org)


def declare_good(env: dict[str, Any], run_id: str, qty: str) -> None:
    done = act(env["op"], f"production-runs/{run_id}/declare/", {"good_qty": qty})
    assert done.status_code == 201, done.json()


def _stock(env: dict[str, Any], code: str = "L-100", qty: str = "1000") -> str:
    """Recibe un lote del primer material y lo entrega a la línea."""
    received = receive(env, env["mats"][0], code, qty)
    assert received.status_code == 201, received.json()
    lot = received.json()["lot"]["id"]
    moved = issue(env, lot, qty)
    assert moved.status_code == 201, moved.json()
    return lot


# --- Movimientos y saldos --------------------------------------------------------------------------


def test_receive_issue_and_balance(env: dict[str, Any]) -> None:
    received = receive(env, env["mats"][0], "L-1", "500")
    assert received.status_code == 201, received.json()
    body = received.json()
    assert body["movement_type"] == "receipt"
    assert body["quantity"] == "500.000000"
    lot = body["lot"]["id"]
    assert balance(env["wh"], lot) == Decimal(500)
    assert issue(env, lot, "200").status_code == 201
    assert balance(env["wh"], lot) == Decimal(300)
    assert balance(env["ln"], lot) == Decimal(200)
    listed = get(env["sup"], "inventory-balances/", plant=str(env["plant_a1"].pk))
    assert listed.status_code == 200
    assert {row["quantity"] for row in listed.json()["results"]} == {"300.000000", "200.000000"}
    assert AuditEvent.objects.filter(action="inventory.movement_recorded").count() == 2


def test_same_lot_code_is_reused_and_unit_converts(env: dict[str, Any]) -> None:
    first = receive(env, env["mats"][0], "L-2", "1")
    again = act(
        env["sup"],
        "inventory-movements/receive/",
        {
            "plant": str(env["plant_a1"].pk),
            "material": str(env["mats"][0].pk),
            "lot_code": "l-2",
            "to_location": str(env["wh"].pk),
            "quantity": "500",
            "uom": str(unit("g").pk),
        },
    )
    assert again.status_code == 201, again.json()
    assert again.json()["lot"]["id"] == first.json()["lot"]["id"]
    assert again.json()["quantity"] == "0.500000"
    assert balance(env["wh"], first.json()["lot"]["id"]) == Decimal("1.5")


def test_negative_balance_rejected_unless_line_allowed(env: dict[str, Any]) -> None:
    lot = receive(env, env["mats"][0], "L-3", "100").json()["lot"]["id"]
    over = issue(env, lot, "150")
    assert over.status_code == 409
    assert over.json()["code"] == "insufficient_balance"
    assert balance(env["wh"], lot) == Decimal(100)


def test_exclusive_location_rejects_other_material(env: dict[str, Any]) -> None:
    hopper = location(
        env,
        "TOL-1",
        "process",
        line=env["line_a"],
        assigned_material=env["mats"][0],
        exclusive_material=True,
    )
    lot = receive(env, env["mats"][1], "L-4", "100").json()["lot"]["id"]
    wrong = issue(env, lot, "10", to=hopper)
    assert wrong.status_code == 409
    assert wrong.json()["code"] == "location_material_mismatch"


def test_vessel_capacity_is_enforced(env: dict[str, Any]) -> None:
    hopper = location(
        env, "TOL-2", "process", line=env["line_a"], equipment=vessel(env, "TV-1", "300")
    )
    lot = receive(env, env["mats"][0], "L-5", "1000").json()["lot"]["id"]
    assert issue(env, lot, "300", to=hopper).status_code == 201
    over = issue(env, lot, "1", to=hopper)
    assert over.status_code == 409
    assert over.json()["code"] == "location_over_capacity"


def test_routes_required_by_policy(env: dict[str, Any]) -> None:
    InventoryPolicy.objects.create(company=env["a"], plant=env["plant_a1"], require_routes=True)
    lot = receive(env, env["mats"][0], "L-6", "100").json()["lot"]["id"]
    blocked = issue(env, lot, "10")
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "route_disabled"
    created = env["bod"].post(
        "/api/v1/transfer-routes/",
        {
            "plant": str(env["plant_a1"].pk),
            "source": str(env["wh"].pk),
            "target": str(env["ln"].pk),
        },
        format="json",
    )
    assert created.status_code == 201, created.json()
    assert issue(env, lot, "10").status_code == 201


def test_adjust_requires_reason_and_permission(env: dict[str, Any]) -> None:
    lot = receive(env, env["mats"][0], "L-7", "100").json()["lot"]["id"]
    body = {
        "plant": str(env["plant_a1"].pk),
        "lot": lot,
        "location": str(env["wh"].pk),
        "quantity": "5",
        "uom": str(unit("kg").pk),
    }
    no_reason = act(env["sup"], "inventory-movements/adjust-out/", body)
    assert no_reason.status_code == 400
    denied = act(
        env["op"], "inventory-movements/adjust-out/", {**body, "reason": "Merma por derrame"}
    )
    assert denied.status_code == 403
    assert AuditEvent.objects.filter(action="inventory.denied").exists()
    done = act(
        env["sup"], "inventory-movements/adjust-out/", {**body, "reason": "Merma por derrame"}
    )
    assert done.status_code == 201, done.json()
    assert balance(env["wh"], lot) == Decimal(95)


def test_reverse_movement_and_no_double_reverse(env: dict[str, Any]) -> None:
    received = receive(env, env["mats"][0], "L-8", "100").json()
    path = f"inventory-movements/{received['id']}/reverse/"
    first = act(env["sup"], path, {"reason": "Recepción duplicada por error"})
    assert first.status_code == 201, first.json()
    assert balance(env["wh"], received["lot"]["id"]) == Decimal(0)
    again = act(env["sup"], path, {"reason": "Recepción duplicada por error"})
    assert again.status_code == 409
    assert again.json()["code"] == "already_reversed"


def test_idempotent_replay_does_not_duplicate(env: dict[str, Any]) -> None:
    body = {
        "plant": str(env["plant_a1"].pk),
        "material": str(env["mats"][0].pk),
        "lot_code": "L-9",
        "to_location": str(env["wh"].pk),
        "quantity": "10",
        "uom": str(unit("kg").pk),
    }
    one = act(env["sup"], "inventory-movements/receive/", body, idem="k-1")
    two = act(env["sup"], "inventory-movements/receive/", body, idem="k-1")
    assert one.status_code == two.status_code == 201
    assert two.headers.get("Idempotent-Replayed") == "true"
    assert InventoryMovement.objects.count() == 1


# --- Alcance -----------------------------------------------------------------------------------------


def test_scope_404_and_neutral_body_reference(env: dict[str, Any]) -> None:
    other_plant = location(env, "BOD-P2", plant=env["plant_a2"])
    assert get(env["op"], f"storage-locations/{other_plant.pk}/").status_code == 404
    assert get(env["b"], f"storage-locations/{env['wh'].pk}/").status_code == 404
    lot = receive(env, env["mats"][0], "L-10", "10").json()["lot"]["id"]
    foreign = issue(env, lot, "1", to=other_plant)
    assert foreign.status_code == 400
    assert foreign.json()["fields"]["to_location"] == ["No existe o no tienes acceso."]


def test_location_crud_requires_manage_permission(env: dict[str, Any]) -> None:
    body = {
        "plant": str(env["plant_a1"].pk),
        "code": "BOD-2",
        "name": "Bodega 2",
        "kind": "warehouse",
    }
    assert env["op"].post("/api/v1/storage-locations/", body, format="json").status_code == 403
    created = env["bod"].post("/api/v1/storage-locations/", body, format="json")
    assert created.status_code == 201, created.json()
    duplicate = env["bod"].post("/api/v1/storage-locations/", body, format="json")
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "duplicate_code"


# --- Consumos ----------------------------------------------------------------------------------------


def test_consume_updates_balance_genealogy_and_reconciliation(env: dict[str, Any]) -> None:
    lot = _stock(env)
    run = started(env)
    recorded = consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="590")
    assert recorded.status_code == 201, recorded.json()
    body = recorded.json()
    assert body["source"] == "manual"
    assert body["location"]["code"] == "LIN-1"
    assert balance(env["ln"], lot) == Decimal(410)
    link = GenealogyLink.objects.get()
    assert str(link.target_batch_id) == run["batch"]["id"]
    assert link.quantity == Decimal(590)
    declare_good(env, run["id"], "1000")
    rec = get(env["sup"], f"production-runs/{run['id']}/reconciliation/")
    assert rec.status_code == 200, rec.json()
    line1 = rec.json()["lines"][0]
    assert line1["theoretical"] == "600.000000"
    assert line1["actual"] == "590.000000"
    assert line1["difference"] == "-10.000000"
    assert line1["status"] == "under"
    InventoryPolicy.objects.create(
        company=env["a"], plant=env["plant_a1"], consumption_tolerance=Decimal(2)
    )
    rec = get(env["sup"], f"production-runs/{run['id']}/reconciliation/").json()
    assert rec["lines"][0]["status"] == "ok"


def test_consume_by_scanned_lot_code(env: dict[str, Any]) -> None:
    _stock(env, "ESC-1")
    run = started(env)
    scanned = get(env["op"], "inventory-lots/scan/", plant=str(env["plant_a1"].pk), code="esc-1")
    assert scanned.status_code == 200
    assert scanned.json()["results"][0]["lot_code"] == "ESC-1"
    unknown = get(env["op"], "inventory-lots/scan/", plant=str(env["plant_a1"].pk), code="NADA")
    assert unknown.status_code == 400
    recorded = consume(
        env, run["id"], material=str(env["mats"][0].pk), lot_code="ESC-1", quantity="1"
    )
    assert recorded.status_code == 201, recorded.json()


def test_blocked_lot_needs_authorized_exception(env: dict[str, Any]) -> None:
    lot = _stock(env)
    status = act(
        env["cal"],
        f"inventory-lots/{lot}/set-status/",
        {"status": "blocked", "reason": "Pendiente de análisis de calidad"},
    )
    assert status.status_code == 200, status.json()
    run = started(env)
    plain = consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="10")
    assert plain.status_code == 409
    assert plain.json()["code"] == "exception_required"
    reason = "Autorizado por jefe de planta, lote retenido por error"
    denied = consume(
        env, run["id"], requirement_line_no=1, lot=lot, quantity="10", exception_reason=reason
    )
    assert denied.status_code == 403
    ok = consume(
        env,
        run["id"],
        "sup",
        requirement_line_no=1,
        lot=lot,
        quantity="10",
        exception_reason=reason,
    )
    assert ok.status_code == 201, ok.json()
    assert ok.json()["exceptions"] == ["lot_status"]
    assert ok.json()["approved_by"] is not None


def test_mixed_owner_is_an_exception(env: dict[str, Any]) -> None:
    from apps.catalog.models import ThirdParty

    owner = ThirdParty.objects.create(
        company=env["a"], code="CLI-1", name="Cliente maquila", person_type="legal", country="CO"
    )
    own = _stock(env, "PROPIO")
    received = receive(env, env["mats"][0], "AJENO", "100", owner=str(owner.pk)).json()
    issue(env, received["lot"]["id"], "100")
    run = started(env)
    assert consume(env, run["id"], requirement_line_no=1, lot=own, quantity="5").status_code == 201
    mixed = consume(env, run["id"], requirement_line_no=1, lot=received["lot"]["id"], quantity="5")
    assert mixed.status_code == 409
    assert "mixed_owner" in mixed.json()["fields"]["exceptions"]


def test_reverse_consumption_restores_stock(env: dict[str, Any]) -> None:
    lot = _stock(env)
    run = started(env)
    item = consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="100").json()
    path = f"material-consumptions/{item['id']}/reverse/"
    assert act(env["op"], path, {"reason": "Consumo digitado dos veces"}).status_code == 403
    reversed_ = act(env["sup"], path, {"reason": "Consumo digitado dos veces"})
    assert reversed_.status_code == 201, reversed_.json()
    assert balance(env["ln"], lot) == Decimal(1000)
    net = sum(link.quantity for link in GenealogyLink.objects.all())
    assert net == 0
    again = act(env["sup"], path, {"reason": "Consumo digitado dos veces"})
    assert again.status_code == 409


def test_external_line_rejects_manual_consumption(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    lot = _stock(env)
    run = started(env)
    monkeypatch.setattr(inventory_services, "owner_mode", lambda line: "hmi_lite")
    blocked = consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="1")
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "execution_owned_externally"


def test_automatic_consumption_waits_for_validation(env: dict[str, Any], rf: Any) -> None:
    InventoryPolicy.objects.create(company=env["a"], plant=env["plant_a1"], validate_automatic=True)
    lot = _stock(env)
    run = started(env)
    request = rf.post("/")
    request.user = env["users"]["sup"]
    item = inventory_services.record_consumption(
        request,
        InventoryAccess.for_user(env["users"]["sup"]),
        ProductionRun.objects.get(pk=run["id"]),
        inventory_services.ConsumptionInput(
            quantity=Decimal(3),
            uom=unit("kg"),
            lot=InventoryLot.objects.get(pk=lot),
            requirement_line_no=1,
        ),
        source="hmi_lite",
    )
    assert item.requires_validation
    pending = get(env["sup"], f"production-runs/{run['id']}/consumptions/", pending="true")
    assert pending.json()["count"] == 1
    validated = act(env["sup"], f"material-consumptions/{item.pk}/validate/", {"comment": "OK"})
    assert validated.status_code == 200, validated.json()
    assert validated.json()["validated"] is True
    again = act(env["sup"], f"material-consumptions/{item.pk}/validate/", {})
    assert again.status_code == 409


def test_closed_run_rejects_manual_consumption(env: dict[str, Any]) -> None:
    lot = _stock(env)
    run = started(env)
    aborted = act(
        env["sup"],
        f"production-runs/{run['id']}/abort/",
        {"reason": str(env["reasons"]["abort"].pk), "comment": "Prueba de cierre"},
    )
    assert aborted.status_code == 200, aborted.json()
    late = consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="1")
    assert late.status_code == 409
    assert late.json()["code"] == "run_closed"


# --- Trazabilidad ------------------------------------------------------------------------------------


def test_backward_and_forward_traceability(env: dict[str, Any]) -> None:
    lot = _stock(env, "MP-1")
    run = started(env)
    consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="50")
    batch = run["batch"]["id"]
    back = get(env["sup"], "traceability/backward/", batch=batch)
    assert back.status_code == 200, back.json()
    codes = {node["code"] for node in back.json()["nodes"]}
    assert "MP-1" in codes
    fwd = get(env["sup"], "traceability/forward/", lot=lot)
    assert fwd.status_code == 200
    assert any(node["type"] == "batch" for node in fwd.json()["nodes"])
    assert get(env["b"], "traceability/backward/", batch=batch).status_code == 404
    assert get(env["op"], "traceability/backward/", batch=batch).status_code == 403
    assert get(env["sup"], "traceability/export/", batch=batch).status_code == 403
    exported = get(env["cal"], "traceability/export/", batch=batch)
    assert exported.status_code == 200
    assert "MP-1" in exported.content.decode("utf-8")
    assert AuditEvent.objects.filter(action="inventory.traceability_exported").exists()


# --- PostgreSQL --------------------------------------------------------------------------------------


def test_balance_only_changes_through_movements(env: dict[str, Any]) -> None:
    lot = receive(env, env["mats"][0], "SQL-1", "10").json()["lot"]["id"]
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryBalance.objects.filter(lot_id=lot).update(quantity=99)
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryMovement.objects.filter(lot_id=lot).update(reason="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryMovement.objects.filter(lot_id=lot).delete()


def test_consumption_is_insert_only_and_lot_identity_fixed(env: dict[str, Any]) -> None:
    lot = _stock(env)
    run = started(env)
    consume(env, run["id"], requirement_line_no=1, lot=lot, quantity="1")
    with pytest.raises(IntegrityError), transaction.atomic():
        MaterialConsumption.objects.update(quantity=5)
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryLot.objects.filter(pk=lot).update(lot_code="OTRO")
    with pytest.raises(IntegrityError), transaction.atomic():
        GenealogyLink.objects.all().delete()


def test_sql_rejects_negative_balance_without_service(env: dict[str, Any]) -> None:
    lot = InventoryLot.objects.get(
        pk=receive(env, env["mats"][0], "SQL-2", "5").json()["lot"]["id"]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryMovement.objects.create(
            company=env["a"],
            plant=env["plant_a1"],
            movement_type="adjust_out",
            lot=lot,
            from_location=env["wh"],
            quantity=Decimal(6),
            entered_quantity=Decimal(6),
            entered_uom=unit("kg"),
            reason="Prueba directa",
        )


def test_sql_rejects_foreign_company_lot(env: dict[str, Any]) -> None:
    from apps.organization.models import Company

    from .recipes_support import material

    company_b = Company.objects.get(code="EMP-B")
    foreign = material(company_b, "MAT-B")
    lot = InventoryLot.objects.create(company=company_b, material=foreign, lot_code="B-1")
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO inventory_inventorymovement (id, company_id, plant_id, movement_type, "
            "lot_id, to_location_id, quantity, entered_quantity, entered_uom_id, reason, "
            "reference, source, created_at) VALUES (gen_random_uuid(), %s, %s, 'receipt', %s, %s, "
            "1, 1, %s, '', '', 'manual', now())",
            [env["a"].pk, env["plant_a1"].pk, lot.pk, env["wh"].pk, unit("kg").pk],
        )
    assert Batch.objects.count() == 0
