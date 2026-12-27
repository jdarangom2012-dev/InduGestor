"""Envío de la cola local al MES (Sprint 14): orden, idempotencia, cortes de red y reinicio."""

from __future__ import annotations

import asyncio
import json
import random

import pytest

from indugestor_hmi import sync
from indugestor_hmi.runtime import Runtime
from indugestor_hmi.store import Store
from indugestor_hmi.sync import SyncClient, SyncError, backoff_delay, check_url, checksum

TOKEN = "token-de-prueba-" + "x" * 8


class FakeMes:
    """MES simulado con las mismas reglas que el endpoint real: único por identificador,
    conflicto si la huella cambia, acuse con la secuencia más alta sin huecos."""

    def __init__(self) -> None:
        self.events: dict[str, dict] = {}
        self.conflicts: list[dict] = []
        self.ack = 0
        self.calls = 0
        self.fail_next: str | None = None  # "network", "lose_ack", "500", "401"
        self.seen_tokens: set[str] = set()

    def __call__(self, url: str, token: str, body: bytes):
        self.calls += 1
        self.seen_tokens.add(token)
        mode, self.fail_next = self.fail_next, None
        if mode == "network":
            raise SyncError("network_error")
        if mode == "500":
            return 500, {}
        if mode == "401":
            return 401, {"code": "not_authenticated"}
        data = json.loads(body)
        results = []
        for event in data["events"]:
            if checksum(event) != event["checksum"]:
                results.append({"idempotency_id": event["idempotency_id"], "status": "invalid"})
                continue
            known = self.events.get(event["idempotency_id"])
            if known is None:
                self.events[event["idempotency_id"]] = event
                status = "stored"
            elif known["checksum"] == event["checksum"]:
                status = "duplicate"
            else:
                self.conflicts.append(event)
                status = "conflict"
            results.append({"idempotency_id": event["idempotency_id"], "status": status})
        sequences = {e["sequence"] for e in self.events.values()}
        while self.ack + 1 in sequences:
            self.ack += 1
        if mode == "lose_ack":
            raise SyncError("network_error")  # el MES guardó, pero la respuesta se perdió
        return 200, {"ack": self.ack, "results": results}


@pytest.fixture
def node(settings, clock, monkeypatch):
    monkeypatch.setenv(sync.URL_ENV, "https://mes.example.test")
    monkeypatch.setenv(sync.TOKEN_ENV, TOKEN)
    store = Store(settings.db_path)
    runtime = Runtime(settings, store, clock)
    mes = FakeMes()
    runtime.sync = SyncClient(runtime, transport=mes)
    runtime.sync.rng = random.Random(1)
    yield runtime, mes
    store.close()


def add_events(runtime, count: int) -> None:
    with runtime.store.tx() as db:
        for n in range(count):
            runtime.store.add_event(
                db, "device.health_changed", {"device": "PLC", "n": n}, runtime.clock.now()
            )


def states(runtime) -> list[str]:
    return [r["state"] for r in runtime.store.query("SELECT state FROM outbox ORDER BY id")]


def test_huella_igual_a_la_del_mes():
    # Mismo vector que backend/tests/test_edge_sync.py: el nodo y el MES calculan la misma huella.
    vector = {
        "idempotency_id": "7a1c2f0e-3b4d-4e5f-8a9b-0c1d2e3f4a5b",
        "type": "alarm.event",
        "occurred_at": "2027-06-08T12:00:00.000000Z",
        "payload": {"rule_code": "LT-ALTO", "value": 85.5, "texto": "Nivel álto", "ok": True},
    }
    assert checksum(vector) == "6255b94f539a627ef9c87ce064a0f3f71a005ac85374d7ad26fcdc671e394458"


def test_url_y_reintentos():
    assert check_url("https://mes.example.test") is None
    assert check_url("http://127.0.0.1:8000") is None
    assert check_url("http://mes.example.test") == "http_only_loopback"
    assert check_url("https://user:clave@mes.example.test") == "invalid_url"
    assert check_url("ftp://mes") == "invalid_url"
    rng = random.Random(0)
    delays = [backoff_delay(n, rng) for n in range(1, 12)]
    assert 0.8 <= delays[0] <= 1.2 and delays[-1] <= 300 and max(delays) >= 240


def test_envio_en_orden_y_exactamente_una_vez(node):
    runtime, mes = node
    add_events(runtime, 3)
    result = asyncio.run(runtime.sync.push_once())
    assert result == {"ok": True, "sent": 3, "delivered": 3, "failed": 0}
    assert states(runtime) == ["sent"] * 3
    assert [e["sequence"] for e in mes.events.values()] == [1, 2, 3]
    assert runtime.sync.state()["acked_sequence"] == 3
    assert mes.seen_tokens == {TOKEN}
    # Nada pendiente: no se reenvía.
    assert asyncio.run(runtime.sync.push_once())["sent"] == 0
    assert mes.calls == 1


