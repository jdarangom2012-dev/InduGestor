"""Escritura segura (Sprint 14): políticas, comandos, verificación, aprobación y auditoría."""

from __future__ import annotations

import sqlite3
import uuid

import pytest
from test_api import API, audit_rows, make_device, make_tag


def runtime(client):
    return client.app.state.hmi.runtime


def settle(client) -> None:
    """Espera a que terminen los comandos en ejecución dentro del ciclo de la app."""
    client.portal.call(runtime(client).commands.wait_idle)


def advance(client, clock, seconds: float) -> None:
    client.portal.call(clock.advance, seconds)


def setup_tag(eng, behavior="accept", data_type="float", **policy):
    device = make_device(
        eng, endpoint_profile={"write_behavior": behavior} if behavior != "accept" else {}
    )
    tag = make_tag(
        eng,
        device["id"],
        "SP-101",
        address="const(value=40)",
        data_type=data_type,
        access="read_write",
        unit="°C" if data_type == "float" else None,
    )
    body = {"tag_id": tag["id"], "allowed_roles": ["operator", "supervisor"]}
    if data_type == "float":
        body |= {"min_value": 20, "max_value": 80, "tolerance": 0.01}
    body |= policy
    created = eng.post(f"{API}/write-policies", json=body)
    assert created.status_code == 201, created.text
    published = eng.post(f"{API}/write-policies/{created.json()['id']}/publish")
    assert published.status_code == 200, published.text
    return device, tag, published.json()


def command(client, tag, value, **extra):
    body = {"idempotency_id": str(uuid.uuid4()), "tag_id": tag["id"], "value": value}
    body |= {"confirm": True} | extra
    return client.post(f"{API}/commands", json=body)


# Políticas ----------------------------------------------------------------------------------


def test_politica_valida_campos_y_solo_ingenieria_la_gestiona(eng, op):
    device = make_device(eng)
    ro = make_tag(eng, device["id"], "TT-1", address="const(value=1)")
    rw = make_tag(eng, device["id"], "SP-1", address="const(value=1)", access="read_write")
    text = make_tag(
        eng, device["id"], "TX-1", address="const(value=1)", data_type="string", access="read_only"
    )
    base = {"allowed_roles": ["operator"], "min_value": 0, "max_value": 10}
    # Tag de solo lectura o de texto: no admite política.
    assert eng.post(f"{API}/write-policies", json=base | {"tag_id": ro["id"]}).status_code == 400
    assert eng.post(f"{API}/write-policies", json=base | {"tag_id": text["id"]}).status_code == 400
    # Un numérico necesita rango o lista, no ambos; el máximo no es menor que el mínimo.
    bad = eng.post(
        f"{API}/write-policies", json={"tag_id": rw["id"], "allowed_roles": ["operator"]}
    )
    assert bad.status_code == 400 and "min_value" in bad.json()["fields"]
    both = base | {"tag_id": rw["id"], "allowed_values": [1, 2]}
    assert eng.post(f"{API}/write-policies", json=both).status_code == 400
    flipped = base | {"tag_id": rw["id"], "min_value": 10, "max_value": 0}
    assert eng.post(f"{API}/write-policies", json=flipped).status_code == 400
    for field, value in (("cooldown_s", 3601), ("verify_timeout_s", 0), ("tolerance", -1)):
        response = eng.post(f"{API}/write-policies", json=base | {"tag_id": rw["id"], field: value})
        assert response.status_code == 400, field
    # Solo Ingeniería; el intento queda auditado.
    assert op.post(f"{API}/write-policies", json=base | {"tag_id": rw["id"]}).status_code == 403
    ok = eng.post(f"{API}/write-policies", json=base | {"tag_id": rw["id"], "risk": "medium"})
    assert ok.status_code == 201 and ok.json()["state"] == "draft" and ok.json()["number"] == 1
    again = eng.post(f"{API}/write-policies", json=base | {"tag_id": rw["id"]})
    assert again.status_code == 409 and again.json()["code"] == "draft_exists"


