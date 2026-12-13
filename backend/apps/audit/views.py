"""Consulta y exportación de la auditoría (solo lectura).

- No hay rutas de edición ni borrado: la auditoría es de solo inserción desde la aplicación.
- Alcance: ``security.authz.audit_scope_q`` (empresa, planta y usuarios de su alcance).
- Cada consulta y cada exportación se audita, también cuando se rechaza.
- Exportación CSV: rango de fechas obligatorio (máximo ``AUDIT_EXPORT_MAX_DAYS`` días) y como
  mucho ``AUDIT_EXPORT_MAX_ROWS`` filas; si se supera, 400 (no se corta en silencio). Las celdas
  que empiezan por ``= + - @``, tabulador o retorno se prefijan con ``'`` (inyección CSV).
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, ClassVar

from django.conf import settings
from django.db.models import Q, QuerySet
from django.http import Http404, HttpResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.security import authz as rules
from apps.security.authz import Authorization

from .models import AuditEvent
from .redaction import redact
from .services import record

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> str:
    """Texto seguro para hojas de cálculo: nunca empieza como fórmula."""
    text = "" if value is None else str(value)
    if text.startswith(FORMULA_PREFIXES):
        return "'" + text
    return text


def _parse_uuid(name: str, value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationError({name: ["Identificador no válido."]}) from None


def _parse_date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: ["Usa el formato AAAA-MM-DD."]}) from None


def _start(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


class AuditEventSerializer:
    """Serialización explícita (los detalles se vuelven a redactar al leer)."""

    @staticmethod
    def one(event: AuditEvent) -> dict[str, Any]:
        actor = event.actor
        return {
            "id": str(event.public_id),
            "created_at": event.created_at.isoformat().replace("+00:00", "Z"),
            "action": event.action,
            "action_label": event.get_action_display(),
            "outcome": event.outcome,
            "actor": (
                {
                    "id": str(actor.public_id),
                    "username": actor.username,
                    "display_name": actor.display_name,
                }
                if actor is not None
                else None
            ),
            "username": event.username,
            "entity_type": event.entity_type,
            "entity_id": event.entity_id,
            "company_id": str(event.company_id) if event.company_id else None,
            "plant_id": str(event.plant_id) if event.plant_id else None,
            "correlation_id": event.correlation_id,
            "ip_address": event.ip_address,
            "user_agent": event.user_agent,
            "details": redact(event.details),
            "changes": redact(event.changes),
        }


class AuditQueryMixin(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    required_perm: ClassVar[str] = rules.PERM_VIEW_AUDIT
    audit_action: ClassVar[str] = AuditEvent.Action.AUDIT_VIEWED

    @property
    def authz(self) -> Authorization:
        return Authorization.for_user(self.request.user)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if not self.authz.has_perm(self.required_perm):
            record(
                request._request,
                self.audit_action,
                actor=request.user,
                outcome=AuditEvent.Outcome.DENIED,
                reason_code="no_permission",
            )
            raise PermissionDenied()

    def visible(self) -> QuerySet[AuditEvent]:
        return AuditEvent.objects.filter(rules.audit_scope_q(self.authz)).select_related("actor")

    def filtered(self, params: Any) -> tuple[QuerySet[AuditEvent], dict[str, str]]:
        queryset = self.visible()
        used: dict[str, str] = {}
        for name in (
            "date_from",
            "date_to",
            "action",
            "outcome",
            "actor",
            "company",
            "plant",
            "entity_type",
            "entity_id",
            "correlation_id",
            "search",
        ):
            if params.get(name):
                used[name] = params[name][:100]
        if "date_from" in used:
            queryset = queryset.filter(
                created_at__gte=_start(_parse_date("date_from", used["date_from"]))
            )
        if "date_to" in used:
            end = _parse_date("date_to", used["date_to"]) + timedelta(days=1)
            queryset = queryset.filter(created_at__lt=_start(end))
        if "action" in used:
            actions = [a.strip() for a in used["action"].split(",") if a.strip()]
            unknown = set(actions) - set(AuditEvent.Action.values)
            if unknown:
                raise ValidationError({"action": [f"Acción desconocida: {min(unknown)}."]})
            queryset = queryset.filter(action__in=actions)
        if "outcome" in used:
            if used["outcome"] not in AuditEvent.Outcome.values:
                raise ValidationError({"outcome": ["Usa success, denied o failure."]})
            queryset = queryset.filter(outcome=used["outcome"])
        if "actor" in used:
            queryset = queryset.filter(actor__public_id=_parse_uuid("actor", used["actor"]))
        if "company" in used:
            queryset = queryset.filter(company_id=_parse_uuid("company", used["company"]))
        if "plant" in used:
            queryset = queryset.filter(plant_id=_parse_uuid("plant", used["plant"]))
        if "entity_type" in used:
            queryset = queryset.filter(entity_type=used["entity_type"])
        if "entity_id" in used:
            queryset = queryset.filter(entity_id=used["entity_id"])
        if "correlation_id" in used:
            queryset = queryset.filter(correlation_id=used["correlation_id"])
        if "search" in used:
            term = used["search"]
            queryset = queryset.filter(
                Q(username__icontains=term)
                | Q(entity_id__icontains=term)
                | Q(correlation_id__icontains=term)
            )
        return queryset.order_by("-created_at", "-id"), used


class AuditEventListView(AuditQueryMixin):
    def get(self, request: Request) -> Response:
        queryset, used = self.filtered(request.query_params)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        response = paginator.get_paginated_response(
            [AuditEventSerializer.one(event) for event in page or []]
        )
        record(
            request._request,
            AuditEvent.Action.AUDIT_VIEWED,
            actor=request.user,
            filters=used,
            page=paginator.page.number if paginator.page else 1,
        )
        return response


class AuditEventDetailView(AuditQueryMixin):
    def get(self, request: Request, public_id: str) -> Response:
        event = self.visible().filter(public_id=_parse_uuid("id", public_id)).first()
        if event is None:
            raise Http404
        record(
            request._request,
            AuditEvent.Action.AUDIT_VIEWED,
            actor=request.user,
            entity_type="audit_event",
            entity_id=event.public_id,
        )
        return Response(AuditEventSerializer.one(event))


EXPORT_COLUMNS = [
    "id",
    "created_at",
    "action",
    "action_label",
    "outcome",
    "actor",
    "username",
    "entity_type",
    "entity_id",
    "company_id",
    "plant_id",
    "correlation_id",
    "ip_address",
    "details",
    "changes",
]


class AuditEventExportView(AuditQueryMixin):
    required_perm = rules.PERM_EXPORT_AUDIT
    audit_action = AuditEvent.Action.AUDIT_EXPORTED
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "audit_export"

    def get(self, request: Request) -> Response | HttpResponse:
        params = request.query_params
        try:
            self._check_range(params)
            queryset, used = self.filtered(params)
            # La exportación también se limita al alcance donde se puede exportar.
            queryset = queryset.filter(self.export_scope_q())
            limit = settings.AUDIT_EXPORT_MAX_ROWS
            rows = list(queryset[: limit + 1])
            if len(rows) > limit:
                raise ValidationError(
                    {
                        "date_to": [
                            f"La exportación supera {limit} filas. Acota las fechas o los filtros."
                        ]
                    }
                )
        except ValidationError as error:
            record(
                request._request,
                AuditEvent.Action.AUDIT_EXPORTED,
                actor=request.user,
                outcome=AuditEvent.Outcome.FAILURE,
                errors=error.detail,
            )
            raise
        buffer = io.StringIO()
        buffer.write("﻿")  # BOM: Excel abre el UTF-8 correctamente.
        writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerow(EXPORT_COLUMNS)
        for event in rows:
            data = AuditEventSerializer.one(event)
            actor = data["actor"]["username"] if data["actor"] else ""
            writer.writerow(
                [
                    safe_cell(data["id"]),
                    safe_cell(data["created_at"]),
                    safe_cell(data["action"]),
                    safe_cell(data["action_label"]),
                    safe_cell(data["outcome"]),
                    safe_cell(actor),
                    safe_cell(data["username"]),
                    safe_cell(data["entity_type"]),
                    safe_cell(data["entity_id"]),
                    safe_cell(data["company_id"]),
                    safe_cell(data["plant_id"]),
                    safe_cell(data["correlation_id"]),
                    safe_cell(data["ip_address"]),
                    safe_cell(json.dumps(data["details"], ensure_ascii=False, sort_keys=True)),
                    safe_cell(json.dumps(data["changes"], ensure_ascii=False, sort_keys=True)),
                ]
            )
        record(
            request._request,
            AuditEvent.Action.AUDIT_EXPORTED,
            actor=request.user,
            filters=used,
            rows=len(rows),
        )
        filename = f"auditoria_{used['date_from']}_{used['date_to']}.csv"
        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "no-store"
        return response

    def export_scope_q(self) -> Q:
        authz = self.authz
        if authz.is_superuser:
            return Q()
        companies = authz.companies_with(rules.PERM_EXPORT_AUDIT)
        # export_audit es de nivel empresa: solo eventos de empresas exportables.
        from apps.organization.models import Plant

        plants = Plant.objects.filter(company_id__in=companies).values("id")
        return (
            Q(company_id__in=companies)
            | Q(plant_id__in=plants)
            | Q(company_id__isnull=True, plant_id__isnull=True)
        )

    @staticmethod
    def _check_range(params: Any) -> None:
        errors: dict[str, list[str]] = {}
        for name in ("date_from", "date_to"):
            if not params.get(name):
                errors[name] = ["El rango de fechas es obligatorio para exportar."]
        if errors:
            raise ValidationError(errors)
        start = _parse_date("date_from", params["date_from"])
        end = _parse_date("date_to", params["date_to"])
        if end < start:
            raise ValidationError({"date_to": ["La fecha final es anterior a la inicial."]})
        if (end - start).days + 1 > settings.AUDIT_EXPORT_MAX_DAYS:
            raise ValidationError(
                {"date_to": [f"El rango máximo es de {settings.AUDIT_EXPORT_MAX_DAYS} días."]}
            )
