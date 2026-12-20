"""Validación, publicación, snapshot, hash, comparación, diagnóstico y concurrencia."""

import json
import threading
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.assets import configuration
from apps.assets.models import (
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentStateDefinition,
    LogicalSignal,
    PlantConfiguration,
    PlantConfigurationVersion,
    SignalStateMapping,
)
from apps.audit.models import AuditEvent
from apps.organization.models import Plant

from .assets_support import (
    ENGINEER,
    REASON,
    associate,
    capability,
    code_of,
    device,
    equipment,
    fields_of,
    get,
    kind,
    node,
    patch,
    post,
    seed_roles,
    signal,
)
from .catalog_support import unit
from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db
SUMMARY = "Primera configuración de la línea"
SECRET = "linea-1/perfil-reservado-77"


def build(org: dict[str, Any]) -> dict[str, Any]:
    seed_roles()
    eng = make_user("eng", ENGINEER, access=((org["a"], org["plant_a1"]),))
    mixer = kind(org["a"])
    volume = capability(mixer, "VOL", "volume", required=True, minimum_value=1, maximum_value=1000)
    item = equipment(org["area_a"], mixer, "MZ-1", line=org["line_a"])
    EquipmentCapabilityValue.objects.create(
        equipment=item,
        definition=volume,
        equipment_type=mixer,
        value_number="800.50",
        uom=unit("L"),
    )
    item.lifecycle_status = "active"
    item.save()
    edge = node(org["plant_a1"])
    dev = device(
        org["plant_a1"],
        edge_node=edge,
        planned_driver="simulator",
        lifecycle_status="active",
        connection_profile_ref=SECRET,
        profile_revision=1,
    )
    associate(item, dev)
    state = signal(item, "EST", purpose="state", data_type="integer", device_definition=dev)
    mapping = SignalStateMapping.objects.create(
        logical_signal=state,
        raw_value="1",
        state_definition=EquipmentStateDefinition.objects.get(code="running"),
    )
    return {
        **org,
        "eng": client_for(eng),
        "user": eng,
        "type": mixer,
        "volume": volume,
        "eq": item,
        "node": edge,
        "dev": dev,
        "state": state,
        "mapping": mapping,
        "path": f"plants/{org['plant_a1'].pk}/configuration",
    }


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    return build(org)


def publish(ctx: dict[str, Any], summary: str = SUMMARY) -> Any:
    return post(ctx["eng"], f"{ctx['path']}/publish/", {"change_summary": summary})


def check(ctx: dict[str, Any]) -> dict[str, Any]:
    response = post(ctx["eng"], f"{ctx['path']}/validate/")
    assert response.status_code == 200, response.content
    return dict(response.json())


def codes(issues: list[dict[str, Any]]) -> set[str]:
    return {item["code"] for item in issues}


def test_valid_configuration(ctx: dict[str, Any]) -> None:
    result = check(ctx)
    assert result["valid"] and result["errors"] == [], result["errors"]
    assert result["summary"]["signals"] == 1


def test_every_error_is_detected(ctx: dict[str, Any]) -> None:
    eq, area = ctx["eq"], ctx["area_a"]
    equipment(area, ctx["type"], "SIN-VOL", lifecycle_status="active")
    draft = equipment(area, ctx["type"], "PADRE")
    flag = kind(ctx["a"], "SIMPLE")
    equipment(area, flag, "HIJO", parent=draft, lifecycle_status="active")
    signal(eq, "REQ", is_required_for_operation=True)
    signal(eq, "EST2", purpose="state", data_type="string")
    signal(eq, "KG", purpose="measurement", data_type="decimal", uom=unit("g"))
    type(unit("kg")).objects.filter(code="g").update(is_active=False)
    orphan = device(ctx["plant_a1"], "SOLO", lifecycle_status="active")
    other = device(ctx["plant_a1"], "BORR")
    associate(eq, other, "secondary")
    signal(eq, "REQ2", is_required_for_operation=True, device_definition=other)
    result = check(ctx)
    assert not result["valid"]
    assert codes(result["errors"]) == {
        "capability_missing",
        "inactive_parent",
        "signal_without_device",
        "state_without_mappings",
        "inactive_unit",
        "device_without_active_node",
        "signal_device_inactive",
    }
    missing = next(i for i in result["errors"] if i["code"] == "device_without_active_node")
    assert missing["entity_id"] == str(orphan.pk) and missing["entity_type"] == "device"
    rejected = publish(ctx)
    assert rejected.status_code == 409 and code_of(rejected) == "configuration_invalid"
    assert "SOLO" in fields_of(rejected)
    assert PlantConfigurationVersion.objects.count() == 0


