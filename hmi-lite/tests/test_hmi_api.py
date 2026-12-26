"""API de pantallas, alarmas, tendencias y canal en vivo (Sprint 13)."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

import pytest
from test_api import API, make_device, make_tag

from indugestor_hmi.store import iso


def tags(eng):
    device = make_device(eng)
    level = make_tag(eng, device["id"], "LT-101", address="const(value=50)")
    run = make_tag(eng, device["id"], "M-101", address="const(value=1)", data_type="bool")
    return level, run


def tank_layout(level, run, **extra):
    return {
        "schema": 1,
        "columns": 24,
        "rows": 18,
        "widgets": [
            {
                "id": "tanque",
                "type": "tank",
                "x": 0,
                "y": 0,
                "w": 4,
                "h": 6,
                "bindings": {"level": level["id"]},
                "props": {"label": "Tanque 1"},
            },
            {
                "id": "motor",
                "type": "motor",
                "x": 4,
                "y": 0,
                "w": 4,
                "h": 4,
                "bindings": {"running": run["id"]},
                **extra,
            },
        ],
    }


def make_screen(eng, code="TQ-01"):
    response = eng.post(f"{API}/screens", json={"code": code, "name": "Tanques"})
    assert response.status_code == 201, response.text
    return response.json()


# Pantallas -----------------------------------------------------------------------------------


def test_flujo_borrador_publicar_editar_y_rollback(eng, view):
    level, run = tags(eng)
    screen = make_screen(eng)
    assert screen["draft"]["number"] == 1 and screen["published"] is None
    sid = screen["id"]
    empty = eng.post(f"{API}/screens/{sid}/publish", json={"row_version": 1})
    assert empty.status_code == 400  # sin widgets no se publica
    saved = eng.put(
        f"{API}/screens/{sid}/draft",
        json={"row_version": 1, "layout": tank_layout(level, run)},
    )
    assert saved.status_code == 200, saved.text
    stale = eng.put(
        f"{API}/screens/{sid}/draft", json={"row_version": 1, "layout": tank_layout(level, run)}
    )
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    published = eng.post(f"{API}/screens/{sid}/publish", json={"row_version": 2}).json()
    assert published["published"]["number"] == 1 and published["draft"] is None
    # El operador ve la publicada; un borrador nuevo no la cambia.
    draft = eng.post(f"{API}/screens/{sid}/draft", json={"row_version": 3}).json()
    assert draft["draft"]["number"] == 2 and draft["draft"]["based_on"] == 1
    changed = tank_layout(level, run)
    changed["widgets"][0]["props"]["label"] = "Tanque nuevo"
    eng.put(f"{API}/screens/{sid}/draft", json={"row_version": 4, "layout": changed})
    live = view.get(f"{API}/screens/{sid}/published").json()
    assert live["version"]["layout"]["widgets"][0]["props"]["label"] == "Tanque 1"
    second = eng.post(f"{API}/screens/{sid}/publish", json={"row_version": 5}).json()
    assert second["published"]["number"] == 2
    states = {v["number"]: v["state"] for v in second["versions"]}
    assert states == {1: "retired", 2: "published"}
    # Rollback: la versión 1 se publica como copia nueva (3); la 1 sigue retirada.
    back = eng.post(f"{API}/screens/{sid}/rollback", json={"row_version": 6, "version": 1})
    assert back.status_code == 200, back.text
    body = back.json()
    assert body["published"]["number"] == 3 and body["published"]["based_on"] == 1
    assert body["published"]["layout"]["widgets"][0]["props"]["label"] == "Tanque 1"
    assert {v["number"]: v["state"] for v in body["versions"]} == {
        1: "retired",
        2: "retired",
        3: "published",
    }
    actions = [r["action"] for r in eng.get(f"{API}/audit?entity=screen").json()["results"]]
    assert {"screen.published", "screen.rolled_back", "screen.draft_saved"} <= set(actions)
    # Publicada no se borra; se retira.
    assert eng.delete(f"{API}/screens/{sid}?row_version=7").status_code == 409
    retired = eng.post(f"{API}/screens/{sid}/retire", json={"row_version": 7}).json()
    assert retired["published"] is None
    assert view.get(f"{API}/screens/{sid}/published").status_code == 409


def test_layout_invalido_no_se_guarda_y_validar_no_guarda(eng):
    level, run = tags(eng)
    screen = make_screen(eng)
    bad = tank_layout(level, run)
    bad["widgets"][1]["bindings"] = {"running": level["id"]}  # float en un enlace bool
    response = eng.put(
        f"{API}/screens/{screen['id']}/draft", json={"row_version": 1, "layout": bad}
    )
    assert response.status_code == 400
    assert "widgets.1.bindings.running" in response.json()["fields"]
    check = eng.post(f"{API}/screens/validate", json={"layout": bad}).json()
    assert check["valid"] is False and "widgets.1.bindings.running" in check["errors"]
    assert eng.get(f"{API}/screens/{screen['id']}").json()["row_version"] == 1


def test_versiones_publicadas_son_inmutables_en_la_base(eng):
    level, run = tags(eng)
    sid = make_screen(eng)["id"]
    eng.put(
        f"{API}/screens/{sid}/draft", json={"row_version": 1, "layout": tank_layout(level, run)}
    )
    eng.post(f"{API}/screens/{sid}/publish", json={"row_version": 2})
    db = sqlite3.connect(eng.app.state.hmi.settings.db_path)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE hmi_screen_version SET layout = '{}' WHERE screen_id = ?", (sid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM hmi_screen_version WHERE screen_id = ?", (sid,))
    with pytest.raises(sqlite3.IntegrityError):  # una sola publicada por pantalla
        db.execute(
            "INSERT INTO hmi_screen_version (id, screen_id, number, state, layout, created_at, "
            "created_by, published_at, published_by) VALUES ('x', ?, 9, 'published', '{}', "
            "'x', 'x', 'x', 'x')",
            (sid,),
        )
    db.close()


def test_tag_en_uso_no_se_borra_ni_cambia_de_tipo(eng):
    level, run = tags(eng)
    sid = make_screen(eng)["id"]
    eng.put(
        f"{API}/screens/{sid}/draft", json={"row_version": 1, "layout": tank_layout(level, run)}
    )
    response = eng.delete(f"{API}/tags/{run['id']}")
    assert response.status_code == 409 and response.json()["code"] == "tag_in_use"
    assert "TQ-01" in response.json()["message"]
    change = eng.patch(
        f"{API}/tags/{level['id']}",
        json={"row_version": level["row_version"], "data_type": "bool"},
    )
    assert change.status_code == 409


def test_clonar_y_permisos_de_pantallas(eng, view, sup):
    level, run = tags(eng)
    sid = make_screen(eng)["id"]
    eng.put(
        f"{API}/screens/{sid}/draft", json={"row_version": 1, "layout": tank_layout(level, run)}
    )
    clone = eng.post(f"{API}/screens/{sid}/clone", json={"code": "TQ-02", "name": "Copia"})
    assert clone.status_code == 201
    assert len(clone.json()["draft"]["layout"]["widgets"]) == 2
    for client in (view, sup):
        assert client.post(f"{API}/screens", json={"code": "X", "name": "X"}).status_code == 403
        assert client.get(f"{API}/screens/{sid}").status_code == 403
        assert (
            client.post(f"{API}/screens/{sid}/publish", json={"row_version": 2}).status_code == 403
        )
        assert client.get(f"{API}/screens").json()["count"] == 0  # solo ven publicadas
    denied = eng.get(f"{API}/audit?result=denied").json()["results"]
    assert {"role_viewer", "role_supervisor"} <= {row["reason"] for row in denied}
    assert eng.get(f"{API}/widget-types").json()["columns"] == 24
    assert view.get(f"{API}/auth/me").json()["can_acknowledge"] is False
    assert sup.get(f"{API}/auth/me").json()["can_acknowledge"] is True


# Alarmas -------------------------------------------------------------------------------------


def make_rule(eng, tag, **extra):
    body = {
        "code": "LAH-101",
        "tag_id": tag["id"],
        "kind": "high",
        "threshold": 80,
        "hysteresis": 2,
        "severity": "critical",
        "message": "Nivel muy alto en el tanque 1",
        **extra,
    }
    response = eng.post(f"{API}/alarms/rules", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_reglas_validan_tipo_de_tag(eng):
    level, run = tags(eng)
    rule = make_rule(eng, level)
    assert rule["threshold"] == "80" and rule["hysteresis"] == "2"
    wrong = eng.post(
        f"{API}/alarms/rules",
        json={
            "code": "X",
            "tag_id": run["id"],
            "kind": "high",
            "threshold": 1,
            "severity": "low",
            "message": "x",
        },
    )
    assert wrong.status_code == 400 and "kind" in wrong.json()["fields"]
    digital = make_rule(eng, run, code="MF-101", kind="digital", threshold=True, hysteresis=0)
    assert digital["threshold"] == "true"
    bad_delay = eng.post(
        f"{API}/alarms/rules",
        json={
            "code": "Y",
            "tag_id": level["id"],
            "kind": "low",
            "threshold": 1,
            "delay_s": 4000,
            "severity": "low",
            "message": "x",
        },
    )
    assert "delay_s" in bad_delay.json()["fields"]
    assert eng.delete(f"{API}/tags/{level['id']}").json()["code"] == "tag_in_use"


def test_ciclo_de_alarma_con_reconocimiento(eng, view, sup):
    level, _ = tags(eng)
    rule = make_rule(eng, level)
    alarms = eng.app.state.hmi.runtime.alarms
    alarms.evaluate(level["id"], 85.0, "good")
    active = view.get(f"{API}/alarms/active").json()
    assert active["summary"] == {"active": 1, "unacknowledged": 1, "not_evaluable": 0}
    assert active["results"][0]["state"] == "active_unack"
    # Consulta no reconoce; el comentario es obligatorio.
    assert (
        view.post(f"{API}/alarms/{rule['id']}/acknowledge", json={"comment": "visto"}).status_code
        == 403
    )
    short = sup.post(f"{API}/alarms/{rule['id']}/acknowledge", json={"comment": "ok"})
    assert short.status_code == 400
    ok = sup.post(f"{API}/alarms/{rule['id']}/acknowledge", json={"comment": "Operador avisado"})
    assert ok.status_code == 200 and ok.json()["state"] == "active_ack"
    again = sup.post(f"{API}/alarms/{rule['id']}/acknowledge", json={"comment": "Otra vez"})
    assert again.status_code == 409
    alarms.evaluate(level["id"], 70.0, "good")
    assert view.get(f"{API}/alarms/active").json()["results"] == []
    eng.app.state.hmi.store.write_batch([], [], alarms.drain())
    history = view.get(f"{API}/alarms/events").json()
    assert [e["kind"] for e in history["results"]] == ["returned", "acknowledged", "activated"]
    ack = history["results"][1]
    assert ack["actor"] == "supervisor" and ack["comment"] == "Operador avisado"
    assert ack["state_after"] == "active_ack"
    # Los eventos son inmutables.
    db = sqlite3.connect(eng.app.state.hmi.settings.db_path)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE alarm_event SET comment = 'cambiado'")
    db.close()


def test_deshabilitar_regla_activa_deja_evento(eng):
    level, _ = tags(eng)
    rule = make_rule(eng, level)
    eng.app.state.hmi.runtime.alarms.evaluate(level["id"], 99.0, "good")
    response = eng.patch(
        f"{API}/alarms/rules/{rule['id']}", json={"row_version": 1, "enabled": False}
    )
    assert response.status_code == 200, response.text
    kinds = [e["kind"] for e in eng.get(f"{API}/alarms/events").json()["results"]]
    assert kinds == ["disabled", "activated"]
    assert eng.get(f"{API}/alarms/active").json()["results"] == []


# Tendencias y canal en vivo ------------------------------------------------------------------


def test_tendencia_reduce_a_tramos_con_minimo_maximo_y_promedio(eng, clock):
    level, run = tags(eng)
    store = eng.app.state.hmi.store
    start = clock.now() - timedelta(hours=2)
    samples = []
    for n, second in enumerate(range(0, 7200, 2)):  # 3.600 muestras en dos horas
        ts = iso(start + timedelta(seconds=second))
        samples.append(
            (level["id"], "LT-101", json.dumps(second % 100), "good", None, ts, ts, 10**6 + n)
        )
    store.write_batch(samples, [])
    query = f"tags={level['id']}&from={iso(start)}&to={iso(start + timedelta(hours=2))}"
    body = eng.get(f"{API}/trends?{query}").json()
    assert body["bucket_s"] == 8  # 7.200 s / 1.000 puntos
    points = body["series"][0]["points"]
    assert len(points) <= 1000
    first = points[0]
    assert first["count"] == 4 and first["min"] == 0 and first["max"] == 6 and first["avg"] == 3
    coarse = eng.get(f"{API}/trends?{query}&resolution=600").json()
    assert coarse["bucket_s"] == 600 and len(coarse["series"][0]["points"]) == 12
    later = eng.get(
        f"{API}/trends?tags={level['id']}&from={iso(start + timedelta(seconds=61))}"
        f"&to={iso(start + timedelta(hours=1))}"
    ).json()
    assert later["series"][0]["initial"]["value"] == 60  # último valor antes del rango
    assert eng.get(f"{API}/trends?tags={run['id']}").status_code == 400  # no numérico
    nine = ",".join([level["id"]] * 9)
    assert eng.get(f"{API}/trends?tags={nine}").status_code == 400
    week = f"from={iso(start - timedelta(days=8))}&to={iso(start)}"
    assert eng.get(f"{API}/trends?tags={level['id']}&{week}").status_code == 400


def test_canal_en_vivo_envia_valores_y_alarmas(eng, view):
    level, run = tags(eng)
    make_rule(eng, level)
    eng.app.state.hmi.runtime.alarms.evaluate(level["id"], 90.0, "good")
    with view.stream("GET", f"{API}/live?tags={level['id']},{run['id']}&limit=1") as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    assert text.startswith("retry: 3000")
    blocks = [b for b in text.split("\n\n") if b.startswith(("id:", "event:"))]
    values = json.loads(blocks[0].split("data: ", 1)[1])
    assert {v["tag_id"] for v in values} <= {level["id"], run["id"]}
    alarms = json.loads(blocks[1].split("data: ", 1)[1])
    assert alarms["summary"]["active"] == 1
    assert alarms["results"][0]["rule_code"] == "LAH-101"
    too_many = ",".join(f"t{i}" for i in range(501))
    assert view.get(f"{API}/live?tags={too_many}").status_code == 400


def test_seed_publica_la_pantalla_demo_y_sus_reglas(settings, clock):
    from indugestor_hmi.seed import seed_demo, seed_hmi
    from indugestor_hmi.store import Store

    store = Store(settings.db_path)
    seed_demo(store, settings, clock.now())
    assert "publicada" in seed_hmi(store, settings, clock.now())
    assert "ya existe" in seed_hmi(store, settings, clock.now())
    assert store.scalar("SELECT count(*) FROM alarm_rule") == 4
    state = store.scalar(
        "SELECT v.state FROM hmi_screen_version v JOIN hmi_screen s ON s.id = v.screen_id "
        "WHERE s.code = 'PLANTA-01'"
    )
    assert state == "published"
    store.close()


def test_estado_de_alarma_sobrevive_al_reinicio_y_purga_de_90_dias(settings, clock):
    from indugestor_hmi.runtime import Runtime
    from indugestor_hmi.store import Store

    store = Store(settings.db_path)
    stamp = iso(clock.now())
    with store.tx() as db:
        db.execute(
            "INSERT INTO device (id, code, name, driver, endpoint_profile, enabled, created_at, "
            "updated_at) VALUES ('d', 'D', 'D', 'simulator', '{}', 1, ?, ?)",
            (stamp, stamp),
        )
        db.execute(
            "INSERT INTO tag (id, device_id, code, name, address, data_type, poll_interval_ms, "
            "created_at, updated_at) VALUES ('t', 'd', 'T', 'T', 'const(value=1)', 'float', 1000, "
            "?, ?)",
            (stamp, stamp),
        )
        db.execute(
            "INSERT INTO alarm_rule (id, code, tag_id, kind, threshold, severity, message, "
            "created_at, updated_at) VALUES ('r', 'R', 't', 'high', '5', 'low', 'm', ?, ?)",
            (stamp, stamp),
        )
    old = iso(clock.now() - timedelta(days=91))
    store.write_batch(
        [],
        [],
        [
            ("r", "R", "T", "activated", "active_unack", "low", "m", "9", None, None, old),
            ("r", "R", "T", "acknowledged", "active_ack", "low", "m", "9", "a", "visto", stamp),
        ],
    )
    runtime = Runtime(settings, store, clock)
    runtime.reload()
    assert runtime.alarms.states["r"].state == "active_ack"
    assert store.purge_alarm_events(clock.now() - timedelta(days=90)) == 1
    store.close()
