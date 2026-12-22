"""API de nodos, dispositivos, asociaciones, señales y mapeos; ausencia de conexión y secretos."""

import logging
import socket
from typing import Any

import pytest

from apps.assets.models import DeviceDefinition
from apps.audit.models import AuditEvent

from .assets_support import (
    ENGINEER,
    REASON,
    associate,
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
)
from .catalog_support import unit
from .conftest import client_for, make_user

pytestmark = pytest.mark.django_db
PROFILE = "linea-1/perfil-reservado-77"


@pytest.fixture
def ctx(org: dict[str, Any]) -> dict[str, Any]:
    seed_roles()
    eng = make_user("eng", ENGINEER, access=((org["a"], org["plant_a1"]),))
    root = make_user("root", superuser=True)
    return {
        **org,
        "eng": client_for(eng),
        "root": client_for(root),
        "eq": equipment(org["area_a"], kind(org["a"])),
    }


def shift(ctx: dict[str, Any], path: str, target: str) -> Any:
    return post(ctx["eng"], f"{path}/transition/", {"target_status": target, "reason": REASON})


def test_node_lifecycle(ctx: dict[str, Any]) -> None:
    plant = str(ctx["plant_a1"].pk)
    item = post(
        ctx["eng"],
        "edge-nodes/",
        {"plant": plant, "code": "EDGE", "name": "Nodo", "location_description": "Tablero 2"},
    ).json()
    assert item["lifecycle_status"] == "planned" and len(item["installation_key"]) == 36
    key = patch(ctx["eng"], f"edge-nodes/{item['id']}/", {"installation_key": plant})
    assert key.status_code == 400
    path = f"edge-nodes/{item['id']}"
    assert code_of(shift(ctx, path, "suspended")) == "invalid_transition"
    for target in ("installed", "suspended", "installed"):
        assert shift(ctx, path, target).json()["lifecycle_status"] == target
    device(ctx["plant_a1"], edge_node_id=item["id"])
    assert code_of(shift(ctx, path, "retired")) == "has_dependents"
    DeviceDefinition.objects.update(lifecycle_status="retired")
    assert shift(ctx, path, "retired").status_code == 200
    assert code_of(shift(ctx, path, "installed")) == "retired_is_final"
    body = {"plant": plant, "code": "D9", "name": "D9", "edge_node": item["id"]}
    assert code_of(post(ctx["eng"], "device-definitions/", body)) == "retired_node"
    history = get(ctx["eng"], f"{path}/history/").json()
    assert history["count"] == 5
    assert history["results"][0]["reason"] == REASON


def test_device_profile_is_never_returned(ctx: dict[str, Any], caplog: Any) -> None:
    caplog.set_level(logging.DEBUG)
    edge = node(ctx["plant_a1"])
    created = post(
        ctx["eng"],
        "device-definitions/",
        {
            "plant": str(ctx["plant_a1"].pk),
            "code": "PLC",
            "name": "Controlador",
            "edge_node": str(edge.pk),
            "planned_driver": "opcua",
            "connection_profile_ref": PROFILE,
        },
    )
    assert created.status_code == 201, created.content
    item = created.json()
    assert item["connection_profile"] == {
        "configured": True,
        "reference": "••••••",
        "revision": 1,
    }
    assert "connection_profile_ref" not in item
    path = f"device-definitions/{item['id']}/"
    changed = patch(ctx["eng"], path, {"connection_profile_ref": f"{PROFILE}-b"})
    assert changed.json()["connection_profile"]["revision"] == 2
    same = patch(ctx["eng"], path, {"connection_profile_ref": f"{PROFILE}-b"})
    assert same.json()["connection_profile"]["revision"] == 2
    outputs = [created, changed, same, get(ctx["eng"], path), get(ctx["eng"], f"{path}history/")]
    outputs.append(get(ctx["eng"], "device-definitions/"))
    outputs.append(get(ctx["root"], path))
    outputs.append(ctx["root"].get("/api/v1/audit/events/"))
    assert all("perfil-reservado" not in r.content.decode() for r in outputs)
    assert "perfil-reservado" not in str(list(AuditEvent.objects.values_list("changes", "details")))
    for bad in ("192.168.0.4", "opc.tcp://plc", "../x", "/x", "usuario clave", "a" * 200):
        response = patch(ctx["eng"], path, {"connection_profile_ref": bad})
        assert response.status_code == 400 and bad not in response.content.decode(), bad
    assert "perfil-reservado" not in caplog.text
    cleared = patch(ctx["eng"], path, {"connection_profile_ref": ""}).json()
    assert cleared["connection_profile"] == {"configured": False, "reference": "", "revision": 3}


