"""Estado de las fuentes de un tablero (Sprint 16, decisión 3).

- Un nodo edge instalado y con token vigente que no envía hace más de 5 minutos está
  **desconectado** (también si nunca envió).
- Una integración activa con dead-letter abierto está **degradada**.
- El tablero informa «al corte de» (``as_of``) y el intervalo de refresco; el navegador marca
  **obsoleto** lo que tiene más del doble de ese intervalo sin actualizarse.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from django.db.models import Count, Q
from django.utils import timezone

from apps.assets.models import EdgeNodeDefinition, NodeStatus
from apps.edge.models import EdgeNodeToken, EdgeSyncCursor
from apps.integrations.models import IntegrationDefinition

EDGE_OFFLINE_AFTER = timedelta(minutes=5)
REFRESH_SECONDS = 60
STALE_AFTER_SECONDS = 2 * REFRESH_SECONDS


def edge_nodes(plant_ids: list[Any], now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or timezone.now()
    with_token = EdgeNodeToken.objects.filter(revoked_at__isnull=True).values("node_id")
    nodes = (
        EdgeNodeDefinition.objects.filter(
            plant_id__in=plant_ids, lifecycle_status=NodeStatus.INSTALLED, pk__in=with_token
        )
        .select_related("plant")
        .order_by("plant__code", "code")
    )
    cursors = {c.node_id: c for c in EdgeSyncCursor.objects.filter(node__in=nodes)}
    result = []
    for node in nodes:
        cursor = cursors.get(node.pk)
        last = cursor.last_batch_at if cursor else None
        online = last is not None and now - last <= EDGE_OFFLINE_AFTER
        result.append(
            {
                "id": str(node.pk),
                "code": node.code,
                "name": node.name,
                "plant": node.plant.code,
                "status": "online" if online else "disconnected",
                "last_seen": last.isoformat() if last else None,
                "pending_ack": (cursor.max_sequence - cursor.acked_sequence) if cursor else 0,
            }
        )
    return result


def integrations(company_ids: list[Any]) -> list[dict[str, Any]]:
    rows = (
        IntegrationDefinition.objects.filter(company_id__in=company_ids, is_active=True)
        .annotate(
            dead=Count(
                "messages__dead_letters",
                filter=Q(messages__dead_letters__resolved_at__isnull=True),
                distinct=True,
            )
        )
        .order_by("code")
    )
    return [
        {
            "id": str(i.pk),
            "code": i.code,
            "type": i.type,
            "status": "degraded" if i.dead else "ok",
            "open_dead_letters": i.dead,
        }
        for i in rows
    ]


def sources(plant_ids: list[Any], company_ids: list[Any], now: datetime | None = None) -> dict:
    now = now or timezone.now()
    nodes = edge_nodes(plant_ids, now)
    links = integrations(company_ids)
    disconnected = [n for n in nodes if n["status"] == "disconnected"]
    degraded = [i for i in links if i["status"] == "degraded"]
    return {
        "as_of": now.isoformat(),
        "refresh_seconds": REFRESH_SECONDS,
        "stale_after_seconds": STALE_AFTER_SECONDS,
        "status": "partial" if disconnected or degraded else "ok",
        "edge_nodes": nodes,
        "integrations": links,
        "warnings": [
            *(
                f"Nodo edge {n['code']} desconectado: datos de planta posiblemente incompletos."
                for n in disconnected
            ),
            *(
                f"Integración {i['code']} degradada: {i['open_dead_letters']} en dead-letter."
                for i in degraded
            ),
        ],
    }