def test_warnings_do_not_block(ctx: dict[str, Any]) -> None:
    simple = kind(ctx["a"], "SIMPLE")
    equipment(ctx["area_a"], simple, "SOLO", lifecycle_status="active")
    equipment(ctx["area_a"], simple, "PARADO", lifecycle_status="out_of_service")
    signal(ctx["eq"], "CMD", purpose="command_request", writable_requested=True)
    device(ctx["plant_a1"], "SIN-DRV", edge_node=ctx["node"], lifecycle_status="active")
    device(
        ctx["plant_a1"],
        "SIN-PERFIL",
        edge_node=ctx["node"],
        lifecycle_status="active",
        planned_driver="opcua",
    )
    result = check(ctx)
    assert result["valid"]
    assert codes(result["warnings"]) == {
        "equipment_without_signals",
        "out_of_service_included",
        "writable_not_enabled",
        "driver_unassigned",
        "profile_missing",
    }
    response = publish(ctx)
    assert response.status_code == 201
    event = AuditEvent.objects.get(action="assets.configuration_published")
    assert len(event.details["warnings"]) == len(result["warnings"])


def test_publish_creates_an_immutable_snapshot(ctx: dict[str, Any]) -> None:
    equipment(ctx["area_a"], ctx["type"], "BORRADOR")
    response = publish(ctx)
    assert response.status_code == 201, response.content
    version = response.json()
    snapshot = version["snapshot"]
    assert version["version_number"] == 1 and version["status"] == "published"
    assert list(snapshot["metadata"]) and snapshot["metadata"]["schema_version"] == 1
    assert [e["code"] for e in snapshot["equipment"]] == ["MZ-1"]
    assert snapshot["equipment"][0]["capabilities"][0] | {"definition_id": ""} == {
        "definition_id": "",
        "code": "VOL",
        "value": "800.5",
        "unit": "L",
    }
    assert snapshot["signals"][0]["effective_writable"] is False
    assert snapshot["signals"][0]["state_mappings"] == [
        {"raw_value": "1", "state": "running", "label": ""}
    ]
    assert snapshot["devices"][0]["profile"] == {
        "configured": True,
        "reference": "••••••",
        "revision": 1,
    }
    text = json.dumps(snapshot)
    assert "perfil-reservado" not in text and "eng" not in json.dumps(snapshot["metadata"])
    # Editar el borrador no altera la versión.
    path = f"configuration-versions/{version['id']}/"
    before = get(ctx["eng"], path).json()
    assert patch(ctx["eng"], f"equipment/{ctx['eq'].pk}/", {"name": "Renombrado"}).status_code == (
        200
    )
    assert get(ctx["eng"], path).json() == before
    draft = get(ctx["eng"], f"{ctx['path']}/draft/").json()
    assert draft["dirty"] and draft["has_changes"] and draft["next_version"] == 2
    assert draft["changes"]["totals"] == {"added": 0, "removed": 0, "changed": 1}
    for method in ("patch", "put", "delete", "post"):
        call = getattr(ctx["eng"], method)(f"/api/v1/assets/{path}", {}, format="json")
        assert call.status_code == 405


