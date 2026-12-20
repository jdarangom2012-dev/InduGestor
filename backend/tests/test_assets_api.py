"""API de tipos, capacidades y equipos: reglas, ciclo de vida, árbol y errores."""

from typing import Any

import pytest

from apps.assets.models import Equipment, EquipmentCapabilityValue, PlantConfiguration
from apps.organization.models import Area, Company, Plant, ProductionLine

from .assets_support import (
    ENGINEER,
    REASON,
    capability,
    code_of,
    equipment,
    fields_of,
    get,
    kind,
    patch,
    post,
    put,
    seed_roles,
)
from .catalog_support import unit
from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    seed_roles()
    corp = make_user("corp", "Administrador corporativo", access=((org["a"], None),))
    eng = make_user("eng", ENGINEER, access=((org["a"], org["plant_a1"]),))
    return {**org, "corp": client_for(corp), "eng": client_for(eng), "type": kind(org["a"])}


def body(ctx: dict[str, Any], code: str = "EQ-1", **extra: Any) -> dict[str, Any]:
    return {
        "plant": str(ctx["plant_a1"].pk),
        "area": str(ctx["area_a"].pk),
        "equipment_type": str(ctx["type"].pk),
        "code": code,
        "name": f"Equipo {code}",
        **extra,
    }


def create(ctx: dict[str, Any], code: str = "EQ-1", **extra: Any) -> dict[str, Any]:
    response = post(ctx["eng"], "equipment/", body(ctx, code, **extra))
    assert response.status_code == 201, response.content
    return dict(response.json())


def move(ctx: dict[str, Any], pk: str, target: str, reason: str = REASON) -> Any:
    data = {"target_status": target}
    if reason:
        data["reason"] = reason
    return post(ctx["eng"], f"equipment/{pk}/transition/", data)


# --- Tipos y capacidades --------------------------------------------------------------------------


def test_type_crud(ctx: dict[str, Any]) -> None:
    corp = ctx["corp"]
    data = {"company": str(ctx["a"].pk), "code": "TANQUE", "name": "Tanque"}
    response = post(corp, "equipment-types/", data)
    assert response.status_code == 201, response.content
    item = response.json()
    assert item["is_active"] and item["capabilities"] == {"change": True, "view_history": True}
    repeated = post(corp, "equipment-types/", {**data, "code": "tanque"})
    assert repeated.status_code == 409 and code_of(repeated) == "duplicate_code"
    changed = patch(corp, f"equipment-types/{item['id']}/", {"name": "Tanque vertical"})
    assert changed.json()["name"] == "Tanque vertical"
    immutable = patch(corp, f"equipment-types/{item['id']}/", {"code": "OTRO"})
    assert immutable.status_code == 400 and "code" in fields_of(immutable)
    short = post(corp, f"equipment-types/{item['id']}/deactivate/", {"reason": "corto"})
    assert short.status_code == 400
    for action, active in (("deactivate", False), ("activate", True)):
        done = post(corp, f"equipment-types/{item['id']}/{action}/", {"reason": REASON})
        assert done.status_code == 200 and done.json()["is_active"] is active
    listing = get(corp, "equipment-types/", company=str(ctx["a"].pk), search="tanque")
    assert listing.json()["count"] == 1
    history = get(corp, f"equipment-types/{item['id']}/history/").json()
    assert [event["action"] for event in history["results"]] == [
        "assets.equipment_type_activated",
        "assets.equipment_type_deactivated",
        "assets.equipment_type_updated",
        "assets.equipment_type_created",
    ]
    assert corp.delete(f"/api/v1/assets/equipment-types/{item['id']}/").status_code == 405


