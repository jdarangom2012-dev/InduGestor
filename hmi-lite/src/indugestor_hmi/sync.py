"""Envío de la cola local al MES (Sprint 14, ADR-0009).

Protocolo:

- La cola local se guarda antes de enviar. Cada evento lleva su secuencia del nodo (el ``id``
  de la cola, creciente y sin huecos), su identificador idempotente y una huella SHA-256.
- El nodo envía por HTTPS lotes de hasta 500 eventos en orden de secuencia a
  ``POST {HMI_MES_URL}/api/v1/edge/events/batch/`` con ``Authorization: Bearer`` y el token de
  ``HMI_MES_TOKEN``. El token solo se lee de la variable de entorno: nunca se guarda ni se
  registra.
- El MES guarda cada evento una sola vez (por nodo e identificador) y responde, evento por
  evento, ``stored``, ``duplicate``, ``conflict`` o ``invalid``, más su cursor de acuse. El nodo
  marca entregado solo lo que el MES confirmó. Un corte de red durante el envío o el acuse se
  resuelve reenviando el mismo lote: el MES lo reconoce como duplicado.
- Si falla, espera de 1 a 300 s con variación aleatoria antes de reintentar.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import random
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from .store import iso

logger = logging.getLogger("indugestor_hmi.sync")

BATCH_SIZE = 500
BACKOFF_MIN_S = 1.0
BACKOFF_MAX_S = 300.0
HTTP_TIMEOUT_S = 15.0
IDLE_S = 2.0
BATCH_PATH = "/api/v1/edge/events/batch/"
URL_ENV = "HMI_MES_URL"
TOKEN_ENV = "HMI_MES_TOKEN"
DELIVERED = ("stored", "duplicate")
SCHEMA = 1


class SyncError(Exception):
    """Falla del envío. El motivo es un código corto, sin URL ni token."""


def checksum(event: dict[str, Any]) -> str:
    """Huella del contenido del evento. El MES calcula la misma con las mismas reglas."""
    canonical = json.dumps(
        {
            "idempotency_id": event["idempotency_id"],
            "type": event["type"],
            "occurred_at": event["occurred_at"],
            "payload": event["payload"],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_url(url: str) -> str | None:
    """Motivo por el que la URL del MES no sirve, o ``None``. HTTP solo en el propio equipo."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return "invalid_url"
    if parts.username or parts.password or parts.query or parts.fragment:
        return "invalid_url"
    if parts.scheme == "http":
        host = parts.hostname
        if host != "localhost":
            try:
                if not ipaddress.ip_address(host).is_loopback:
                    return "http_only_loopback"
            except ValueError:
                return "http_only_loopback"
    return None


def backoff_delay(failures: int, rng: random.Random) -> float:
    base = min(BACKOFF_MAX_S, BACKOFF_MIN_S * 2 ** max(0, failures - 1))
    return max(BACKOFF_MIN_S, min(BACKOFF_MAX_S, base * rng.uniform(0.8, 1.2)))


def http_transport(url: str, token: str, body: bytes) -> tuple[int, dict[str, Any]]:
    """Un POST JSON. Devuelve (código, cuerpo). ``SyncError`` si no hubo respuesta."""
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    context = ssl.create_default_context() if url.startswith("https") else None
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S, context=context) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read() or b"{}")
        except ValueError:
            payload = {}
        return exc.code, payload
    except (TimeoutError, urllib.error.URLError, ConnectionError, OSError) as exc:
        raise SyncError("network_error") from exc
    except ValueError as exc:
        raise SyncError("invalid_response") from exc


