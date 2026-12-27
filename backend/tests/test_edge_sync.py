"""Sincronización edge (Sprint 14): tokens de nodo, recepción idempotente, acuses y conflictos.

Datos ficticios. Los nodos se simulan con el cliente HTTP de pruebas: nadie se conecta a un PLC.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.edge.management.commands.seed_edge_roles import seed_edge_roles
from apps.edge.models import EdgeConflict, EdgeEvent, EdgeNodeToken, EdgeSyncCursor
from apps.edge.services import checksum, purge

from .assets_support import node as make_node
from .conftest import client_for, make_user

API = "/api/v1/edge"

# Vector compartido con hmi-lite/tests/test_sync.py: el nodo y el MES calculan la misma huella.
VECTOR = {
    "idempotency_id": "7a1c2f0e-3b4d-4e5f-8a9b-0c1d2e3f4a5b",
    "type": "alarm.event",
    "occurred_at": "2027-06-08T12:00:00.000000Z",
    "payload": {"rule_code": "LT-ALTO", "value": 85.5, "texto": "Nivel álto", "ok": True},
}
VECTOR_SHA256 = "6255b94f539a627ef9c87ce064a0f3f71a005ac85374d7ad26fcdc671e394458"


@pytest.fixture
def env(org: dict[str, Any]) -> dict[str, Any]:
    seed_edge_roles()
    a, p1, p2 = org["a"], org["plant_a1"], org["plant_a2"]
    users = {
        "adm": make_user("e.adm", "Administrador de planta", access=((a, p1),)),
        "sup": make_user("e.sup", "Supervisor", access=((a, p1),)),
        "adm2": make_user("e.adm2", "Administrador de planta", access=((a, p2),)),
        "nobody": make_user("e.nadie"),
    }
    nodes = {"n1": make_node(p1, "EDGE-1"), "n2": make_node(p2, "EDGE-2")}
    return {**org, **{k: client_for(u) for k, u in users.items()}, "users": users, **nodes}


def issue(client: APIClient, node: Any) -> str:
    response = client.post(f"{API}/nodes/{node.pk}/token/", format="json")
    assert response.status_code == 201, response.content
    return str(response.json()["token"])


def event(sequence: int, **extra: Any) -> dict[str, Any]:
    item = {
        "sequence": sequence,
        "idempotency_id": str(uuid.uuid4()),
        "type": "device.health_changed",
        "occurred_at": "2027-06-08T12:00:00.000000Z",
        "payload": {"device": "PLC-1", "state": "connected", "n": sequence, "v": 1.5},
        **extra,
    }
    item["checksum"] = checksum(item)
    return item


def send(token: str, events: list[dict[str, Any]]) -> Any:
    return APIClient().post(
        f"{API}/events/batch/",
        {"schema": 1, "node_version": "0.4.0", "events": events},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )


def test_huella_igual_a_la_del_nodo() -> None:
    assert checksum(VECTOR) == checksum(dict(VECTOR))
    assert len(checksum(VECTOR)) == 64
    # El valor exacto se comprueba en las dos suites con el mismo vector.
    assert checksum(VECTOR) == VECTOR_SHA256


def test_token_se_muestra_una_vez_y_solo_con_permiso(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    assert token.startswith("igt_")
    stored = EdgeNodeToken.objects.get(node=env["n1"])
    assert stored.token_hash != token and token not in stored.prefix + stored.token_hash
    listing = env["sup"].get(f"{API}/sync/").json()["results"]
    assert [n["code"] for n in listing] == ["EDGE-1"]  # solo su planta
    assert listing[0]["token"]["prefix"] == token[:12] and "token" not in listing[0]["token"]
    # Supervisor consulta pero no genera tokens: 403 auditado; otra planta: 404.
    assert env["sup"].post(f"{API}/nodes/{env['n1'].pk}/token/").status_code == 403
    assert AuditEvent.objects.filter(action="edge.denied", outcome="denied").exists()
    assert env["adm2"].post(f"{API}/nodes/{env['n1'].pk}/token/").status_code == 404
    assert env["nobody"].get(f"{API}/sync/").status_code == 403
    # Rotar revoca el anterior.
    second = issue(env["adm"], env["n1"])
    assert send(token, [event(1)]).status_code == 401
    assert send(second, [event(1)]).status_code == 200
    audit = AuditEvent.objects.filter(action="edge.token_issued").first()
    assert audit is not None and token not in str(audit.details)


def test_sin_token_o_revocado_responde_401(env: dict[str, Any]) -> None:
    assert send("", [event(1)]).status_code == 401
    assert send("igt_falso", [event(1)]).status_code == 401
    token = issue(env["adm"], env["n1"])
    assert env["adm"].post(f"{API}/nodes/{env['n1'].pk}/token/revoke/").status_code == 204
    assert send(token, [event(1)]).status_code == 401
    assert AuditEvent.objects.filter(action="edge.auth_failed").count() == 3


def test_recibe_una_vez_duplicado_y_acuse_contiguo(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    first = [event(1), event(2), event(4)]
    response = send(token, first)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ack"] == 2  # falta la 3
    assert [r["status"] for r in body["results"]] == ["stored"] * 3
    # El acuse se perdió: el nodo reenvía y el MES responde duplicado sin guardar otra vez.
    again = send(token, first).json()
    assert [r["status"] for r in again["results"]] == ["duplicate"] * 3
    assert EdgeEvent.objects.filter(node=env["n1"]).count() == 3
    assert send(token, [event(3)]).json()["ack"] == 4
    cursor = EdgeSyncCursor.objects.get(node=env["n1"])
    assert (cursor.events_received, cursor.duplicates_received, cursor.max_sequence) == (4, 3, 4)
    ack = APIClient().get(f"{API}/ack/", HTTP_AUTHORIZATION=f"Bearer {token}").json()
    assert ack["ack"] == 4 and ack["node"] == str(env["n1"].installation_key)


def test_huella_alterada_orden_y_tamano(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    tampered = event(1)
    tampered["payload"]["state"] = "cambiado"
    assert send(token, [tampered]).json()["results"][0]["status"] == "invalid"
    assert not EdgeEvent.objects.exists()
    assert send(token, [event(2), event(1)]).status_code == 400
    assert send(token, [event(n) for n in range(1, 502)]).status_code == 400
    bad = event(1, type="NoValido")
    assert send(token, [bad]).status_code == 400
    extra = {**event(1), "ip": "10.0.0.1"}  # campos desconocidos no entran
    assert send(token, [extra]).status_code == 400


def test_conflictos_se_resuelven_a_mano(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    original = event(1)
    send(token, [original])
    # Mismo identificador con otro contenido, y una secuencia reutilizada por otro evento.
    changed = {**original, "payload": {"device": "PLC-1", "state": "otro"}}
    changed["checksum"] = checksum(changed)
    reused = event(1)
    results = send(token, [changed]).json()["results"] + send(token, [reused]).json()["results"]
    assert [r["status"] for r in results] == ["conflict", "conflict"]
    send(token, [changed])  # reenviar el mismo conflicto no lo duplica
    conflicts = env["sup"].get(f"{API}/conflicts/?status=open").json()
    assert conflicts["count"] == 2
    kinds = {c["kind"] for c in conflicts["results"]}
    assert kinds == {"checksum_mismatch", "sequence_reused"}
    target = conflicts["results"][0]
    assert target["existing"]["sequence"] == 1
    url = f"{API}/conflicts/{target['id']}/resolve/"
    assert (
        env["sup"]
        .post(url, {"decision": "accept", "reason": "Revisado"}, format="json")
        .status_code
        == 403
    )
    assert (
        env["adm"].post(url, {"decision": "accept", "reason": "ok"}, format="json").status_code
        == 400
    )
    done = env["adm"].post(
        url, {"decision": "discard", "reason": "Nodo reinstalado"}, format="json"
    )
    assert done.status_code == 200 and done.json()["status"] == "discarded"
    assert (
        env["adm"]
        .post(url, {"decision": "accept", "reason": "Otra vez"}, format="json")
        .status_code
        == 409
    )
    sync = env["adm"].get(f"{API}/sync/").json()["results"][0]
    assert sync["open_conflicts"] == 1 and sync["acked_sequence"] == 1
    assert AuditEvent.objects.filter(action="edge.conflict_resolved").count() == 1


def test_integridad_en_postgresql(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    send(token, [event(1)])
    stored = EdgeEvent.objects.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        EdgeEvent.objects.filter(pk=stored.pk).update(type="otro.tipo")
    with pytest.raises(IntegrityError), transaction.atomic():
        EdgeEvent.objects.create(
            node=env["n1"],
            plant=env["plant_a2"],  # no es la planta del nodo
            sequence=9,
            idempotency_id=uuid.uuid4(),
            type="a.b",
            payload={},
            checksum="0" * 64,
            occurred_at=timezone.now(),
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        EdgeSyncCursor.objects.filter(node=env["n1"]).update(acked_sequence=0)
    active = EdgeNodeToken.objects.get(node=env["n1"], revoked_at__isnull=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        EdgeNodeToken.objects.filter(pk=active.pk).update(token_hash="1" * 64)
    with pytest.raises(IntegrityError), transaction.atomic():
        EdgeNodeToken.objects.create(
            node=env["n1"], plant=env["plant_a1"], token_hash="2" * 64, prefix="igt_x"
        )  # un solo token activo por nodo


def test_retencion_de_90_dias(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    original = event(1)
    send(token, [original, event(2)])
    changed = {**original, "payload": {"otro": 1}}
    changed["checksum"] = checksum(changed)
    send(token, [changed])
    later = timezone.now() + timedelta(days=91)
    result = purge(now=later)
    # El evento 1 tiene un conflicto abierto: se conserva para compararlo.
    assert result == {"events": 1, "conflicts": 0}
    assert list(EdgeEvent.objects.values_list("sequence", flat=True)) == [1]
    conflict = EdgeConflict.objects.get()
    env["adm"].post(
        f"{API}/conflicts/{conflict.pk}/resolve/",
        {"decision": "accept", "reason": "Válido"},
        format="json",
    )
    assert purge(now=later + timedelta(days=91)) == {"events": 1, "conflicts": 1}


def test_eventos_y_conflictos_solo_del_alcance(env: dict[str, Any]) -> None:
    token = issue(env["adm"], env["n1"])
    send(token, [event(1), event(2)])
    plant = env["n1"].plant_id
    assert env["sup"].get(f"{API}/events/?plant={plant}").json()["count"] == 2
    # Otra planta: no ve los eventos aunque filtre por la planta del nodo.
    assert env["adm2"].get(f"{API}/events/").json()["count"] == 0
    assert env["adm2"].get(f"{API}/events/?plant={plant}").json()["count"] == 0
    assert env["adm2"].get(f"{API}/conflicts/?plant={plant}").json()["count"] == 0
    assert env["sup"].get(f"{API}/events/?plant=no-uuid").status_code == 400