def test_capability_definition_rules(ctx: dict[str, Any]) -> None:
    corp, path = ctx["corp"], f"equipment-types/{ctx['type'].pk}/capabilities/"
    response = post(
        corp,
        path,
        {
            "code": "VOL",
            "name": "Volumen",
            "data_type": "decimal",
            "unit_dimension": "volume",
            "required": True,
            "minimum_value": "0.10",
            "maximum_value": "500",
        },
    )
    assert response.status_code == 201, response.content
    item = response.json()
    assert (item["minimum_value"], item["maximum_value"]) == ("0.1", "500")
    for extra, field in (
        ({"data_type": "text", "unit_dimension": "mass"}, "unit_dimension"),
        ({"data_type": "boolean", "minimum_value": "1"}, "minimum_value"),
        ({"data_type": "integer", "maximum_value": "1.5"}, "maximum_value"),
        ({"data_type": "decimal", "minimum_value": "5", "maximum_value": "1"}, "maximum_value"),
        ({"data_type": "decimal", "unit_dimension": "speed"}, "unit_dimension"),
        ({"data_type": "json"}, "data_type"),
    ):
        bad = post(corp, path, {"code": "X", "name": "X", **extra})
        assert bad.status_code == 400 and field in fields_of(bad), bad.content
    assert get(corp, path).json()["count"] == 1
    # En uso: no cambia de tipo, y los límites no dejan valores fuera.
    eq = equipment(ctx["area_a"], ctx["type"])
    EquipmentCapabilityValue.objects.create(
        equipment=eq,
        definition_id=item["id"],
        equipment_type=ctx["type"],
        value_number=400,
        uom=unit("L"),
    )
    for change in (
        {"data_type": "integer", "minimum_value": "1"},
        {"unit_dimension": "mass"},
        {"maximum_value": "300"},
    ):
        used = patch(corp, f"type-capabilities/{item['id']}/", change)
        assert used.status_code == 409 and code_of(used) == "capability_in_use"
    before = PlantConfiguration.objects.get(plant=ctx["plant_a1"]).draft_revision
    assert patch(corp, f"type-capabilities/{item['id']}/", {"name": "Volumen útil"}).json()[
        "name"
    ] == ("Volumen útil")
    config = PlantConfiguration.objects.get(plant=ctx["plant_a1"])
    assert config.dirty and config.draft_revision == before + 1
    off = post(corp, f"type-capabilities/{item['id']}/deactivate/", {"reason": REASON})
    assert off.status_code == 200 and not off.json()["is_active"]
    again = post(corp, f"type-capabilities/{item['id']}/deactivate/", {"reason": REASON})
    assert again.status_code == 409
    assert post(corp, f"type-capabilities/{item['id']}/activate/", {"reason": REASON}).json()[
        "is_active"
    ]


def test_type_with_active_equipment_is_not_deactivated(ctx: dict[str, Any]) -> None:
    equipment(ctx["area_a"], ctx["type"], lifecycle_status="active")
    response = post(
        ctx["corp"], f"equipment-types/{ctx['type'].pk}/deactivate/", {"reason": REASON}
    )
    assert response.status_code == 409 and code_of(response) == "type_has_active_equipment"


# --- Equipos --------------------------------------------------------------------------------------


def test_equipment_crud_and_location(ctx: dict[str, Any]) -> None:
    item = create(ctx, line=str(ctx["line_a"].pk), serial_number="SN-9", installation_date=None)
    assert item["lifecycle_status"] == "draft" and item["line_detail"]["code"] == "L1"
    env = Area.objects.create(plant=ctx["plant_a1"], code="ENV", name="Envasado")
    wrong = patch(ctx["eng"], f"equipment/{item['id']}/", {"area": str(env.pk)})
    assert wrong.status_code == 400 and "line" in fields_of(wrong)
    moved = patch(ctx["eng"], f"equipment/{item['id']}/", {"area": str(env.pk), "line": None})
    assert moved.status_code == 200 and moved.json()["area_detail"]["code"] == "ENV"
    serial = post(ctx["eng"], "equipment/", body(ctx, "EQ-2", serial_number="sn-9"))
    assert serial.status_code == 409 and code_of(serial) == "duplicate_serial"
    env.is_active = False
    env.save()
    inactive = post(ctx["eng"], "equipment/", body(ctx, "EQ-3", area=str(env.pk)))
    assert inactive.status_code == 409 and code_of(inactive) == "inactive_location"
    # Un cambio sin tocar la ubicación sigue permitido.
    assert patch(ctx["eng"], f"equipment/{item['id']}/", {"name": "Nuevo"}).status_code == 200
    ctx["type"].is_active = False
    ctx["type"].save()
    typed = post(ctx["eng"], "equipment/", body(ctx, "EQ-4"))
    assert typed.status_code in (400, 409)