def test_sensitive_fields_and_drivers(ctx: dict[str, Any]) -> None:
    base = {"plant": str(ctx["plant_a1"].pk), "code": "D", "name": "D"}
    for field in ("host", "ip", "port", "username", "password", "token", "certificate", "address"):
        response = post(ctx["eng"], "device-definitions/", {**base, field: "dato-privado"})
        assert response.status_code == 400 and field in fields_of(response)
        assert "dato-privado" not in response.content.decode()
    for driver in ("os.system", "apps.assets.models", "snap7", ""):
        response = post(ctx["eng"], "device-definitions/", {**base, "planned_driver": driver})
        assert response.status_code == 400 and "planned_driver" in fields_of(response)


def test_validate_config_never_opens_a_socket(ctx: dict[str, Any], monkeypatch: Any) -> None:
    edge = node(ctx["plant_a1"])
    item = device(ctx["plant_a1"], edge_node=edge, planned_driver="modbus_tcp")
    real = socket.socket.connect
    attempts: list[Any] = []

    def connect(self: Any, address: Any) -> Any:
        # Solo la conexión del propio MES con PostgreSQL es legítima.
        attempts.append(address)
        raise AssertionError(f"Intento de red: {address}")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(socket, "getaddrinfo", connect)
    response = post(ctx["eng"], f"device-definitions/{item.pk}/validate-config/")
    report = post(ctx["eng"], f"plants/{ctx['plant_a1'].pk}/configuration/validate/")
    monkeypatch.setattr(socket.socket, "connect", real)
    assert not attempts and response.status_code == 200 and report.status_code == 200
    body = response.json()
    assert body["valid"] and not body["connection_tested"]
    assert [w["code"] for w in body["warnings"]] == ["profile_missing"]
    alone = device(ctx["plant_a1"], "SOLO")
    result = post(ctx["eng"], f"device-definitions/{alone.pk}/validate-config/").json()
    assert not result["valid"] and result["errors"][0]["code"] == "device_without_active_node"
    extra = post(ctx["eng"], f"device-definitions/{alone.pk}/validate-config/", {"host": "x"})
    assert extra.status_code == 400


def test_assets_code_has_no_network_or_dynamic_imports() -> None:
    """Frontera MES/HMI: el módulo no importa red, drivers ni ejecución dinámica."""
    import re
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "apps" / "assets"
    forbidden = re.compile(
        r"^\s*(import|from)\s+(socket|ssl|http|urllib|requests|httpx|asyncio|subprocess|importlib"
        r"|pymodbus|asyncua|opcua|snap7)\b|__import__|\beval\(|\bexec\(",
        re.MULTILINE,
    )
    for path in source.rglob("*.py"):
        assert not forbidden.search(path.read_text(encoding="utf-8")), path


def test_associations(ctx: dict[str, Any]) -> None:
    eng, path = ctx["eng"], f"equipment/{ctx['eq'].pk}/devices/"
    first, second = device(ctx["plant_a1"], "D1"), device(ctx["plant_a1"], "D2")
    foreign = device(ctx["plant_a2"], "DX")
    created = post(eng, path, {"device": str(first.pk), "role": "primary"})
    assert created.status_code == 201, created.content
    link = created.json()
    assert code_of(post(eng, path, {"device": str(second.pk), "role": "primary"})) == (
        "primary_exists"
    )
    for client in (eng, ctx["root"]):
        outside = post(client, path, {"device": str(foreign.pk), "role": "secondary"})
        assert outside.status_code == 400
        assert fields_of(outside) == {"device": ["No existe o no tienes acceso."]}
    other = post(eng, path, {"device": str(second.pk), "role": "secondary"}).json()
    promoted = patch(eng, f"equipment-device-associations/{other['id']}/", {"role": "primary"})
    assert code_of(promoted) == "primary_exists"
    body = {
        "equipment": str(ctx["eq"].pk),
        "code": "S",
        "name": "S",
        "purpose": "other",
        "data_type": "string",
        "device_definition": str(first.pk),
    }
    signal = post(eng, "logical-signals/", body).json()
    deactivate = f"equipment-device-associations/{link['id']}/deactivate/"
    assert code_of(post(eng, deactivate, {"reason": REASON})) == "association_in_use"
    post(eng, f"logical-signals/{signal['id']}/deactivate/", {"reason": REASON})
    assert post(eng, deactivate, {"reason": REASON}).json()["is_active"] is False
    again = post(eng, f"logical-signals/{signal['id']}/activate/", {"reason": REASON})
    assert code_of(again) == "device_not_associated"
    assert (
        patch(eng, f"equipment-device-associations/{other['id']}/", {"role": "primary"}).json()[
            "role"
        ]
        == "primary"
    )
    blocked = shift(ctx, f"device-definitions/{second.pk}", "retired")
    assert code_of(blocked) == "has_dependents"
    assert get(eng, path, is_active="true").json()["count"] == 1
    assert get(eng, "equipment-device-associations/", device=str(first.pk)).json()["count"] == 1
    listed = get(eng, "device-definitions/", equipment=str(ctx["eq"].pk)).json()
    assert [row["code"] for row in listed["results"]] == ["D2"]


