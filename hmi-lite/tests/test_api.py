"""API local: sesión, permisos, configuración, redacción de secretos y auditoría."""

from __future__ import annotations

import json
import sqlite3

import pytest
from conftest import PASSWORD

API = "/api/local/v1"


def make_device(client, code="SIM-01", **extra):
    body = {"code": code, "name": "Simulado", "endpoint_profile": {}, **extra}
    response = client.post(f"{API}/devices", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_tag(client, device_id, code="T-001", **extra):
    body = {
        "device_id": device_id,
        "code": code,
        "name": code,
        "address": "sine(offset=50, amplitude=5, period=30)",
        "data_type": "float",
        **extra,
    }
    response = client.post(f"{API}/tags", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def audit_rows(client, **filters):
    query = "&".join(f"{k}={v}" for k, v in filters.items())
    return client.get(f"{API}/audit?{query}").json()["results"]


# Sesión --------------------------------------------------------------------------------------


def test_sesion_login_me_logout(anon):
    assert anon.get(f"{API}/auth/me").status_code == 401
    bad = anon.post(f"{API}/auth/login", json={"username": "ingenieria", "password": "x" * 12})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_credentials"
    ghost = anon.post(f"{API}/auth/login", json={"username": "nadie", "password": "x" * 12})
    assert ghost.json()["code"] == "invalid_credentials"  # mismo mensaje: no revela usuarios
    ok = anon.post(f"{API}/auth/login", json={"username": "ingenieria", "password": PASSWORD})
    assert ok.status_code == 200
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    me = anon.get(f"{API}/auth/me").json()
    assert me["role"] == "engineering" and me["can_configure"] is True
    assert PASSWORD not in ok.text
    no_csrf = anon.post(f"{API}/auth/logout")
    assert no_csrf.status_code == 403 and no_csrf.json()["code"] == "csrf_failed"
    out = anon.post(f"{API}/auth/logout", headers={"X-CSRF-Token": me["csrf_token"]})
    assert out.status_code == 204
    assert anon.get(f"{API}/auth/me").status_code == 401


def test_bloqueo_tras_intentos_fallidos(anon):
    for _ in range(5):
        anon.post(f"{API}/auth/login", json={"username": "consulta", "password": "y" * 12})
    blocked = anon.post(f"{API}/auth/login", json={"username": "consulta", "password": PASSWORD})
    assert blocked.status_code == 429


def test_errores_tienen_formato_comun_y_correlacion(eng):
    response = eng.get(f"{API}/devices/no-existe", headers={"X-Correlation-ID": "abc12345-x"})
    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"code", "message", "fields", "correlation_id"}
    assert body["correlation_id"] == "abc12345-x"
    assert response.headers["x-correlation-id"] == "abc12345-x"
    assert response.headers["cache-control"] == "no-store"


# Permisos ------------------------------------------------------------------------------------


def test_consulta_ve_pero_no_configura_y_queda_auditado(eng, view):
    device = make_device(eng)
    assert view.get(f"{API}/devices").json()["count"] == 1
    assert view.get(f"{API}/diagnostics").status_code == 200
    attempts = [
        view.post(f"{API}/devices", json={"code": "X", "name": "X"}),
        view.patch(f"{API}/devices/{device['id']}", json={"row_version": 1, "name": "Y"}),
        view.post(f"{API}/devices/{device['id']}/disable"),
        view.delete(f"{API}/devices/{device['id']}"),
        view.post(f"{API}/tags/bulk", json={}),
        view.patch(f"{API}/node", json={"name": "Otro"}),
    ]
    assert all(r.status_code in (403, 400) for r in attempts)
    assert sum(r.status_code == 403 for r in attempts) >= 5
    denied = audit_rows(eng, result="denied")
    assert len(denied) >= 5 and all(row["actor"] == "consulta" for row in denied)
    # La vista previa del simulador no cambia nada: Consulta también puede usarla.
    preview = view.post(f"{API}/simulator/preview", json={"address": "const(value=1)", "count": 2})
    assert preview.status_code == 200


# Dispositivos --------------------------------------------------------------------------------


def test_crud_de_dispositivo_con_version_y_auditoria(eng):
    device = make_device(eng)
    assert device["driver"] == "simulator" and device["row_version"] == 1
    dup = eng.post(f"{API}/devices", json={"code": "sim-01", "name": "Otro"})
    assert dup.status_code == 409 and dup.json()["code"] == "code_taken"
    changed = eng.patch(f"{API}/devices/{device['id']}", json={"row_version": 1, "name": "Nuevo"})
    assert changed.status_code == 200 and changed.json()["row_version"] == 2
    stale = eng.patch(f"{API}/devices/{device['id']}", json={"row_version": 1, "name": "Viejo"})
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    code_change = eng.patch(f"{API}/devices/{device['id']}", json={"row_version": 2, "code": "X"})
    assert code_change.status_code == 400  # el código no cambia
    rows = audit_rows(eng, entity="device")
    assert [r["action"] for r in rows][::-1] == ["device.created", "device.updated"]
    assert rows[0]["before"]["name"] == "Simulado" and rows[0]["after"]["name"] == "Nuevo"
    assert eng.delete(f"{API}/devices/{device['id']}").status_code == 204
    assert eng.get(f"{API}/devices/{device['id']}").status_code == 404


def test_solo_driver_simulador_y_perfil_validado(eng):
    real = eng.post(f"{API}/devices", json={"code": "PLC", "name": "PLC", "driver": "modbus"})
    assert real.status_code == 400
    extra = eng.post(
        f"{API}/devices",
        json={"code": "S", "name": "S", "endpoint_profile": {"host": "x", "latency_ms": 99999}},
    )
    assert extra.status_code == 400
    assert len(extra.json()["fields"]["endpoint_profile"]) == 2
    missing = eng.post(
        f"{API}/devices", json={"code": "S", "name": "S", "endpoint_profile": {"scenario": "NO"}}
    )
    assert "El escenario no existe." in missing.json()["fields"]["endpoint_profile"]


def test_secretos_solo_por_referencia_y_siempre_redactados(eng, monkeypatch):
    from indugestor_hmi.drivers import simulator

    # El simulador no usa credenciales; para probar la regla común se le permite una clave.
    original = simulator.validate_profile
    monkeypatch.setattr(
        simulator,
        "validate_profile",
        lambda profile: original({k: v for k, v in profile.items() if k != "password_ref"}),
    )
    literal = eng.post(
        f"{API}/devices",
        json={"code": "S", "name": "S", "endpoint_profile": {"password_ref": "Secreto123"}},
    )
    assert literal.status_code == 400
    assert "Secreto123" not in literal.text
    device = make_device(eng, "S2", endpoint_profile={"password_ref": "env:PLC_CLAVE"})
    assert device["endpoint_profile"]["password_ref"] == "***"
    listed = eng.get(f"{API}/devices").text + eng.get(f"{API}/audit").text
    assert "PLC_CLAVE" not in listed
    # Editar con el valor redactado conserva la referencia guardada.
    kept = eng.patch(
        f"{API}/devices/{device['id']}",
        json={"row_version": 1, "endpoint_profile": {"password_ref": "***", "latency_ms": 5}},
    )
    assert kept.status_code == 200
    stored = (
        sqlite3.connect(eng.app.state.hmi.settings.db_path)
        .execute("SELECT endpoint_profile FROM device WHERE id = ?", (device["id"],))
        .fetchone()[0]
    )
    assert json.loads(stored)["password_ref"] == "env:PLC_CLAVE"


def test_habilitar_y_deshabilitar_es_idempotente(eng):
    device = make_device(eng)
    first = eng.post(f"{API}/devices/{device['id']}/disable")
    again = eng.post(f"{API}/devices/{device['id']}/disable")
    assert first.json()["enabled"] is False and again.json()["enabled"] is False
    assert again.json()["row_version"] == first.json()["row_version"]
    actions = [r["action"] for r in audit_rows(eng, entity="device")]
    assert actions.count("device.disabled") == 1
    assert eng.post(f"{API}/devices/{device['id']}/enable").json()["enabled"] is True


def test_prueba_de_conexion(eng):
    device = make_device(eng)
    result = eng.post(f"{API}/devices/{device['id']}/test").json()
    assert result["ok"] is True and result["detail"] == "simulator_ready"
    assert audit_rows(eng, action="device.tested")


def test_parametros_estrictos_paginacion_y_orden(eng):
    for code in ("B", "A", "C"):
        make_device(eng, code)
    assert eng.get(f"{API}/devices?foo=1").status_code == 400
    assert eng.get(f"{API}/devices?ordering=password").status_code == 400
    assert eng.get(f"{API}/devices?page_size=500").status_code == 400
    page = eng.get(f"{API}/devices?ordering=-code&page_size=2").json()
    assert page["count"] == 3 and [d["code"] for d in page["results"]] == ["C", "B"]
    assert [d["code"] for d in eng.get(f"{API}/devices?q=C").json()["results"]] == ["C"]


# Tags ----------------------------------------------------------------------------------------


def test_crud_de_tag_y_validaciones(eng):
    device = make_device(eng)
    tag = make_tag(eng, device["id"], unit="°C", min_value="0", max_value="100")
    assert tag["access"] == "read_only" and tag["poll_interval_ms"] == 1000
    assert tag["device_code"] == "SIM-01"
    bad = eng.post(
        f"{API}/tags",
        json={
            "device_id": device["id"],
            "code": "T-2",
            "name": "x",
            "address": "plc(db=1)",
            "data_type": "float",
            "poll_interval_ms": 50,
            "scale": 0,
            "min_value": 10,
            "max_value": 5,
        },
    )
    assert bad.status_code == 400
    assert {"address", "poll_interval_ms", "scale", "max_value"} <= set(bad.json()["fields"])
    foreign = eng.post(
        f"{API}/tags",
        json={
            "device_id": "ajeno",
            "code": "T-3",
            "name": "x",
            "address": "const",
            "data_type": "int",
        },
    )
    assert foreign.status_code == 400 and foreign.json()["fields"] == {
        "device_id": ["El dispositivo no es válido."]
    }
    patched = eng.patch(
        f"{API}/tags/{tag['id']}", json={"row_version": 1, "deadband": "0.5", "unit": "K"}
    )
    assert patched.json()["deadband"] == "0.5" and patched.json()["row_version"] == 2
    assert eng.delete(f"{API}/devices/{device['id']}").json()["code"] == "device_has_tags"
    assert eng.delete(f"{API}/tags/{tag['id']}").status_code == 204
    assert eng.get(f"{API}/tags/{tag['id']}").status_code == 404


def test_alta_masiva_es_todo_o_nada(eng):
    device = make_device(eng)
    make_tag(eng, device["id"], code="T-050")
    clash = eng.post(
        f"{API}/tags/bulk",
        json={
            "device_id": device["id"],
            "code_prefix": "T-",
            "count": 100,
            "address_template": "ramp(min=0, max={n}, period=60)",
        },
    )
    assert clash.status_code == 409
    assert eng.get(f"{API}/tags").json()["count"] == 1
    ok = eng.post(
        f"{API}/tags/bulk",
        json={
            "device_id": device["id"],
            "code_prefix": "N-",
            "count": 100,
            "address_template": "ramp(min=0, max={n}, period=60)",
        },
    )
    assert ok.status_code == 201 and ok.json()["count"] == 100
    assert ok.json()["results"][0]["code"] == "N-001"
    assert ok.json()["results"][99]["address"] == "ramp(min=0, max=100, period=60)"
    assert eng.get(f"{API}/tags?device={device['id']}").json()["count"] == 101
    too_many = eng.post(
        f"{API}/tags/bulk",
        json={
            "device_id": device["id"],
            "code_prefix": "Z",
            "count": 1001,
            "address_template": "const",
        },
    )
    assert too_many.status_code == 400


# Escenarios ----------------------------------------------------------------------------------


def test_escenarios_y_uso_por_dispositivo(eng):
    created = eng.post(
        f"{API}/simulator/scenarios",
        json={
            "code": "FALLA",
            "name": "Falla",
            "seed": 9,
            "faults": [{"target": "device", "start": 10, "duration": 5, "every": 60}],
        },
    )
    assert created.status_code == 201
    scenario = created.json()
    bad = eng.post(
        f"{API}/simulator/scenarios",
        json={
            "code": "X",
            "name": "X",
            "faults": [{"target": "device", "start": 0, "duration": 9, "every": 5}],
        },
    )
    assert bad.status_code == 400
    make_device(eng, endpoint_profile={"scenario": "FALLA"})
    in_use = eng.delete(f"{API}/simulator/scenarios/{scenario['id']}")
    assert in_use.status_code == 409 and in_use.json()["code"] == "scenario_in_use"
    patched = eng.patch(
        f"{API}/simulator/scenarios/{scenario['id']}", json={"row_version": 1, "seed": 10}
    )
    assert patched.json()["seed"] == 10
    preview = eng.post(
        f"{API}/simulator/preview",
        json={
            "address": "ramp(min=0, max=10, period=20)",
            "scenario_id": scenario["id"],
            "start": 9,
            "step": 1,
            "count": 3,
        },
    ).json()
    assert [p["value"] for p in preview["points"]] == [4.5, None, None]
    invalid = eng.post(f"{API}/simulator/preview", json={"address": "nada"})
    assert invalid.status_code == 400 and "address" in invalid.json()["fields"]


# Valores, cola, nodo y auditoría -------------------------------------------------------------


def test_valores_muestras_y_flujo(eng):
    device = make_device(eng)
    tag = make_tag(eng, device["id"])
    latest = eng.get(f"{API}/values/latest").json()
    assert latest["count"] == 1 and latest["results"][0]["quality"] == "no_data"
    assert eng.get(f"{API}/values/latest?quality=rara").status_code == 400
    with eng.stream("GET", f"{API}/values/stream?limit=1") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    assert text.startswith("event: values\ndata: ") and tag["code"] in text
    samples = eng.get(f"{API}/samples?tag={tag['id']}").json()
    assert samples["results"] == []
    assert eng.get(f"{API}/samples").status_code == 400


def test_cola_local_registra_cambios_de_configuracion(eng):
    make_device(eng)
    events = eng.get(f"{API}/events?type=config.changed").json()
    assert events["pending"] >= 1
    assert events["results"][0]["state"] == "pending"
    assert events["results"][0]["payload"] == {
        "entity": "device",
        "action": "created",
        "code": "SIM-01",
        "actor": "ingenieria",
    }


def test_nodo_identidad_y_renombre(eng):
    node = eng.get(f"{API}/node").json()
    assert node["start_count"] == 1 and node["installation_id"]
    renamed = eng.patch(f"{API}/node", json={"name": "Nodo Planta Norte"}).json()
    assert renamed["name"] == "Nodo Planta Norte"
    assert renamed["public_id"] == node["public_id"]


def test_auditoria_y_cola_son_inmutables(eng):
    make_device(eng)
    db = sqlite3.connect(eng.app.state.hmi.settings.db_path)
    db.execute("PRAGMA foreign_keys=ON")  # el servicio siempre abre la base así
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("UPDATE audit_log SET actor = 'otro'")
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM audit_log")
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM outbox")
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("UPDATE outbox SET payload = '{}'")
    db.execute("UPDATE outbox SET retries = 1")  # el estado y los reintentos sí cambian
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO tag (id, device_id, code, name, address, data_type, poll_interval_ms, "
            "created_at, updated_at) VALUES ('x', 'nadie', 'X', 'X', 'const', 'int', 1000, 'a', 'a')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO device (id, code, name, driver, created_at, updated_at) "
            "VALUES ('y', 'Y', 'Y', 'modbus', 'a', 'a')"
        )
