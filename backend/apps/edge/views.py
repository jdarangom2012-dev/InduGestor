"""API v1 de sincronización edge (Sprint 14).

Para los nodos HMI Lite, autenticados con su token (``Authorization: Bearer``), sin sesión:

- ``POST /edge/events/batch/``: lote de hasta 500 eventos; respuesta por evento y acuse.
- ``GET /edge/ack/``: acuse actual del nodo.

Para las personas, con sesión y ``RoleAssignment`` en la planta del nodo:

- ``GET /edge/sync/``: estado por nodo (última conexión, acuse, atraso, eventos, conflictos).
- ``POST /edge/nodes/{id}/token/`` y ``.../token/revoke/``: generar, rotar o revocar el token.
- ``GET /edge/events/`` y ``GET /edge/conflicts/``; ``POST /edge/conflicts/{id}/resolve/``.

Fuera del alcance: 404. Visible sin el permiso: 403 auditado como ``edge.denied``. El MES no
envía comandos al PLC y no guarda IP, puertos ni direcciones de los equipos.
"""

from __future__ import annotations

import re
from typing import Any

from django.db.models import Count
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.assets.models import EdgeNodeDefinition
from apps.audit.models import AuditEvent
from apps.common.permissions import InternalNetworkInProduction
from apps.downtime.serializers import Strict
from apps.downtime.views import DowntimeViewSet
from apps.security.serializers import user_ref

from . import access as perms
from . import services
from .access import EdgeAccess, get_access
from .models import (
    REASON_MAX,
    TYPE_MAX,
    TYPE_RE,
    ConflictStatus,
    EdgeConflict,
    EdgeEvent,
    EdgeNodeToken,
    EdgeSyncCursor,
)

PAGE = frozenset({"page", "page_size"})
HEX64 = re.compile(r"^[0-9a-f]{64}$")
TYPE = re.compile(TYPE_RE)


# Nodos --------------------------------------------------------------------------------------


class EventIn(Strict):
    sequence = serializers.IntegerField(min_value=1, max_value=2**62)
    idempotency_id = serializers.UUIDField()
    type = serializers.CharField(max_length=TYPE_MAX)
    occurred_at = serializers.CharField(max_length=40)
    payload = serializers.JSONField()
    checksum = serializers.CharField(max_length=64)

    def validate_type(self, value: str) -> str:
        if not TYPE.match(value):
            raise serializers.ValidationError("Tipo de evento no válido.")
        return value

    def validate_checksum(self, value: str) -> str:
        if not HEX64.match(value):
            raise serializers.ValidationError("Huella SHA-256 en hexadecimal.")
        return value

    def validate_payload(self, value: Any) -> Any:
        if not isinstance(value, dict):
            raise serializers.ValidationError("El contenido es un objeto JSON.")
        return value


class BatchIn(Strict):
    schema = serializers.IntegerField(min_value=1, max_value=1)
    node_version = serializers.CharField(max_length=40, allow_blank=True, required=False)
    events = EventIn(many=True, allow_empty=True, max_length=services.MAX_BATCH)


