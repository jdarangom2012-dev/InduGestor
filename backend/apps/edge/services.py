"""Recepción idempotente de eventos edge, tokens de nodo y resolución de conflictos (Sprint 14).

Protocolo (ADR-0009):

- El nodo envía lotes de hasta 500 eventos en orden de secuencia. Cada evento trae su secuencia,
  su identificador idempotente y su huella SHA-256, que aquí se recalcula con las mismas reglas.
- Cada evento se guarda una sola vez por nodo e identificador. Repetido con la misma huella es un
  duplicado (el acuse se perdió); con otra huella, o con una secuencia ya usada por otro evento,
  es un conflicto que queda abierto para una persona.
- El acuse es la secuencia más alta recibida sin huecos. El nodo marca entregado solo lo que el
  MES confirmó evento por evento.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.assets.models import EdgeNodeDefinition, NodeStatus
from apps.audit.models import AuditEvent
from apps.audit.services import record

from .models import (
    ConflictKind,
    ConflictStatus,
    EdgeConflict,
    EdgeEvent,
    EdgeNodeToken,
    EdgeSyncCursor,
)

TOKEN_PREFIX = "igt_"
MAX_BATCH = 500
RETENTION_DAYS = 90


def checksum(event: dict[str, Any]) -> str:
    """La misma huella que calcula el nodo (``indugestor_hmi.sync.checksum``)."""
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


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# Tokens -------------------------------------------------------------------------------------


def issue_token(request: HttpRequest, node: EdgeNodeDefinition) -> tuple[EdgeNodeToken, str]:
    """Genera un token nuevo y revoca el anterior. El texto se devuelve una sola vez."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = timezone.now()
    with transaction.atomic():
        EdgeNodeDefinition.objects.select_for_update().get(pk=node.pk)
        previous = EdgeNodeToken.objects.filter(node=node, revoked_at__isnull=True).first()
        if previous is not None:
            previous.revoked_at = now
            previous.revoked_by = request.user
            previous.save(update_fields=["revoked_at", "revoked_by"])
        created = EdgeNodeToken.objects.create(
            node=node,
            plant_id=node.plant_id,
            token_hash=hash_token(token),
            prefix=token[:12],
            created_by=request.user,
        )
        record(
            request,
            AuditEvent.Action.EDGE_TOKEN_ISSUED,
            actor=request.user,
            entity_type="edge_node",
            entity_id=str(node.pk),
            company_id=node.plant.company_id,
            plant_id=node.plant_id,
            prefix=created.prefix,
            rotated=previous is not None,
        )
    return created, token


def revoke_token(request: HttpRequest, node: EdgeNodeDefinition) -> EdgeNodeToken | None:
    with transaction.atomic():
        current = (
            EdgeNodeToken.objects.select_for_update()
            .filter(node=node, revoked_at__isnull=True)
            .first()
        )
        if current is None:
            return None
        current.revoked_at = timezone.now()
        current.revoked_by = request.user
        current.save(update_fields=["revoked_at", "revoked_by"])
        record(
            request,
            AuditEvent.Action.EDGE_TOKEN_REVOKED,
            actor=request.user,
            entity_type="edge_node",
            entity_id=str(node.pk),
            company_id=node.plant.company_id,
            plant_id=node.plant_id,
            prefix=current.prefix,
        )
    return current