def test_hash_is_deterministic(ctx: dict[str, Any]) -> None:
    plant = ctx["plant_a1"]
    first = configuration.build_content(configuration.load_plant(plant))
    # Un cambio y su reversión vuelven al mismo hash aunque cambien fechas y filas.
    Equipment.objects.filter(pk=ctx["eq"].pk).update(name="Otro")
    changed = configuration.build_content(configuration.load_plant(plant))
    Equipment.objects.filter(pk=ctx["eq"].pk).update(name=ctx["eq"].name)
    second = configuration.build_content(configuration.load_plant(plant))
    digest = configuration.content_hash(first, plant)
    assert digest == configuration.content_hash(second, plant)
    assert digest != configuration.content_hash(changed, plant)
    version = publish(ctx).json()
    assert version["sha256"] == digest
    stored = PlantConfigurationVersion.objects.get(pk=version["id"])
    # Se puede recalcular desde el snapshot guardado.
    assert configuration.content_hash(stored.snapshot, plant) == digest


def test_second_version_and_no_changes(ctx: dict[str, Any]) -> None:
    first = publish(ctx).json()
    repeated = publish(ctx, "Sin cambios reales")
    assert repeated.status_code == 409 and code_of(repeated) == "no_changes"
    post(ctx["eng"], f"logical-signals/{ctx['state'].pk}/deactivate/", {"reason": REASON})
    extra = equipment(ctx["area_a"], kind(ctx["a"], "SIMPLE"), "NUEVO", lifecycle_status="active")
    patch(ctx["eng"], f"device-definitions/{ctx['dev'].pk}/", {"connection_profile_ref": "otra/x"})
    second = publish(ctx, "Equipo nuevo y señal retirada").json()
    assert second["version_number"] == 2
    old = get(ctx["eng"], f"configuration-versions/{first['id']}/").json()
    assert old["status"] == "superseded" and old["snapshot"] == first["snapshot"]
    result = get(
        ctx["eng"], f"configuration-versions/{second['id']}/compare/", other=first["id"]
    ).json()
    sections = result["sections"]
    assert [i["id"] for i in sections["equipment"]["added"]] == [str(extra.pk)]
    assert [i["code"] for i in sections["signals"]["removed"]] == ["EST"]
    assert [i["code"] for i in sections["states"]["removed"]] == ["running"]
    change = sections["devices"]["changed"][0]["changes"]["profile"]
    assert (change["before"]["revision"], change["after"]["revision"]) == (1, 2)
    assert "otra/x" not in json.dumps(result) and "perfil-reservado" not in json.dumps(result)
    listing = get(ctx["eng"], f"{ctx['path']}/versions/").json()
    assert [v["version_number"] for v in listing["results"]] == [2, 1]
    assert "snapshot" not in listing["results"][0]


def test_compare_requires_the_same_visible_plant(ctx: dict[str, Any]) -> None:
    version = publish(ctx).json()
    other_plant = ctx["plant_a2"]
    foreign = PlantConfigurationVersion.objects.create(
        plant=other_plant,
        version_number=1,
        snapshot=configuration.build_snapshot(
            configuration.build_content(configuration.load_plant(other_plant)),
            other_plant,
            1,
            ctx["eq"].created_at,
        ),
        sha256="a" * 64,
        change_summary="Versión de otra planta",
        published_by=ctx["user"],
        published_at=ctx["eq"].created_at,
        source_draft_revision=0,
    )
    path = f"configuration-versions/{version['id']}/compare/"
    root = client_for(make_user("root", superuser=True))
    for client in (ctx["eng"], root):
        response = get(client, path, other=str(foreign.pk))
        assert response.status_code == 400
        assert fields_of(response) == {"other": ["No existe o no tienes acceso."]}
    assert get(ctx["eng"], path).status_code == 400
    assert get(ctx["eng"], f"configuration-versions/{foreign.pk}/").status_code == 404