class NodeView(APIView):
    """Base de los endpoints del nodo: token propio, sin sesión ni CSRF, red interna."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny, InternalNetworkInProduction]
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "edge_sync"

    def token(self, request: Request) -> EdgeNodeToken:
        found = services.authenticate(request._request)
        if found is None:
            raise _NotAuthenticated()
        return found


class _NotAuthenticated(PermissionDenied):
    status_code = 401
    default_detail = "Token de nodo no válido."
    default_code = "not_authenticated"


class EventBatchView(NodeView):
    def post(self, request: Request) -> Response:
        token = self.token(request)
        serializer = BatchIn(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        raw_events = request.data.get("events", [])
        events = []
        for index, item in enumerate(data["events"]):
            occurred = parse_datetime(item["occurred_at"])
            if occurred is None or occurred.tzinfo is None:
                raise ValidationError({"events": {index: {"occurred_at": ["Fecha ISO con zona."]}}})
            events.append(
                {
                    "sequence": item["sequence"],
                    # La huella se calcula sobre el texto recibido, no sobre el valor ya
                    # convertido, para que coincida con la del nodo.
                    "idempotency_id": str(raw_events[index]["idempotency_id"]),
                    "type": item["type"],
                    "occurred_at": item["occurred_at"],
                    "occurred_dt": occurred,
                    "payload": item["payload"],
                    "checksum": item["checksum"],
                }
            )
        sequences = [event["sequence"] for event in events]
        if sequences != sorted(set(sequences)):
            raise ValidationError(
                {"events": ["Los eventos van en orden de secuencia, sin repetir."]}
            )
        return Response(services.ingest(token, events, data.get("node_version", "")))


class AckView(NodeView):
    def get(self, request: Request) -> Response:
        token = self.token(request)
        cursor = EdgeSyncCursor.objects.filter(node_id=token.node_id).first()
        return Response(
            {
                "node": str(token.node.installation_key),
                "ack": cursor.acked_sequence if cursor else 0,
                "server_time": timezone.now().isoformat(),
            }
        )


# Personas -----------------------------------------------------------------------------------


class ResolveIn(Strict):
    decision = serializers.ChoiceField(choices=["accept", "discard"])
    reason = serializers.CharField(max_length=REASON_MAX)

    def validate_reason(self, value: str) -> str:
        if len(value.strip()) < 5:
            raise serializers.ValidationError("Escribe el motivo (mínimo 5 caracteres).")
        return value.strip()


def token_data(token: EdgeNodeToken | None) -> dict[str, Any] | None:
    if token is None:
        return None
    return {
        "prefix": token.prefix,
        "created_at": token.created_at.isoformat(),
        "created_by": user_ref(token.created_by),
        "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
    }


def event_data(event: EdgeEvent) -> dict[str, Any]:
    return {
        "id": str(event.pk),
        "node": {"id": str(event.node_id), "code": event.node.code},
        "sequence": event.sequence,
        "idempotency_id": str(event.idempotency_id),
        "type": event.type,
        "payload": event.payload,
        "checksum": event.checksum,
        "occurred_at": event.occurred_at.isoformat(),
        "received_at": event.received_at.isoformat(),
    }


def conflict_data(conflict: EdgeConflict) -> dict[str, Any]:
    existing = conflict.existing_event
    return {
        "id": str(conflict.pk),
        "node": {"id": str(conflict.node_id), "code": conflict.node.code},
        "kind": conflict.kind,
        "kind_label": conflict.get_kind_display(),
        "sequence": conflict.sequence,
        "idempotency_id": str(conflict.idempotency_id),
        "type": conflict.type,
        "payload": conflict.payload,
        "checksum": conflict.checksum,
        "occurred_at": conflict.occurred_at.isoformat(),
        "existing": event_data(existing) if existing else None,
        "status": conflict.status,
        "reason": conflict.reason,
        "resolved_at": conflict.resolved_at.isoformat() if conflict.resolved_at else None,
        "resolved_by": user_ref(conflict.resolved_by),
        "created_at": conflict.created_at.isoformat(),
    }


class EdgeViewSet(DowntimeViewSet):
    entity = "edge"
    gate = "view_edge_sync"
    denied_action = AuditEvent.Action.EDGE_DENIED

    @property
    def access(self) -> EdgeAccess:  # type: ignore[override]
        return get_access(self.request)

    def nodes(self) -> Any:
        return EdgeNodeDefinition.objects.filter(self.access.visible_q()).select_related("plant")

    def denied(self, plant: Any, entity_id: str) -> PermissionDenied:
        exc = PermissionDenied()
        exc.plant_id = plant.pk  # type: ignore[attr-defined]
        exc.company_id = plant.company_id  # type: ignore[attr-defined]
        exc.entity_id = entity_id  # type: ignore[attr-defined]
        return exc


class SyncViewSet(EdgeViewSet):
    list_params = PAGE | {"plant"}
    action_params = {"token": frozenset(), "revoke": frozenset()}

    def list(self, request: Request) -> Response:
        nodes = self.nodes().order_by("plant__code", "code")
        plant = self.uuid_param("plant")
        if plant is not None:
            nodes = nodes.filter(plant_id=plant)
        cursors = {c.node_id: c for c in EdgeSyncCursor.objects.filter(node__in=nodes)}
        tokens = {
            t.node_id: t
            for t in EdgeNodeToken.objects.filter(
                node__in=nodes, revoked_at__isnull=True
            ).select_related("created_by")
        }
        conflicts = dict(
            EdgeConflict.objects.filter(node__in=nodes, status=ConflictStatus.OPEN)
            .values_list("node_id")
            .annotate(n=Count("id"))
        )
        now = timezone.now()

        def render(node: EdgeNodeDefinition) -> dict[str, Any]:
            cursor = cursors.get(node.pk)
            last = cursor.last_batch_at if cursor else None
            return {
                "id": str(node.pk),
                "code": node.code,
                "name": node.name,
                "plant": {"id": str(node.plant_id), "code": node.plant.code},
                "lifecycle_status": node.lifecycle_status,
                "token": token_data(tokens.get(node.pk)),
                "last_batch_at": last.isoformat() if last else None,
                "seconds_since_last_batch": int((now - last).total_seconds()) if last else None,
                "acked_sequence": cursor.acked_sequence if cursor else 0,
                "max_sequence": cursor.max_sequence if cursor else 0,
                "gap": (cursor.max_sequence - cursor.acked_sequence) if cursor else 0,
                "events_received": cursor.events_received if cursor else 0,
                "duplicates_received": cursor.duplicates_received if cursor else 0,
                "node_version": cursor.node_version if cursor else "",
                "open_conflicts": conflicts.get(node.pk, 0),
                "capabilities": self.access.capabilities(node.plant),
            }

        return self.page(nodes, render)

    def _node(self, pk: str, perm: str) -> EdgeNodeDefinition:
        node = self.find(self.nodes(), pk)
        if not self.access.can(perm, node.plant):
            raise self.denied(node.plant, str(node.pk))
        return node  # type: ignore[no-any-return]

    def token(self, request: Request, pk: str | None = None) -> Response:
        node = self._node(pk or "", perms.MANAGE_TOKENS)
        created, text = services.issue_token(request._request, node)
        body = token_data(created) or {}
        body["token"] = text  # única vez que se muestra
        return Response(body, status.HTTP_201_CREATED)

    def revoke(self, request: Request, pk: str | None = None) -> Response:
        node = self._node(pk or "", perms.MANAGE_TOKENS)
        if services.revoke_token(request._request, node) is None:
            return Response(
                {"code": "no_active_token", "detail": "El nodo no tiene un token activo."},
                status.HTTP_409_CONFLICT,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class EventViewSet(EdgeViewSet):
    list_params = PAGE | {"plant", "node", "type"}

    def list(self, request: Request) -> Response:
        queryset = EdgeEvent.objects.filter(node__in=self.nodes()).select_related("node")
        plant = self.uuid_param("plant")
        if plant is not None:
            queryset = queryset.filter(plant_id=plant)
        node = self.uuid_param("node")
        if node is not None:
            queryset = queryset.filter(node_id=node)
        kind = request.query_params.get("type", "").strip()[:TYPE_MAX]
        if kind:
            queryset = queryset.filter(type=kind)
        return self.page(queryset.order_by("-received_at", "-sequence"), event_data)


class ConflictViewSet(EdgeViewSet):
    list_params = PAGE | {"plant", "node", "status"}
    action_params = {"resolve": frozenset()}

    def base(self) -> Any:
        return EdgeConflict.objects.filter(node__in=self.nodes()).select_related(
            "node", "plant", "existing_event", "existing_event__node", "resolved_by"
        )

    def list(self, request: Request) -> Response:
        queryset = self.base()
        plant = self.uuid_param("plant")
        if plant is not None:
            queryset = queryset.filter(plant_id=plant)
        node = self.uuid_param("node")
        if node is not None:
            queryset = queryset.filter(node_id=node)
        state = self.choice_param("status", ConflictStatus.values)
        if state:
            queryset = queryset.filter(status=state)
        return self.page(queryset.order_by("-created_at"), conflict_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(conflict_data(self.find(self.base(), pk or "")))

    def resolve(self, request: Request, pk: str | None = None) -> Response:
        conflict = self.find(self.base(), pk or "")
        if not self.access.can(perms.RESOLVE, conflict.plant):
            raise self.denied(conflict.plant, str(conflict.pk))
        data = self.parse(ResolveIn)
        try:
            resolved = services.resolve_conflict(
                request._request, conflict, data["decision"], data["reason"]
            )
        except ValueError:
            return Response(
                {"code": "already_resolved", "detail": "El conflicto ya está resuelto."},
                status.HTTP_409_CONFLICT,
            )
        return Response(conflict_data(self.base().get(pk=resolved.pk)))