def test_foreign_references_are_neutral(ctx: dict[str, Any]) -> None:
    import uuid

    other_area = Area.objects.create(plant=ctx["plant_a2"], code="P", name="Otra planta")
    foreign = equipment(other_area, ctx["type"], "AJENO")
    foreign_type = kind(ctx["b"])
    own = create(ctx)
    messages = set()
    for field, value in (
        ("area", ctx["area_b"].pk),
        ("area", other_area.pk),
        ("plant", ctx["plant_b"].pk),
        ("parent", foreign.pk),
        ("parent", uuid.uuid4()),
        ("equipment_type", foreign_type.pk),
        ("line", uuid.uuid4()),
    ):
        response = post(ctx["eng"], "equipment/", body(ctx, "Z", **{field: str(value)}))
        assert response.status_code == 400, (field, response.content)
        messages.update(fields_of(response)[field])
    # El corporativo ve la otra planta, pero la referencia sigue siendo ajena a esta.
    for field, value in (("parent", foreign.pk), ("area", other_area.pk)):
        response = patch(ctx["corp"], f"equipment/{own['id']}/", {field: str(value)})
        assert response.status_code == 400, response.content
        messages.update(fields_of(response)[field])
    assert messages == {"No existe o no tienes acceso."}


def test_unknown_and_sensitive_fields_are_rejected(ctx: dict[str, Any]) -> None:
    for field in (
        "host",
        "ip",
        "port",
        "password",
        "token",
        "node_id",
        "company",
        "lifecycle_status",
    ):
        response = post(ctx["eng"], "equipment/", body(ctx, **{field: "x"}))
        assert response.status_code == 400 and field in fields_of(response), field
    for text in (
        "Equipo 192.168.1.20",
        "opc.tcp://servidor",
        "ns=2;s=Mezclador",
        "password: abc12345",
        "<script>alert(1)</script>",
        "Controlador {{7*7}}",
    ):
        response = post(ctx["eng"], "equipment/", body(ctx, description=text))
        assert response.status_code == 400 and "description" in fields_of(response), text
        assert text not in response.content.decode()
    # Textos industriales normales no se confunden con direcciones.
    create(ctx, "OK", description="Presión < 5 bar; versión 1.2.3; norma 10.2", model="A.1.2.3")
    unknown = get(ctx["eng"], "equipment/", compania="x")
    assert unknown.status_code == 400
    assert get(ctx["eng"], "equipment/", ordering="password").status_code == 400
    assert get(ctx["eng"], "equipment/", plant="no-uuid").status_code == 400
    assert get(ctx["eng"], "equipment/", criticality="otra").status_code == 400


def test_hierarchy(ctx: dict[str, Any]) -> None:
    items = [create(ctx, "N0")]
    for index in range(1, 10):
        items.append(create(ctx, f"N{index}", parent=items[-1]["id"]))
    eleventh = post(ctx["eng"], "equipment/", body(ctx, "N10", parent=items[-1]["id"]))
    assert eleventh.status_code == 409 and code_of(eleventh) == "max_depth"
    for target in (items[0], items[4]):
        cycle = patch(ctx["eng"], f"equipment/{items[0]['id']}/", {"parent": target["id"]})
        assert cycle.status_code == 409 and code_of(cycle) == "equipment_cycle"
    tree = get(ctx["eng"], "equipment/tree/", plant=str(ctx["plant_a1"].pk)).json()
    depth, level = 0, tree["results"]
    while level:
        depth, level = depth + 1, level[0]["children"]
    assert depth == 10 and tree["count"] == 10
    assert get(ctx["eng"], "equipment/tree/").status_code == 400
    assert get(ctx["eng"], "equipment/tree/", plant=str(ctx["plant_a2"].pk)).status_code == 404


