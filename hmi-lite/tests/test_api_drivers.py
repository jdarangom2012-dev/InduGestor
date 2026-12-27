"""API local del Sprint 12: drivers, prueba de conexión, exploración, importación y diagnóstico."""

from __future__ import annotations

import json

import pytest
from simthread import ServerThread
from test_api import API, audit_rows, make_device

from indugestor_hmi.simservers import ModbusSimServer, OpcUaSimServer


@pytest.fixture
def modbus():
    with ServerThread(ModbusSimServer()) as server:
        yield server


@pytest.fixture
def opcua():
    with ServerThread(OpcUaSimServer()) as server:
        yield server


def modbus_device(client, port, code="PLC-01", **profile):
    return make_device(
        client,
        code,
        driver="modbus_tcp",
        endpoint_profile={"host": "127.0.0.1", "port": port, **profile},
    )


def test_drivers_y_capacidades(eng, view):
    drivers = {d["id"]: d for d in view.get(f"{API}/drivers").json()["results"]}
    assert set(drivers) == {"simulator", "modbus_tcp", "opcua"}
    # Sprint 14: los tres declaran escritura; el uso exige tag read_write y política publicada.
    assert all(d["write"] is True and "write" in d["capabilities"] for d in drivers.values())
    assert "block_planning" in drivers["modbus_tcp"]["capabilities"]
    assert "subscription" in drivers["opcua"]["capabilities"]
    assert drivers["opcua"]["tested_against"]
    assert view.get(f"{API}/drivers/opcua").json()["limits"]["browse_nodes"] == 500
    assert view.get(f"{API}/drivers/profinet").status_code == 404


def test_prueba_de_conexion_sin_guardar(eng, view, modbus):
    body = {"driver": "modbus_tcp", "endpoint_profile": {"host": "127.0.0.1", "port": modbus.port}}
    ok = eng.post(f"{API}/devices/test-connection", json=body)
    assert ok.status_code == 200 and ok.json()["ok"] is True
    assert eng.get(f"{API}/devices").json()["count"] == 0  # no guardó nada
    closed = {"driver": "modbus_tcp", "endpoint_profile": {"host": "127.0.0.1", "port": 1}}
    down = eng.post(f"{API}/devices/test-connection", json=closed).json()
    assert down == {"ok": False, "detail": "connect_failed", "latency_ms": None}
    bad = eng.post(
        f"{API}/devices/test-connection",
        json={"driver": "modbus_tcp", "endpoint_profile": {"host": "x y", "port": 99999}},
    )
    assert bad.status_code == 400 and "endpoint_profile" in bad.json()["fields"]
    assert view.post(f"{API}/devices/test-connection", json=body).status_code == 403
    rows = audit_rows(eng, action="device.connection_tested")
    assert len(rows) == 2 and "127.0.0.1" not in json.dumps([r["after"] for r in rows])


def test_consulta_no_ve_ip_endpoint_ni_usuario(eng, view, opcua):
    device = make_device(
        eng,
        "OPC-01",
        driver="opcua",
        endpoint_profile={
            "endpoint": opcua.endpoint,
            "username": "lector",
            "password": "env:HMI_TEST_OPC_PASS",
        },
    )
    mine = eng.get(f"{API}/devices/{device['id']}").json()["endpoint_profile"]
    assert mine["endpoint"] == opcua.endpoint and mine["password"] == "***"
    theirs = view.get(f"{API}/devices/{device['id']}").json()["endpoint_profile"]
    assert theirs["endpoint"] == "•••" and theirs["username"] == "•••"
    listed = view.get(f"{API}/devices").json()["results"][0]["endpoint_profile"]
    assert listed["endpoint"] == "•••"
    diagnostics = view.get(f"{API}/devices/{device['id']}/diagnostics").json()
    assert opcua.endpoint not in json.dumps(diagnostics)
    assert opcua.endpoint not in json.dumps(view.get(f"{API}/audit").json())
    assert opcua.endpoint in json.dumps(eng.get(f"{API}/audit").json())