class SyncClient:
    def __init__(self, runtime: Any, transport: Callable[..., tuple[int, dict]] | None = None):
        self.runtime = runtime
        self.transport = transport or http_transport
        self.rng = random.Random()
        self.wake = asyncio.Event()

    @property
    def store(self):
        return self.runtime.store

    @property
    def clock(self):
        return self.runtime.clock

    def config(self) -> tuple[str | None, str | None, str | None]:
        """(url del lote, token, problema). Se lee en cada envío: no queda en memoria ni en disco."""
        base = os.environ.get(URL_ENV, "").strip()
        token = os.environ.get(TOKEN_ENV, "").strip()
        if not base:
            return None, None, "not_configured"
        problem = check_url(base)
        if problem:
            return None, None, problem
        if not token:
            return None, None, "token_missing"
        return base.rstrip("/") + BATCH_PATH, token, None

    def state(self) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM sync_state WHERE id = 1") or {}
        counts = {
            r["state"]: r["n"]
            for r in self.store.query("SELECT state, count(*) AS n FROM outbox GROUP BY state")
        }
        oldest = self.store.scalar("SELECT min(created_at) FROM outbox WHERE state = 'pending'")
        _, _, problem = self.config()
        return {
            "configured": problem is None,
            "problem": problem,
            "acked_sequence": row.get("acked_sequence", 0),
            "last_sequence": self.store.scalar("SELECT coalesce(max(id), 0) FROM outbox"),
            "pending": counts.get("pending", 0),
            "delivered": counts.get("sent", 0),
            "failed": counts.get("failed", 0),
            "oldest_pending_at": oldest,
            "last_attempt_at": row.get("last_attempt_at"),
            "last_success_at": row.get("last_success_at"),
            "last_error": row.get("last_error"),
            "consecutive_failures": row.get("consecutive_failures", 0),
            "next_attempt_at": row.get("next_attempt_at"),
        }

    def _batch(self) -> list[dict[str, Any]]:
        rows = self.store.query(
            "SELECT id, idempotency_id, type, payload, created_at FROM outbox "
            "WHERE state = 'pending' ORDER BY id LIMIT ?",
            (BATCH_SIZE,),
        )
        events = []
        for row in rows:
            event = {
                "sequence": row["id"],
                "idempotency_id": row["idempotency_id"],
                "type": row["type"],
                "occurred_at": row["created_at"],
                "payload": json.loads(row["payload"]),
            }
            event["checksum"] = checksum(event)
            events.append(event)
        return events

    def _fail(self, reason: str, sequences: list[int]) -> dict[str, Any]:
        now = self.clock.now()
        with self.store.tx() as db:
            failures = db.execute(
                "SELECT consecutive_failures FROM sync_state WHERE id = 1"
            ).fetchone()[0]
            failures += 1
            delay = backoff_delay(failures, self.rng)
            db.execute(
                "UPDATE sync_state SET last_attempt_at = ?, last_error = ?, "
                "consecutive_failures = ?, next_attempt_at = ? WHERE id = 1",
                (iso(now), reason, failures, iso(now + timedelta(seconds=delay))),
            )
            if sequences:
                db.executemany(
                    "UPDATE outbox SET retries = retries + 1, updated_at = ? WHERE id = ?",
                    [(iso(now), seq) for seq in sequences],
                )
        logger.warning("Envío al MES fallido (%s); reintento en %.0f s", reason, delay)
        return {"ok": False, "error": reason, "retry_in_s": round(delay, 1)}

    async def push_once(self) -> dict[str, Any]:
        """Envía un lote. Devuelve un resumen; nunca lanza por fallas de red o del MES."""
        url, token, problem = self.config()
        if problem:
            return {"ok": False, "error": problem, "sent": 0}
        events = await asyncio.to_thread(self._batch)
        if not events:
            return {"ok": True, "sent": 0, "delivered": 0}
        sequences = [event["sequence"] for event in events]
        body = json.dumps(
            {"schema": SCHEMA, "node_version": self.runtime.settings.version, "events": events},
            ensure_ascii=False,
        ).encode("utf-8")
        try:
            status, answer = await asyncio.to_thread(self.transport, url, token, body)
        except SyncError as exc:
            return self._fail(str(exc), sequences)
        if status in (401, 403):
            return self._fail("auth_failed", sequences)
        if status >= 500:
            return self._fail("server_error", sequences)
        if status != 200:
            return self._fail(f"rejected_{status}", sequences)
        try:
            results = {item["idempotency_id"]: item for item in answer["results"]}
            ack = int(answer["ack"])
        except (KeyError, TypeError, ValueError):
            return self._fail("invalid_response", sequences)
        return self._apply(events, results, ack)

    def _apply(self, events: list[dict], results: dict[str, dict], ack: int) -> dict[str, Any]:
        now = iso(self.clock.now())
        delivered = failed = 0
        with self.store.tx() as db:
            for event in events:
                item = results.get(event["idempotency_id"])
                if item is None:
                    continue  # el MES no lo confirmó: queda pendiente
                if item.get("status") in DELIVERED:
                    db.execute(
                        "UPDATE outbox SET state = 'sent', delivered_at = ?, updated_at = ?, "
                        "last_error = NULL WHERE id = ? AND state <> 'sent'",
                        (now, now, event["sequence"]),
                    )
                    delivered += 1
                else:
                    db.execute(
                        "UPDATE outbox SET state = 'failed', updated_at = ?, last_error = ? "
                        "WHERE id = ? AND state = 'pending'",
                        (now, str(item.get("status") or "rejected")[:40], event["sequence"]),
                    )
                    failed += 1
            db.execute(
                "UPDATE sync_state SET acked_sequence = ?, last_attempt_at = ?, "
                "last_success_at = ?, last_error = NULL, consecutive_failures = 0, "
                "next_attempt_at = NULL WHERE id = 1",
                (ack, now, now),
            )
        return {"ok": True, "sent": len(events), "delivered": delivered, "failed": failed}

    def retry_now(self, include_failed: bool) -> int:
        """Soporte: reintentar ya. ``include_failed`` devuelve a la cola los rechazados (el
        contenido no cambia: la cola es inmutable)."""
        now = iso(self.clock.now())
        reset = 0
        with self.store.tx() as db:
            if include_failed:
                reset = db.execute(
                    "UPDATE outbox SET state = 'pending', updated_at = ? WHERE state = 'failed'",
                    (now,),
                ).rowcount
            db.execute(
                "UPDATE sync_state SET next_attempt_at = NULL, consecutive_failures = 0 "
                "WHERE id = 1"
            )
        self.wake.set()
        return reset

    def _due(self) -> bool:
        row = self.store.one("SELECT next_attempt_at FROM sync_state WHERE id = 1")
        due = row and row["next_attempt_at"]
        return not due or due <= iso(self.clock.now())

    async def loop(self) -> None:
        while True:
            result: dict[str, Any] = {}
            try:
                if self._due():
                    result = await self.push_once()
            except Exception:  # pragma: no cover - el envío nunca detiene el nodo
                logger.exception("Error inesperado al enviar al MES")
            if result.get("ok") and result.get("sent") == BATCH_SIZE:
                continue  # queda más cola: siguiente lote sin esperar
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), IDLE_S)
            except TimeoutError:
                pass

    def purge(self, before) -> int:
        with self.store.tx() as db:
            return db.execute(
                "DELETE FROM outbox WHERE state = 'sent' AND delivered_at < ?", (iso(before),)
            ).rowcount