def test_transitions(ctx: dict[str, Any]) -> None:
    parent = create(ctx, "PADRE")
    child = create(ctx, "HIJO", parent=parent["id"])
    blocked = move(ctx, child["id"], "active")
    assert blocked.status_code == 409 and code_of(blocked) == "configuration_invalid"
    assert Equipment.objects.get(pk=child["id"]).lifecycle_status == "draft"
    for target in ("out_of_service", "retired", "draft"):
        invalid = move(ctx, parent["id"], target)
        assert invalid.status_code == 409 and code_of(invalid) == "invalid_transition", target
    assert move(ctx, parent["id"], "active", reason="").status_code == 200
    assert move(ctx, child["id"], "active").status_code == 200
    missing = move(ctx, child["id"], "out_of_service", reason="")
    assert missing.status_code == 400 and "reason" in fields_of(missing)
    assert move(ctx, child["id"], "out_of_service").status_code == 200
    assert move(ctx, child["id"], "active").status_code == 200
    children = move(ctx, parent["id"], "retired")
    assert children.status_code == 409 and code_of(children) == "has_active_children"
    assert move(ctx, child["id"], "retired").status_code == 200
    assert move(ctx, parent["id"], "out_of_service").status_code == 200
    assert move(ctx, parent["id"], "retired").status_code == 200
    for target in ("active", "draft", "out_of_service"):
        final = move(ctx, parent["id"], target)
        assert final.status_code == 409 and code_of(final) == "retired_is_final"
    edit = patch(ctx["eng"], f"equipment/{parent['id']}/", {"name": "Otro"})
    assert edit.status_code == 409
    orphan = post(ctx["eng"], "equipment/", body(ctx, "H2", parent=parent["id"]))
    assert orphan.status_code == 409 and code_of(orphan) == "retired_parent"
    new = create(ctx, "NUEVO")
    early = patch(ctx["eng"], f"equipment/{new['id']}/", {"replaced_by": new["id"]})
    assert early.status_code == 409
    replaced = patch(ctx["eng"], f"equipment/{parent['id']}/", {"replaced_by": new["id"]})
    assert replaced.status_code == 200 and replaced.json()["replaced_by_detail"]["code"] == "NUEVO"
    shown = get(ctx["eng"], "equipment/tree/", plant=str(ctx["plant_a1"].pk)).json()
    everything = get(
        ctx["eng"], "equipment/tree/", plant=str(ctx["plant_a1"].pk), include_inactive="true"
    ).json()
    assert shown["count"] == 1 and everything["count"] == 3


def test_capabilities_are_replaced_in_one_transaction(ctx: dict[str, Any]) -> None:
    volume = capability(
        ctx["type"], "VOL", "volume", required=True, minimum_value=1, maximum_value=1000
    )
    count = capability(ctx["type"], "N", data_type="integer")
    flag = capability(ctx["type"], "INOX", data_type="boolean")
    note = capability(ctx["type"], "NOTA", data_type="text")
    item = create(ctx)
    path = f"equipment/{item['id']}/capabilities/"
    litre, kilo = str(unit("L").pk), str(unit("kg").pk)
    missing = move(ctx, item["id"], "active")
    assert missing.status_code == 409 and "obligatoria" in str(fields_of(missing))

    def row(definition: Any, value: Any, uom: str | None = None) -> dict[str, Any]:
        return {"definition": str(definition.pk), "value": value, "uom": uom}

    exact = "999.123456789"
    good = [row(volume, exact, litre), row(count, 4), row(flag, True), row(note, "Doble eje")]
    saved = put(ctx["eng"], path, {"values": good})
    assert saved.status_code == 200, saved.content
    values = {r["code"]: r["value"] for r in saved.json()["results"]}
    assert values == {"VOL": exact, "N": "4", "INOX": True, "NOTA": "Doble eje"}
    for bad in (
        row(volume, "0.5", litre),
        row(volume, "1001", litre),
        row(volume, "10", kilo),
        row(volume, "10"),
        row(volume, "diez", litre),
        row(volume, True, litre),
        row(count, "1.5"),
        row(flag, "true"),
        row(note, 5),
        row(note, "10.0.0.1"),
    ):
        others = [] if bad["definition"] == str(flag.pk) else [row(flag, False)]
        response = put(ctx["eng"], path, {"values": [*others, bad]})
        assert response.status_code == 400, (bad, response.content)
    foreign = capability(kind(ctx["a"], "T2"), "AJENA")
    assert put(ctx["eng"], path, {"values": [row(foreign, 1)]}).status_code == 400
    twice = put(ctx["eng"], path, {"values": [row(count, 1), row(count, 2)]})
    assert twice.status_code == 400
    # Ningún rechazo dejó cambios parciales.
    current = get(ctx["eng"], path).json()["results"]
    assert {r["code"]: r["value"] for r in current} == values
    assert move(ctx, item["id"], "active").status_code == 200
    required = put(ctx["eng"], path, {"values": [row(count, 4)]})
    assert required.status_code == 400 and "VOL" in fields_of(required)