def test_escritura_solo_en_areas_escribibles_y_direccion_segun_tipo(eng, modbus):
    device = modbus_device(eng, modbus.port)
    base = {"device_id": device["id"], "code": "T1", "name": "T1", "data_type": "float"}
    # Registros de entrada (ir) y entradas discretas (di) no se escriben.
    rw = eng.post(f"{API}/tags", json={**base, "address": "ir:4:float32", "access": "read_write"})
    assert rw.status_code == 400 and "access" in rw.json()["fields"]
    ok = {**base, "code": "SP1", "address": "hr:40:float32", "access": "read_write"}
    assert eng.post(f"{API}/tags", json=ok).status_code == 201
    mismatch = eng.post(f"{API}/tags", json={**base, "address": "co:1"})
    assert mismatch.status_code == 400 and "address" in mismatch.json()["fields"]
    created = eng.post(f"{API}/tags", json={**base, "address": "HR:4:FLOAT32"})
    assert created.status_code == 201 and created.json()["address"] == "hr:4:float32"
    check = eng.post(
        f"{API}/tags/validate-address",
        json={"device_id": device["id"], "address": "hr:6:float32:cdab", "data_type": "float"},
    ).json()
    assert check == {"valid": True, "error": None, "normalized": "hr:6:float32:CDAB"}
    wrong = eng.post(
        f"{API}/tags/validate-address",
        json={"device_id": device["id"], "address": "hr:1:bool", "data_type": "bool"},
    ).json()
    assert wrong["valid"] is False and wrong["error"]
    ghost = eng.post(f"{API}/tags/validate-address", json={"device_id": "nada", "address": "hr:1"})
    assert ghost.status_code == 400


CSV = """code;name;address;data_type;unit;poll_interval_ms
TEMP-1;Temperatura;hr:4:float32;float;°C;1000
CONT-1;Contador;hr:0:int16;int;;500
MARCHA-1;Marcha;co:0;bool;;1000
LOTE-1;Lote;hr:12:string:4;string;;5000
"""


def test_importar_valida_primero_y_luego_todo_o_nada(eng, view, modbus):
    device = modbus_device(eng, modbus.port)
    body = {"device_id": device["id"], "format": "csv", "content": CSV}
    preview = eng.post(f"{API}/tags/import", json=body)
    assert preview.status_code == 200
    data = preview.json()
    assert data["valid"] is True and data["rows"] == 4 and data["imported"] == 0
    assert eng.get(f"{API}/tags").json()["count"] == 0
    broken = CSV + "MALO-1;Malo;hr:1:bool;bool;;1000\nTEMP-1;Repetido;hr:30;int;;1000\nX;;;;;\n"
    report = eng.post(
        f"{API}/tags/import", json={**body, "content": broken, "dry_run": False}
    ).json()
    assert report["valid"] is False and report["imported"] == 0
    assert {e["row"] for e in report["errors"]} == {5, 6, 7}
    assert eng.get(f"{API}/tags").json()["count"] == 0  # nada a medias
    done = eng.post(f"{API}/tags/import", json={**body, "dry_run": False})
    assert done.status_code == 201 and done.json()["imported"] == 4
    assert eng.get(f"{API}/tags").json()["count"] == 4
    again = eng.post(f"{API}/tags/import", json={**body, "dry_run": False}).json()
    assert again["imported"] == 0 and len(again["errors"]) == 4  # códigos ya existen
    as_json = json.dumps([{"code": "P-1", "name": "P", "address": "hr:8:float64"}])
    imported = eng.post(
        f"{API}/tags/import",
        json={"device_id": device["id"], "format": "json", "content": as_json, "dry_run": False},
    ).json()
    assert imported["imported"] == 1
    assert len(audit_rows(eng, action="tag.imported")) == 2
    assert view.post(f"{API}/tags/import", json=body).status_code == 403
    too_many = "code,name,address\n" + "".join(f"T{i},T,hr:{i}\n" for i in range(1001))
    big = eng.post(f"{API}/tags/import", json={**body, "content": too_many, "format": "csv"})
    assert big.status_code == 400


