"""API v1 de liberación, respaldos y diagnóstico (Sprint 17, decisiones 3, 4 y 7).

- ``GET /meta/release/``: versión en ejecución y manifiesto vigente (``release.view``).
- ``GET /meta/compatibility/``: API, PostgreSQL, HMI Lite mínimo y nodos edge por versión.
- ``GET /operations/backups/``: respaldos con su última restauración verificada.
- ``GET /operations/diagnostics/`` (``download``): diagnóstico redactado
  (``release.view_diagnostics``); la descarga se audita.
"""

from __future__ import annotations

import json
from typing import Any

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.downtime.views import DowntimeViewSet
from apps.execution import idempotency

from . import backup, diagnostics, manifest
from .access import ReleaseAccess, get_access
from .models import BackupRecord, ReleaseManifest

PAGE = frozenset({"page", "page_size"})


class ReleaseViewSet(DowntimeViewSet):
    """Base de liberación y piloto: sesión, parámetros estrictos y rechazos auditados."""

    entity = "release"
    gate = "view_release"
    denied_action = AuditEvent.Action.RELEASE_DENIED
    http_method_names = ["get", "head", "options"]

    @property
    def access(self) -> ReleaseAccess:  # type: ignore[override]
        return get_access(self.request)

    def mutate(self, operation: str, resource: str, perform: Any) -> Response:
        return idempotency.run(self.request, f"release.{operation}", resource, perform)


class MetaViewSet(ReleaseViewSet):
    action_params = {"release": frozenset(), "compatibility": frozenset()}

    def release(self, request: Request) -> Response:
        latest = ReleaseManifest.objects.order_by("-created_at").first()
        running = manifest.app_version_label()
        state = manifest.migration_state()
        history = ReleaseManifest.objects.order_by("-created_at")[:10]
        return Response(
            {
                "running": {"version": running, "build": settings.APP_BUILD_SHA},
                "manifest": manifest.manifest_data(latest),
                "matches": bool(
                    latest
                    and latest.version == running
                    and latest.migrations["sha256"] == state["sha256"]
                ),
                "pending_migrations": len(state["pending"]),
                "history": [
                    {
                        "id": str(m.id),
                        "version": m.version,
                        "build": m.build,
                        "sha256": m.sha256,
                        "created_at": m.created_at.isoformat(),
                    }
                    for m in history
                ],
            }
        )

    def compatibility(self, request: Request) -> Response:
        from django.db.models import Count

        from apps.edge.models import EdgeSyncCursor

        body = manifest.compatibility()
        nodes = EdgeSyncCursor.objects.values("node_version").annotate(count=Count("pk")).order_by()
        minimum = _version_tuple(manifest.HMI_LITE_MIN)
        body["edge_nodes"] = [
            {
                "version": row["node_version"] or None,
                "count": row["count"],
                "supported": bool(row["node_version"])
                and _version_tuple(row["node_version"]) >= minimum,
            }
            for row in sorted(nodes, key=lambda r: r["node_version"] or "")
        ]
        return Response(body)


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for piece in value.split("-")[0].split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


class BackupViewSet(ReleaseViewSet):
    list_params = PAGE

    def list(self, request: Request) -> Response:
        queryset = BackupRecord.objects.prefetch_related("restores").order_by("-started_at")
        response = self.page(queryset, backup.backup_data)
        verified = backup.latest_verified()
        response.data["last_verified"] = verified
        response.data["stale"] = backup.is_stale(verified)
        return response


class DiagnosticsViewSet(ReleaseViewSet):
    entity = "diagnostics"
    gate = "view_system_diagnostics"
    action_params = {"retrieve": frozenset({"download"})}

    def retrieve(self, request: Request) -> Response | HttpResponse:
        body = diagnostics.build(self.access)
        if not self.bool_param("download"):
            return Response(body)
        record(
            request._request,
            AuditEvent.Action.DIAGNOSTICS_DOWNLOADED,
            actor=request.user,
            entity_type="diagnostics",
            entity_id=body["version"]["running"],
        )
        name = f"indugestor-diagnostico-{timezone.localtime():%Y%m%d-%H%M}.json"
        response = HttpResponse(
            json.dumps(body, ensure_ascii=False, indent=2),
            content_type="application/json; charset=utf-8",
        )
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        response["Cache-Control"] = "no-store"
        return response