def test_signal_rules(ctx: dict[str, Any]) -> None:
    eng = ctx["eng"]
    linked, loose = device(ctx["plant_a1"], "D1"), device(ctx["plant_a1"], "D2")
    associate(ctx["eq"], linked)

    def create(code: str, purpose: str, data_type: str, **extra: Any) -> Any:
        return post(
            eng,
            "logical-signals/",
            {
                "equipment": str(ctx["eq"].pk),
                "code": code,
                "name": code,
                "purpose": purpose,
                "data_type": data_type,
                **extra,
            },
        )

    celsius = str(unit("degC").pk)
    ok = create("T", "measurement", "decimal", uom=celsius, device_definition=str(linked.pk))
    assert ok.status_code == 201, ok.content
    command = create("CMD", "command_request", "boolean", writable_requested=True).json()
    assert command["writable_requested"] and command["effective_writable"] is False
    for payload, field in (
        (("A", "measurement", "decimal", {}), "uom"),
        (("B", "state", "decimal", {}), "data_type"),
        (("C", "command_request", "boolean", {}), "writable_requested"),
        (("D", "other", "string", {"uom": celsius}), "uom"),
        (("E", "other", "string", {"effective_writable": True}), "effective_writable"),
        (("F", "other", "string", {"address": "40001"}), "address"),
        (("G", "other", "string", {"node_id": "i=85"}), "node_id"),
        (("H", "other", "string", {"current_value": 1}), "current_value"),
        (("I", "other", "string", {"writable_requested": "true"}), "writable_requested"),
    ):
        code, purpose, data_type, extra = payload
        response = create(code, purpose, data_type, **extra)
        assert response.status_code == 400 and field in fields_of(response), response.content
    unlinked = create("Z", "other", "string", device_definition=str(loose.pk))
    assert code_of(unlinked) == "device_not_associated"
    assert create("t", "other", "string").status_code == 409
    ph = create("PH", "measurement", "decimal", dimensionless_reason="El pH no tiene unidad")
    assert ph.status_code == 201
    rows = get(eng, "logical-signals/", writable_requested="true").json()
    assert [row["code"] for row in rows["results"]] == ["CMD"]
    assert get(eng, f"equipment/{ctx['eq'].pk}/signals/").json()["count"] == 3


@pytest.mark.parametrize(
    ("data_type", "good", "bad"),
    [
        ("boolean", [("true", "true"), ("0", "false")], ["sí", "2", ""]),
        ("integer", [("01", "1"), ("-5", "-5")], ["1.5", "uno", ""]),
        ("string", [(" RUN ", "RUN"), ("STOP", "STOP")], ["", "10.0.0.9"]),
    ],
)
def test_state_mappings(
    ctx: dict[str, Any], data_type: str, good: list[tuple[str, str]], bad: list[str]
) -> None:
    eng = ctx["eng"]
    signal = post(
        eng,
        "logical-signals/",
        {
            "equipment": str(ctx["eq"].pk),
            "code": "EST",
            "name": "Estado",
            "purpose": "state",
            "data_type": data_type,
        },
    ).json()
    path = f"logical-signals/{signal['id']}/state-mappings/"
    created = []
    for raw, canonical in good:
        response = post(eng, path, {"raw_value": raw, "state_definition": "running"})
        assert response.status_code == 201, response.content
        assert response.json()["raw_value"] == canonical
        created.append(response.json())
    for raw in bad:
        response = post(eng, path, {"raw_value": raw, "state_definition": "running"})
        assert response.status_code == 400 and "raw_value" in fields_of(response), raw
    repeated = post(eng, path, {"raw_value": good[0][0].lower(), "state_definition": "stopped"})
    assert code_of(repeated) == "duplicate_raw_value"
    unknown = post(eng, path, {"raw_value": good[0][0], "state_definition": "volando"})
    assert unknown.status_code == 400
    locked = patch(eng, f"logical-signals/{signal['id']}/", {"purpose": "other"})
    assert code_of(locked) == "signal_has_mappings"
    for item in created:
        off = post(eng, f"signal-state-mappings/{item['id']}/deactivate/", {"reason": REASON})
        assert off.status_code == 200
    assert patch(eng, f"logical-signals/{signal['id']}/", {"purpose": "other"}).status_code == 200
    assert code_of(post(eng, path, {"raw_value": "1", "state_definition": "idle"})) == (
        "signal_not_state"
    )


def test_state_catalog(ctx: dict[str, Any]) -> None:
    states = get(ctx["eng"], "state-definitions/").json()["results"]
    assert [item["code"] for item in states] == [
        "unknown",
        "idle",
        "running",
        "stopped",
        "fault",
        "maintenance",
        "cleaning",
    ]
