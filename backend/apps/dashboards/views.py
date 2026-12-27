"""API v1 de tableros (Sprint 16).

- ``GET /dashboards/``: tableros disponibles para el usuario.
- ``GET /dashboards/{type}/``: un tablero con filtros comunes (``company``, ``plant``, ``line``,
  ``period``, ``date_from``, ``date_to``) y ``refresh=true`` para saltar la caché de 60 s.
- ``GET`` y ``PUT /dashboards/{type}/preferences/``: filtros y orden de bloques del usuario.

Fuera del alcance: 404; sin permiso: 403 auditado (``reporting.denied``).
"""

from __future__ import annotations

from typing import Any

from django.http import Http404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.downtime.audit import audit_denied
from apps.downtime.serializers import Strict
from apps.downtime.views import DowntimeViewSet
from apps.execution import idempotency

from . import access as perms
from . import boards
from .access import AuditedDenied, ReportingAccess, get_access
from .models import DashboardPreference, DashboardType
from .scope import Period, resolve

FILTERS = frozenset({"company", "plant", "line", "period", "date_from", "date_to"})
SINGLE_PLANT = {DashboardType.PLANT, DashboardType.SHIFT}
DEFAULT_PERIOD = {
    DashboardType.EXECUTIVE: Period.LAST_30,
    DashboardType.PLANT: Period.TODAY,
    DashboardType.SHIFT: Period.SHIFT,
    DashboardType.QUALITY: Period.LAST_30,
    DashboardType.OPERATIONS: Period.TODAY,
}
LAYOUT_MAX = 20


class ReportingViewSet(DowntimeViewSet):
    """Base de tableros, reportes y operación: sesión, parámetros estrictos y rechazos auditados."""

    entity = "dashboard"
    gate = "view_dashboards"
    denied_action = AuditEvent.Action.REPORTING_DENIED

    @property
    def access(self) -> ReportingAccess:  # type: ignore[override]
        return get_access(self.request)

    def mutate(self, operation: str, resource: str, perform: Any) -> Response:
        return idempotency.run(self.request, f"reporting.{operation}", resource, perform)

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        if (
            isinstance(exc, AuditedDenied)
            and request.method in ("GET", "HEAD", "OPTIONS")
            and request.user.is_authenticated
        ):
            audit_denied(
                request._request,
                self.denied_action,
                exc.entity_type or self.entity,
                exc.operation or self.action or "",
                company_id=exc.company_id,
                plant_id=exc.plant_id,
                entity_id=exc.entity_id,
            )
        return super().handle_exception(exc)


def dashboard_perm(kind: str) -> str:
    return perms.OPS_VIEW if kind == DashboardType.OPERATIONS else perms.VIEW


def kind_of(pk: str | None) -> str:
    if pk not in DashboardType.values:
        raise Http404
    return pk  # type: ignore[return-value]


class PreferenceIn(Strict):
    filters = serializers.DictField(child=serializers.CharField(max_length=60, allow_blank=True))
    layout = serializers.ListField(
        child=serializers.CharField(max_length=40), max_length=LAYOUT_MAX, required=False
    )

    def validate_filters(self, value: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(value) - FILTERS)
        if unknown:
            raise serializers.ValidationError(f"Filtros no reconocidos: {', '.join(unknown)}.")
        if value.get("period") and value["period"] not in Period.ALL:
            raise serializers.ValidationError("Periodo no válido.")
        return value


class DashboardViewSet(ReportingViewSet):
    http_method_names = ["get", "put", "head", "options"]
    action_params = {
        "list": frozenset(),
        "retrieve": FILTERS | {"refresh"},
        "preferences": frozenset(),
    }

    def allowed(self, caps: dict[str, bool]) -> bool:
        return caps["view_dashboards"] or caps["view_operations"]

    def list(self, request: Request) -> Response:
        access = self.access
        caps = access.user_capabilities()
        items = []
        for kind in DashboardType:
            perm = dashboard_perm(kind)
            if (perm == perms.VIEW and caps["view_dashboards"]) or (
                perm == perms.OPS_VIEW and caps["view_operations"]
            ):
                items.append(
                    {
                        "type": kind.value,
                        "label": kind.label,
                        "single_plant": kind in SINGLE_PLANT,
                        "default_period": DEFAULT_PERIOD[kind],
                    }
                )
        return Response(
            {
                "dashboards": items,
                "periods": [{"code": p, "label": Period.LABELS[p]} for p in Period.ALL],
            }
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        kind = kind_of(pk)
        access = self.access
        perm = dashboard_perm(kind)
        visible = access.plants(perm)
        if not visible.exists():
            raise PermissionDenied()
        scope = resolve(
            visible,
            request.query_params,
            default_period=DEFAULT_PERIOD[kind],  # type: ignore[index]
            single_plant=kind in SINGLE_PLANT,
        )
        refresh = self.bool_param("refresh") or False
        body = boards.build(
            kind,
            scope,
            user=request.user,
            visible_plants=set(visible.values_list("pk", flat=True)),
            use_cache=not refresh,
        )
        return Response(body)

    def preferences(self, request: Request, pk: str | None = None) -> Response:
        kind = kind_of(pk)
        if not self.access.plants(dashboard_perm(kind)).exists():
            raise PermissionDenied()
        if request.method == "PUT":
            data = self.parse(PreferenceIn)
            pref, _ = DashboardPreference.objects.update_or_create(
                user=request.user,
                dashboard=kind,
                defaults={"filters": data["filters"], "layout": data.get("layout", [])},
            )
        else:
            pref = DashboardPreference.objects.filter(user=request.user, dashboard=kind).first()
        return Response(
            {
                "type": kind,
                "filters": pref.filters if pref else {},
                "layout": pref.layout if pref else [],
                "updated_at": pref.updated_at.isoformat() if pref else None,
            }
        )