def test_politica_publicada_es_inmutable_y_versionada(eng):
    _, tag, first = setup_tag(eng)
    assert (
        eng.patch(f"{API}/write-policies/{first['id']}", json={"risk": "high"}).status_code == 409
    )
    second = eng.post(
        f"{API}/write-policies",
        json={"tag_id": tag["id"], "allowed_roles": ["supervisor"], "min_value": 0, "max_value": 5},
    ).json()
    assert second["number"] == 2
    eng.post(f"{API}/write-policies/{second['id']}/publish")
    history = eng.get(f"{API}/write-policies?tag_id={tag['id']}").json()["results"]
    assert [(p["number"], p["state"]) for p in history] == [(2, "published"), (1, "retired")]
    db = sqlite3.connect(eng.app.state.hmi.settings.db_path)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE write_policy SET max_value = '999' WHERE number = 2")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM write_policy WHERE number = 1")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM tag WHERE code = 'SP-101'")
    db.close()
    # El tag con política vigente no cambia de dirección ni de acceso ni se borra por la API.
    patch = eng.patch(f"{API}/tags/{tag['id']}", json={"row_version": 1, "access": "read_only"})
    assert patch.status_code == 409 and patch.json()["code"] == "tag_has_write_policy"
    assert eng.delete(f"{API}/tags/{tag['id']}").status_code == 409
    retired = eng.post(f"{API}/write-policies/{second['id']}/retire")
    assert retired.status_code == 200 and retired.json()["state"] == "retired"
    assert eng.get(f"{API}/writable-tags").json()["results"] == []


# Comandos -----------------------------------------------------------------------------------


def test_comando_permitido_se_escribe_y_se_verifica(eng, op):
    _, tag, policy = setup_tag(eng)
    writable = op.get(f"{API}/writable-tags").json()["results"]
    assert writable[0]["can_request"] is True and writable[0]["unit"] == "°C"
    response = command(op, tag, 55.5)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "queued"
    settle(eng)
    done = op.get(f"{API}/commands/{response.json()['id']}").json()
    assert done["status"] == "verified" and done["read_back"] == 55.5
    assert done["policy_number"] == policy["number"] and done["requested_by"] == "operador"
    actions = [row["action"] for row in audit_rows(eng, entity="command")]
    assert actions[:2] == ["command.verified", "command.requested"]
    results = eng.get(f"{API}/sync/outbox?type=command.result").json()["results"]
    assert results[0]["payload"]["status"] == "verified"


def test_fuera_de_rango_sin_permiso_y_confirmacion(eng, op, view):
    _, tag, _ = setup_tag(eng, risk="medium")
    out = command(op, tag, 81, confirm_value=81)
    assert out.status_code == 400 and "value" in out.json()["fields"]
    # Medio: confirmar escribiendo el valor de nuevo.
    wrong = command(op, tag, 30, confirm_value=31)
    assert wrong.status_code == 400 and "confirm_value" in wrong.json()["fields"]
    # Consulta nunca escribe; Ingeniería no está en esta política.
    assert command(view, tag, 30, confirm_value=30).status_code == 403
    denied = command(eng, tag, 30, confirm_value=30)
    assert denied.status_code == 403
    rows = audit_rows(eng, result="denied")
    assert any(r["reason"] == "role_engineering_not_in_policy" for r in rows)
    assert op.get(f"{API}/commands").json()["count"] == 0


def test_doble_clic_no_duplica_y_un_comando_por_tag(eng, op):
    _, tag, _ = setup_tag(eng)
    key = str(uuid.uuid4())
    body = {"idempotency_id": key, "tag_id": tag["id"], "value": 30, "confirm": True}
    first = op.post(f"{API}/commands", json=body)
    second = op.post(f"{API}/commands", json=body)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    other = op.post(f"{API}/commands", json=body | {"value": 31})
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
    settle(eng)
    assert op.get(f"{API}/commands").json()["count"] == 1
    db = sqlite3.connect(eng.app.state.hmi.settings.db_path)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE command SET status = 'queued'")  # un comando cerrado no cambia
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM command")
    db.close()


def test_espera_entre_comandos(eng, op, clock):
    _, tag, _ = setup_tag(eng, cooldown_s=30)
    assert command(op, tag, 30).status_code == 201
    settle(eng)
    blocked = command(op, tag, 31)
    assert blocked.status_code == 409 and blocked.json()["code"] == "cooldown"
    assert op.get(f"{API}/writable-tags").json()["results"][0]["cooldown_left_s"] == 30
    advance(eng, clock, 30)
    assert command(op, tag, 31).status_code == 201