def test_corte_de_red_en_el_envio_y_en_el_acuse(node):
    runtime, mes = node
    add_events(runtime, 2)
    mes.fail_next = "network"
    failed = asyncio.run(runtime.sync.push_once())
    assert failed["ok"] is False and failed["error"] == "network_error"
    state = runtime.sync.state()
    assert state["pending"] == 2 and state["consecutive_failures"] == 1 and state["next_attempt_at"]
    # El MES guarda, pero el acuse se pierde: el nodo reenvía y el MES responde duplicado.
    mes.fail_next = "lose_ack"
    asyncio.run(runtime.sync.push_once())
    assert len(mes.events) == 2 and states(runtime) == ["pending", "pending"]
    ok = asyncio.run(runtime.sync.push_once())
    assert ok["delivered"] == 2 and len(mes.events) == 2
    assert states(runtime) == ["sent", "sent"]
    retries = [r["retries"] for r in runtime.store.query("SELECT retries FROM outbox")]
    assert retries == [2, 2]
    assert runtime.sync.state()["consecutive_failures"] == 0


def test_errores_del_mes_esperan_y_no_marcan_entregado(node):
    runtime, mes = node
    add_events(runtime, 1)
    mes.fail_next = "500"
    assert asyncio.run(runtime.sync.push_once())["error"] == "server_error"
    mes.fail_next = "401"
    assert asyncio.run(runtime.sync.push_once())["error"] == "auth_failed"
    assert runtime.sync.state()["consecutive_failures"] == 2
    assert not runtime.sync._due()  # respeta la espera
    runtime.sync.retry_now(include_failed=False)
    assert runtime.sync._due()
    assert asyncio.run(runtime.sync.push_once())["delivered"] == 1


def test_lotes_de_500_y_conflicto(node):
    runtime, mes = node
    add_events(runtime, 501)
    first = asyncio.run(runtime.sync.push_once())
    assert first["sent"] == 500
    second = asyncio.run(runtime.sync.push_once())
    assert second["sent"] == 1 and len(mes.events) == 501 and mes.ack == 501
    # Un nodo reinstalado que reusa un identificador con otro contenido es un conflicto:
    # queda «fallido» en el nodo y se resuelve a mano en el MES.
    known = next(iter(mes.events.values()))
    with runtime.store.tx() as db:
        db.execute(
            "INSERT INTO outbox (idempotency_id, type, payload, created_at, updated_at) "
            "VALUES (?, 'device.health_changed', '{\"otro\": 1}', 'x', 'x')",
            (known["idempotency_id"] + "-x",),
        )
    mes.events[known["idempotency_id"] + "-x"] = {**known, "checksum": "0" * 64}
    result = asyncio.run(runtime.sync.push_once())
    assert result["failed"] == 1 and mes.conflicts
    assert runtime.sync.state()["failed"] == 1
    # Soporte reintenta sin editar el contenido: vuelve a la cola tal cual.
    assert runtime.sync.retry_now(include_failed=True) == 1


def test_sin_configuracion_no_envia(node, monkeypatch):
    runtime, mes = node
    monkeypatch.delenv(sync.TOKEN_ENV)
    add_events(runtime, 1)
    assert asyncio.run(runtime.sync.push_once())["error"] == "token_missing"
    assert runtime.sync.state()["configured"] is False and mes.calls == 0


def test_reinicio_con_cola_pendiente(settings, clock, monkeypatch):
    monkeypatch.setenv(sync.URL_ENV, "https://mes.example.test")
    monkeypatch.setenv(sync.TOKEN_ENV, TOKEN)
    store = Store(settings.db_path)
    runtime = Runtime(settings, store, clock)
    add_events(runtime, 4)
    store.close()  # «se apaga» el nodo con 4 eventos pendientes
    store = Store(settings.db_path)
    runtime = Runtime(settings, store, clock)
    mes = FakeMes()
    runtime.sync = SyncClient(runtime, transport=mes)
    assert runtime.sync.state()["pending"] == 4
    asyncio.run(runtime.sync.push_once())
    assert len(mes.events) == 4 and runtime.sync.state()["pending"] == 0
    store.close()


def test_entregados_se_purgan_y_no_vuelven_a_la_cola(node):
    import sqlite3
    from datetime import timedelta

    runtime, _ = node
    add_events(runtime, 2)
    asyncio.run(runtime.sync.push_once())
    add_events(runtime, 1)
    with pytest.raises(sqlite3.IntegrityError), runtime.store.tx() as db:
        db.execute("UPDATE outbox SET state = 'pending' WHERE state = 'sent'")
    with pytest.raises(sqlite3.IntegrityError), runtime.store.tx() as db:
        db.execute("DELETE FROM outbox WHERE state = 'pending'")
    purged = runtime.sync.purge(runtime.clock.now() + timedelta(days=1))
    assert purged == 2 and states(runtime) == ["pending"]