def test_type_changes_only_in_draft_without_values(ctx: dict[str, Any]) -> None:
    other = kind(ctx["a"], "OTRO")
    flag = capability(ctx["type"], "F", data_type="boolean")
    item = create(ctx)
    path = f"equipment/{item['id']}/"
    put(
        ctx["eng"],
        f"{path}capabilities/",
        {"values": [{"definition": str(flag.pk), "value": True}]},
    )
    change = {"equipment_type": str(other.pk)}
    incompatible = patch(ctx["eng"], path, change)
    assert incompatible.status_code == 409
    assert code_of(incompatible) == "capabilities_incompatible"
    assert put(ctx["eng"], f"{path}capabilities/", {"values": []}).status_code == 200
    assert patch(ctx["eng"], path, change).json()["equipment_type_detail"]["code"] == "OTRO"
    assert move(ctx, item["id"], "active").status_code == 200
    locked = patch(ctx["eng"], path, {"equipment_type": str(ctx["type"].pk)})
    assert locked.status_code == 409 and code_of(locked) == "type_locked"


def test_inactive_plant_rejects_every_write(ctx: dict[str, Any]) -> None:
    item = create(ctx)
    Plant.objects.filter(pk=ctx["plant_a1"].pk).update(is_active=False)
    for response in (
        post(ctx["eng"], "equipment/", body(ctx, "OTRO")),
        patch(ctx["eng"], f"equipment/{item['id']}/", {"name": "X"}),
        move(ctx, item["id"], "active"),
    ):
        assert response.status_code == 409 and code_of(response) == "inactive_plant"
    assert get(ctx["eng"], f"equipment/{item['id']}/").status_code == 200
    Plant.objects.filter(pk=ctx["plant_a1"].pk).update(is_active=True)
    Company.objects.filter(pk=ctx["a"].pk).update(is_active=False)
    assert code_of(move(ctx, item["id"], "active")) == "inactive_plant"


def test_organization_and_units_integration(ctx: dict[str, Any]) -> None:
    """Mover una línea con equipos responde 409 y los cambios externos marcan el borrador."""
    volume = capability(ctx["type"], "VOL", "volume")
    item = create(ctx, line=str(ctx["line_a"].pk))
    put(
        ctx["eng"],
        f"equipment/{item['id']}/capabilities/",
        {"values": [{"definition": str(volume.pk), "value": 5, "uom": str(unit("mL").pk)}]},
    )
    env = Area.objects.create(plant=ctx["plant_a1"], code="ENV", name="Envasado")
    response = ctx["corp"].patch(
        f"/api/v1/lines/{ctx['line_a'].pk}/", {"area": str(env.pk)}, format="json"
    )
    assert response.status_code == 409 and code_of(response) == "has_equipment", response.content
    configs = PlantConfiguration.objects.filter(plant=ctx["plant_a1"])
    configs.update(dirty=False)
    line = ProductionLine.objects.get(pk=ctx["line_a"].pk)
    line.name = "Línea renombrada"
    line.save()
    assert configs.get().dirty
    configs.update(dirty=False)
    unit("kg").save()
    assert not configs.get().dirty
    unit("mL").save()
    assert configs.get().dirty
    from apps.catalog.services import unit_usage

    assert unit_usage(unit("mL")) >= 1