def test_rechazo_del_plc_se_muestra_como_rechazo(eng, op):
    _, tag, _ = setup_tag(eng, behavior="reject")
    response = command(op, tag, 50)
    settle(eng)
    done = op.get(f"{API}/commands/{response.json()['id']}").json()
    assert done["status"] == "rejected" and done["reason"] == "simulated_interlock"


def test_valor_distinto_y_desconocido_nunca_suponen_exito(eng, op, clock):
    _, tag, _ = setup_tag(eng, behavior="drift", verify_timeout_s=2)
    response = command(op, tag, 50)
    advance(eng, clock, 3)
    settle(eng)
    done = op.get(f"{API}/commands/{response.json()['id']}").json()
    assert done["status"] == "mismatch" and done["read_back"] == 51


def test_escritura_sin_respuesta_queda_desconocida(eng, op, clock):
    _, tag, _ = setup_tag(eng, behavior="hang")
    response = command(op, tag, 50)
    advance(eng, clock, 1)
    settle(eng)
    done = op.get(f"{API}/commands/{response.json()['id']}").json()
    assert done["status"] == "unknown" and done["reason"] == "write_timeout"


def test_riesgo_alto_requiere_otra_persona_y_vence(eng, op, sup, sup2, clock):
    _, tag, _ = setup_tag(eng, risk="high")
    pending = command(sup, tag, 60, confirm_value=60).json()
    assert pending["status"] == "pending_approval" and pending["expires_at"]
    # Quien pidió no aprueba; el operador tampoco.
    same = sup.post(f"{API}/commands/{pending['id']}/approve")
    assert same.status_code == 409 and same.json()["code"] == "same_person"
    assert op.post(f"{API}/commands/{pending['id']}/approve").status_code == 403
    assert sup2.get(f"{API}/commands/{pending['id']}").json()["can_approve"] is True
    approved = sup2.post(f"{API}/commands/{pending['id']}/approve")
    assert approved.status_code == 200 and approved.json()["approved_by"] == "jefe2"
    settle(eng)
    assert sup2.get(f"{API}/commands/{pending['id']}").json()["status"] == "verified"
    # Sin aprobación en 5 minutos, vence.
    late = command(op, tag, 61, confirm_value=61).json()
    advance(eng, clock, 301)
    assert op.get(f"{API}/commands/{late['id']}").json()["status"] == "expired"
    # Quien pidió puede retirarlo mientras espera.
    third = command(op, tag, 62, confirm_value=62).json()
    cancelled = op.post(f"{API}/commands/{third['id']}/cancel", json={})
    assert cancelled.status_code == 200 and cancelled.json()["reason"] == "cancelled_by_requester"


def test_reinicio_cierra_comandos_sin_resultado(settings, clock):
    from indugestor_hmi.store import Store, iso

    store = Store(settings.db_path)
    with store.tx() as db:
        db.execute(
            "INSERT INTO write_policy (id, tag_id, tag_code, number, state, allowed_roles, "
            "min_value, max_value, risk, created_at, created_by, published_at, published_by) "
            "VALUES ('p1', 't1', 'SP', 1, 'published', '[\"operator\"]', '0', '9', 'low', "
            "'x', 'ing', 'x', 'ing')"
        )
        for n, status in enumerate(("queued", "sent")):
            db.execute(
                "INSERT INTO command (id, idempotency_id, tag_id, tag_code, policy_id, "
                "policy_number, risk, value, status, requested_by, requested_role, requested_at, "
                "correlation_id) VALUES (?, ?, ?, 'SP', 'p1', 1, 'low', '5', ?, 'op', "
                "'operator', ?, 'c')",
                (f"c{n}", str(uuid.uuid4()), f"t{n}", status, iso(clock.now())),
            )
    store.close()
    from fastapi.testclient import TestClient

    from indugestor_hmi.main import create_app

    with TestClient(create_app(settings, clock=clock)) as client:
        store = client.app.state.hmi.store
        rows = {r["id"]: (r["status"], r["reason"]) for r in store.query("SELECT * FROM command")}
    assert rows == {
        "c0": ("denied", "restart_before_send"),
        "c1": ("unknown", "restart_during_command"),
    }