def test_publish_rules(ctx: dict[str, Any]) -> None:
    short = publish(ctx, "corto")
    assert short.status_code == 400 and "change_summary" in fields_of(short)
    assert publish(ctx, "Servidor en 10.20.30.40").status_code == 400
    extra = post(ctx["eng"], f"{ctx['path']}/publish/", {"change_summary": SUMMARY, "force": True})
    assert extra.status_code == 400
    Plant.objects.filter(pk=ctx["plant_a1"].pk).update(is_active=False)
    inactive = publish(ctx)
    assert inactive.status_code == 409 and code_of(inactive) == "inactive_plant"


def test_sensitive_content_never_reaches_a_snapshot(ctx: dict[str, Any]) -> None:
    """Segunda barrera: textos escritos sin pasar por la API (admin, SQL, migraciones)."""
    for text in ("Equipo en 172.16.0.9", "token=abc123456", "opc.tcp://x", "<script>"):
        Equipment.objects.filter(pk=ctx["eq"].pk).update(description=text)
        result = check(ctx)
        assert codes(result["errors"]) == {"sensitive_content"}, text
        assert text not in json.dumps(result)
        assert publish(ctx).status_code == 409


def test_diagnostics_is_static(ctx: dict[str, Any]) -> None:
    publish(ctx)
    equipment(ctx["area_a"], ctx["type"], "BORRADOR")
    body = get(ctx["eng"], f"plants/{ctx['plant_a1'].pk}/diagnostics/").json()
    assert body["kind"] == "static" and body["live_data"] is False
    assert body["compared_to_version"] == 1 and not body["has_changes"]
    # El borrador aún no se publica, pero el diagnóstico muestra lo que le falta.
    assert codes(body["errors"]) == {"capability_missing"}
    assert "perfil-reservado" not in json.dumps(body)


def test_validation_uses_a_constant_number_of_queries(ctx: dict[str, Any]) -> None:
    def count() -> int:
        with CaptureQueriesContext(connection) as queries:
            data = configuration.load_plant(ctx["plant_a1"])
            configuration.validate(data)
            configuration.build_content(data)
        return len(queries.captured_queries)

    before = count()
    simple = kind(ctx["a"], "SIMPLE")
    for index in range(15):
        item = equipment(ctx["area_a"], simple, f"N{index}", lifecycle_status="active")
        signal(item, "S")
    assert count() == before


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_publications_create_one_version(org: dict[str, Any]) -> None:
    ctx = build(org)
    barrier = threading.Barrier(2)
    outcomes: list[tuple[int, str]] = []

    def run() -> None:
        try:
            client = client_for(ctx["user"])
            barrier.wait(timeout=20)
            response = post(client, f"{ctx['path']}/publish/", {"change_summary": SUMMARY})
            outcomes.append((response.status_code, response.json().get("code", "")))
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == [(201, ""), (409, "no_changes")]
    assert PlantConfigurationVersion.objects.count() == 1


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_edit_during_publication_is_not_lost(org: dict[str, Any]) -> None:
    """Editar y publicar a la vez: la edición queda en la versión o en el borrador, nunca perdida."""
    ctx = build(org)
    barrier = threading.Barrier(2)
    statuses: dict[str, int] = {}

    def run(name: str) -> None:
        try:
            client = client_for(ctx["user"])
            barrier.wait(timeout=20)
            if name == "publish":
                response = post(client, f"{ctx['path']}/publish/", {"change_summary": SUMMARY})
            else:
                response = patch(client, f"equipment/{ctx['eq'].pk}/", {"name": "Editado"})
            statuses[name] = response.status_code
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(name,)) for name in ("publish", "edit")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert statuses == {"publish": 201, "edit": 200}
    version = PlantConfigurationVersion.objects.get()
    config = PlantConfiguration.objects.get(plant=ctx["plant_a1"])
    included = version.snapshot["equipment"][0]["name"] == "Editado"
    assert config.dirty is not included
    assert EdgeNodeDefinition.objects.count() == DeviceDefinition.objects.count() == 1
    assert LogicalSignal.objects.count() == 1
