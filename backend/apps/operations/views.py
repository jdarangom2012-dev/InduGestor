"""API v1 de operación del sistema (Sprint 16, decisiones 7, 8 y 9).

- ``GET /notifications/`` (``unread``), ``POST /notifications/{id}/read/``,
  ``POST /notifications/read-all/``: la campana de cada usuario (solo las propias).
- ``GET|PUT /notifications/subscriptions/``: qué recibe por tipo, en la aplicación o por correo.
- ``GET /operations/health/``: salud del sistema (``operations.view``).
- ``GET /operations/health/history/``: instantáneas de las últimas 24 h.
- ``GET /operations/maintenance/``: lista blanca y ejecuciones recientes.
- ``POST /operations/maintenance/{code}/preview/`` y ``.../execute/``: mantenimiento seguro
  (``operations.manage``, alcance de empresa).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.dashboards.views import ReportingViewSet
from apps.downtime.serializers import Strict
from apps.security.serializers import user_ref

from . import health, maintenance
from .models import (
    MaintenanceAction,
    Notification,
    NotificationKind,
    NotificationSubscription,
    SystemHealthSnapshot,
)

PAGE = frozenset({"page", "page_size"})


def notification_data(item: Notification) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "kind": item.kind,
        "kind_label": NotificationKind(item.kind).label,
        "severity": item.severity,
        "title": item.title,
        "body": item.body,
        "link": item.link or None,
        "created_at": item.created_at.isoformat(),
        "read_at": item.read_at.isoformat() if item.read_at else None,
        "emailed": item.email_status == "sent",
    }


class SubscriptionItem(Strict):
    kind = serializers.ChoiceField(choices=NotificationKind.choices)
    in_app = serializers.BooleanField()
    email = serializers.BooleanField()


class SubscriptionsIn(Strict):
    items = serializers.ListField(child=SubscriptionItem(), max_length=len(NotificationKind))


class NotificationViewSet(ReportingViewSet):
    """Cualquier usuario autenticado ve y marca sus propias notificaciones."""

    entity = "notification"
    http_method_names = ["get", "post", "put", "head", "options"]
    list_params = PAGE | {"unread"}
    action_params = {"read": frozenset(), "read_all": frozenset(), "subscriptions": frozenset()}

    def allowed(self, caps: dict[str, bool]) -> bool:
        return True

    def mine(self) -> Any:
        return Notification.objects.filter(recipient=self.request.user)

    def list(self, request: Request) -> Response:
        queryset = self.mine()
        if self.bool_param("unread"):
            queryset = queryset.filter(read_at__isnull=True)
        response = self.page(queryset.order_by("-created_at"), notification_data)
        response.data["unread"] = self.mine().filter(read_at__isnull=True).count()
        return response

    def read(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.mine(), pk or "")
        if item.read_at is None:
            Notification.objects.filter(pk=item.pk).update(read_at=timezone.now())
            item.refresh_from_db()
        return Response(notification_data(item))

    def read_all(self, request: Request) -> Response:
        count = self.mine().filter(read_at__isnull=True).update(read_at=timezone.now())
        return Response({"marked": count})

    def subscriptions(self, request: Request) -> Response:
        user = request.user
        if request.method == "PUT":
            data = self.parse(SubscriptionsIn)
            changes = {}
            with transaction.atomic():
                for item in data["items"]:
                    NotificationSubscription.objects.update_or_create(
                        user=user,
                        kind=item["kind"],
                        defaults={"in_app": item["in_app"], "email": item["email"]},
                    )
                    changes[item["kind"]] = {"in_app": item["in_app"], "email": item["email"]}
                record(
                    request._request,
                    AuditEvent.Action.NOTIFICATION_SUBSCRIPTIONS_CHANGED,
                    actor=user,
                    entity_type="notification_subscription",
                    entity_id=str(user.pk),
                    changes=changes,
                )
        found = {s.kind: s for s in NotificationSubscription.objects.filter(user=user)}
        return Response(
            {
                "has_email": bool(getattr(user, "email", "")),
                "items": [
                    {
                        "kind": kind.value,
                        "label": kind.label,
                        "in_app": found[kind].in_app if kind in found else True,
                        "email": found[kind].email if kind in found else False,
                    }
                    for kind in NotificationKind
                ],
            }
        )


def maintenance_data(item: MaintenanceAction) -> dict[str, Any]:
    action = maintenance.ACTIONS.get(item.code)
    return {
        "id": str(item.id),
        "code": item.code,
        "label": action.label if action else item.code,
        "company": str(item.company_id) if item.company_id else None,
        "actor": user_ref(item.actor),
        "reason": item.reason,
        "params": item.params,
        "preview": item.preview,
        "result": item.result,
        "status": item.status,
        "created_at": item.created_at.isoformat(),
    }


class MaintenanceIn(Strict):
    params = serializers.DictField(required=False, default=dict)


class ExecuteIn(MaintenanceIn):
    reason = serializers.CharField(max_length=500)
    confirm = serializers.CharField(max_length=60)


class OperationsViewSet(ReportingViewSet):
    entity = "operations"
    gate = "view_operations"
    denied_action = AuditEvent.Action.OPERATIONS_DENIED
    action_params = {
        "health": frozenset(),
        "history": frozenset(),
        "maintenance": frozenset(),
        "preview": frozenset(),
        "execute": frozenset(),
    }

    def allowed(self, caps: dict[str, bool]) -> bool:
        return caps["view_operations"]

    def _managed(self) -> None:
        if not self.access.manage_companies():
            raise PermissionDenied()

    def health(self, request: Request) -> Response:
        return Response(health.summary(request.user))

    def history(self, request: Request) -> Response:
        since = timezone.now() - timedelta(hours=24)
        items = SystemHealthSnapshot.objects.filter(created_at__gte=since).order_by("created_at")
        return Response(
            {
                "items": [
                    {"at": s.created_at.isoformat(), "status": s.status, "checks": s.checks}
                    for s in items[:400]
                ]
            }
        )

    def maintenance(self, request: Request) -> Response:
        companies = self.access.manage_companies()
        recent = MaintenanceAction.objects.select_related("actor")
        if not companies:
            recent = recent.none()
        else:
            # Las de sistema (sin empresa) las ve cualquier administrador corporativo.
            from django.db.models import Q

            recent = recent.filter(Q(company__isnull=True) | Q(company_id__in=companies))
        return Response(
            {
                "can_manage": bool(companies),
                "actions": maintenance.catalog(),
                "recent": [maintenance_data(i) for i in recent.order_by("-created_at")[:50]],
            }
        )

    def preview(self, request: Request, pk: str | None = None) -> Response:
        self._managed()
        data = self.parse(MaintenanceIn)
        return Response(maintenance.preview(self.access, pk or "", data["params"]))

    def execute(self, request: Request, pk: str | None = None) -> Response:
        self._managed()
        code = pk or ""
        maintenance.get_action(code)

        def perform() -> Response:
            data = self.parse(ExecuteIn)
            item = maintenance.execute(
                request._request,
                self.access,
                code,
                data["params"],
                data["reason"],
                data["confirm"],
            )
            return Response(maintenance_data(item))

        return self.mutate("maintenance", code, perform)