def authenticate(request: HttpRequest) -> EdgeNodeToken | None:
    """Token del encabezado ``Authorization: Bearer``. ``None`` si falta, no existe, está
    revocado o el nodo está retirado o suspendido; ese rechazo queda auditado sin el token."""
    header = request.META.get("HTTP_AUTHORIZATION", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    found = None
    if scheme == "Bearer" and value.startswith(TOKEN_PREFIX) and len(value) <= 128:
        found = (
            EdgeNodeToken.objects.select_related("node", "node__plant")
            .filter(token_hash=hash_token(value), revoked_at__isnull=True)
            .first()
        )
        if found is not None and found.node.lifecycle_status in (
            NodeStatus.RETIRED,
            NodeStatus.SUSPENDED,
        ):
            found = None
    if found is None:
        record(
            request,
            AuditEvent.Action.EDGE_AUTH_FAILED,
            entity_type="edge_node",
            outcome=AuditEvent.Outcome.DENIED,
            reason_code="invalid_token" if header else "missing_token",
        )
    return found


# Recepción ----------------------------------------------------------------------------------


def _advance(cursor: EdgeSyncCursor) -> None:
    """Mueve el acuse por la secuencia contigua más alta guardada."""
    following = EdgeEvent.objects.filter(
        node_id=cursor.node_id, sequence__gt=cursor.acked_sequence
    ).order_by("sequence")
    expected = cursor.acked_sequence + 1
    for sequence in following.values_list("sequence", flat=True).iterator(chunk_size=1000):
        if sequence != expected:
            break
        expected += 1
    cursor.acked_sequence = expected - 1


def _conflict(token: EdgeNodeToken, event: dict[str, Any], kind: str, existing: EdgeEvent) -> None:
    EdgeConflict.objects.get_or_create(
        node_id=token.node_id,
        idempotency_id=event["idempotency_id"],
        checksum=event["checksum"],
        defaults={
            "plant_id": token.plant_id,
            "kind": kind,
            "sequence": event["sequence"],
            "type": event["type"],
            "payload": event["payload"],
            "occurred_at": event["occurred_dt"],
            "existing_event": existing,
        },
    )


def ingest(token: EdgeNodeToken, events: list[dict[str, Any]], node_version: str) -> dict:
    """Guarda el lote. ``events`` ya viene validado en forma (ver la vista)."""
    now = timezone.now()
    results: list[dict[str, str]] = []
    with transaction.atomic():
        cursor, _ = EdgeSyncCursor.objects.select_for_update().get_or_create(
            node_id=token.node_id, defaults={"plant_id": token.plant_id}
        )
        stored = duplicates = 0
        for event in events:
            key = event["idempotency_id"]
            if checksum(event) != event["checksum"]:
                results.append({"idempotency_id": key, "status": "invalid"})
                continue
            existing = EdgeEvent.objects.filter(node_id=token.node_id, idempotency_id=key).first()
            if existing is not None:
                if existing.checksum == event["checksum"]:
                    duplicates += 1
                    results.append({"idempotency_id": key, "status": "duplicate"})
                else:
                    _conflict(token, event, ConflictKind.CHECKSUM, existing)
                    results.append({"idempotency_id": key, "status": "conflict"})
                continue
            owner = EdgeEvent.objects.filter(
                node_id=token.node_id, sequence=event["sequence"]
            ).first()
            if owner is not None:
                _conflict(token, event, ConflictKind.SEQUENCE, owner)
                results.append({"idempotency_id": key, "status": "conflict"})
                continue
            try:
                with transaction.atomic():
                    EdgeEvent.objects.create(
                        node_id=token.node_id,
                        plant_id=token.plant_id,
                        sequence=event["sequence"],
                        idempotency_id=key,
                        type=event["type"],
                        payload=event["payload"],
                        checksum=event["checksum"],
                        occurred_at=event["occurred_dt"],
                    )
            except IntegrityError:
                # Otro lote del mismo nodo lo guardó al mismo tiempo: es un duplicado.
                duplicates += 1
                results.append({"idempotency_id": key, "status": "duplicate"})
                continue
            stored += 1
            cursor.max_sequence = max(cursor.max_sequence, event["sequence"])
            results.append({"idempotency_id": key, "status": "stored"})
        _advance(cursor)
        cursor.max_sequence = max(cursor.max_sequence, cursor.acked_sequence)
        cursor.events_received += stored
        cursor.duplicates_received += duplicates
        cursor.batches_received += 1
        cursor.last_batch_at = now
        cursor.node_version = node_version[:40]
        cursor.save()
        EdgeNodeToken.objects.filter(pk=token.pk).update(last_used_at=now)
    return {"ack": cursor.acked_sequence, "results": results}


# Conflictos ---------------------------------------------------------------------------------


def resolve_conflict(
    request: HttpRequest, conflict: EdgeConflict, decision: str, reason: str
) -> EdgeConflict:
    """Acepta (la versión recibida queda como válida, junto al evento guardado) o descarta."""
    with transaction.atomic():
        locked = EdgeConflict.objects.select_for_update().get(pk=conflict.pk)
        if locked.status != ConflictStatus.OPEN:
            raise ValueError("already_resolved")
        locked.status = (
            ConflictStatus.ACCEPTED if decision == "accept" else ConflictStatus.DISCARDED
        )
        locked.reason = reason
        locked.resolved_at = timezone.now()
        locked.resolved_by = request.user
        locked.save(update_fields=["status", "reason", "resolved_at", "resolved_by"])
        record(
            request,
            AuditEvent.Action.EDGE_CONFLICT_RESOLVED,
            actor=request.user,
            entity_type="edge_conflict",
            entity_id=str(locked.pk),
            plant_id=locked.plant_id,
            changes={"status": {"before": "open", "after": locked.status}},
            decision=decision,
            reason=reason,
        )
    return locked


# Retención ----------------------------------------------------------------------------------


def purge(now: datetime | None = None, days: int = RETENTION_DAYS) -> dict[str, int]:
    """Borra eventos y conflictos resueltos con más de ``days`` días. Los abiertos se quedan."""
    before = (now or timezone.now()) - timedelta(days=days)
    with transaction.atomic():
        conflicts, _ = EdgeConflict.objects.filter(
            status__in=[ConflictStatus.ACCEPTED, ConflictStatus.DISCARDED],
            resolved_at__lt=before,
        ).delete()
        # Un evento con conflicto abierto se conserva para poder compararlo.
        keep = EdgeConflict.objects.filter(
            status=ConflictStatus.OPEN, existing_event__isnull=False
        ).values("existing_event_id")
        events, _ = EdgeEvent.objects.filter(received_at__lt=before).exclude(pk__in=keep).delete()
        if events or conflicts:
            record(
                None,
                AuditEvent.Action.EDGE_EVENTS_PURGED,
                entity_type="edge_event",
                events=events,
                conflicts=conflicts,
                days=days,
            )
    return {"events": events, "conflicts": conflicts}