def test_explorar_opcua_y_aceptar_certificado(eng, view, opcua, modbus):
    device = make_device(
        eng, "OPC-01", driver="opcua", endpoint_profile={"endpoint": opcua.endpoint}
    )
    root = eng.post(f"{API}/devices/{device['id']}/browse", json={})
    assert root.status_code == 200
    assert any(item["display_name"] == "Linea1" for item in root.json()["items"])
    line = eng.post(
        f"{API}/devices/{device['id']}/browse", json={"node_id": f"ns={opcua.ns};s=Linea1"}
    ).json()
    assert {i["display_name"] for i in line["items"]} >= {"Temperatura", "Encendido"}
    assert view.post(f"{API}/devices/{device['id']}/browse", json={}).status_code == 403
    bad = eng.post(f"{API}/devices/{device['id']}/browse", json={"node_id": "nada"})
    assert bad.status_code == 400
    assert eng.post(f"{API}/devices/no-existe/browse", json={}).status_code == 404
    plc = modbus_device(eng, modbus.port)
    assert eng.post(f"{API}/devices/{plc['id']}/browse", json={}).status_code == 400
    assert len(audit_rows(eng, action="device.browsed")) == 2
    trust = eng.post(
        f"{API}/devices/{device['id']}/trust-certificate",
        json={"row_version": device["row_version"], "sha256": "a" * 64},
    )
    assert trust.status_code == 200
    profile = trust.json()["endpoint_profile"]
    assert profile["trusted_server_sha256"] == "a" * 64
    invalid = eng.post(
        f"{API}/devices/{device['id']}/trust-certificate",
        json={"row_version": trust.json()["row_version"], "sha256": "xyz"},
    )
    assert invalid.status_code == 400
    denied = view.post(
        f"{API}/devices/{device['id']}/trust-certificate",
        json={"row_version": trust.json()["row_version"], "sha256": "b" * 64},
    )
    assert denied.status_code == 403
    # Consulta intentó explorar y aceptar el certificado: ambos quedan auditados como denegados.
    assert len(audit_rows(eng, result="denied")) == 2


def test_diagnostico_del_dispositivo(eng, view, modbus):
    device = modbus_device(eng, modbus.port)
    diag = view.get(f"{API}/devices/{device['id']}/diagnostics")
    assert diag.status_code == 200
    data = diag.json()
    assert data["driver_info"]["id"] == "modbus_tcp"
    assert set(data["qualities"]) == {"good", "uncertain", "bad", "stale", "no_data"}
    assert {"state", "latency_ms", "events", "groups", "driver"} <= set(data)
    assert view.get(f"{API}/devices/nada/diagnostics").status_code == 404


def test_importar_opcua_en_csv_con_punto_y_coma_y_coma(eng, opcua):
    device = make_device(
        eng, "OPC-02", driver="opcua", endpoint_profile={"endpoint": opcua.endpoint}
    )
    quoted = 'code;name;address;data_type\nT1;T;"ns=2;s=Linea1.Temperatura";float\n'
    comma = "code,name,address,data_type\nT2,T,ns=2;s=Linea1.Encendido,bool\n"
    for content in (quoted, comma):
        result = eng.post(
            f"{API}/tags/import",
            json={"device_id": device["id"], "content": content, "dry_run": False},
        ).json()
        assert result["imported"] == 1, result
    addresses = {t["address"] for t in eng.get(f"{API}/tags").json()["results"]}
    assert addresses == {"ns=2;s=Linea1.Temperatura", "ns=2;s=Linea1.Encendido"}


def test_datos_de_demostracion_con_drivers(settings, clock):
    from datetime import UTC, datetime

    from indugestor_hmi.seed import seed_demo, seed_drivers
    from indugestor_hmi.store import Store

    store = Store(settings.db_path)
    now = datetime.now(UTC)
    seed_demo(store, settings, now)
    assert "PLC-SIM" in seed_drivers(store, settings, now)
    counts = dict(
        store.query(
            "SELECT d.code, count(t.id) AS n FROM device d LEFT JOIN tag t "
            "ON t.device_id = d.id GROUP BY d.code"
        )[i].values()
        for i in range(3)
    )
    assert counts == {"OPC-SIM": 5, "PLC-SIM": 7, "SIM-01": 100}
    assert "ya existen" in seed_drivers(store, settings, now)
    # Sprint 14: tags escribibles con política publicada y su pantalla.
    from indugestor_hmi.seed import seed_commands

    assert "DEMO-COMANDOS" in seed_commands(store, settings, now)
    published = store.query(
        "SELECT tag_code, risk FROM write_policy WHERE state = 'published' ORDER BY tag_code"
    )
    assert [(r["tag_code"], r["risk"]) for r in published] == [
        ("PLC-ARRANQUE", "medium"),
        ("PLC-BLOQUEO", "low"),
        ("PLC-CONSIGNA", "low"),
        ("PLC-VELOC", "high"),
    ]
    assert "ya existen" in seed_commands(store, settings, now)
    store.close()
