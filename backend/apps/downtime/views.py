"""API v1 de paros, estados y calendario productivo (Sprint 10).

Las vistas validan el formato y delegan en ``services``. Fuera del alcance: 404. Visible sin el
permiso de la acción: 403, auditado como ``downtime.denied``. Una referencia ajena en el cuerpo
responde 400 neutral. Las acciones sobre paros exigen ``Idempotency-Key``. Ningún endpoint lee ni
escribe PLC, OPC UA, Modbus o SCADA.
"""

import uuid
from datetime import datetime, timedelta
from typing import Any, ClassVar

from django.db.models import Count, Model, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.assets.models import Equipment
from apps.audit.models import AuditEvent
from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.execution import idempotency
from apps.execution.models import ExecutionReason, ReasonCategory
from apps.organization.models import Company, Plant, ProductionLine, Shift

from . import access as perms
from . import services
from .access import DowntimeAccess, get_access
from .audit import audit_denied
from .calendar import calendar_state, windows
from .models import (
    CalendarException,
    DowntimeEvent,
    DowntimeReason,
    DowntimeSource,
    EquipmentStateEvent,
    LossCategory,
    PauseReasonLink,
    ProductionCalendar,
    ShiftBreak,
)
from .serializers import (
    BreakSerializer,
    ClassifySerializer,
    CorrectSerializer,
    EndSerializer,
    ExceptionSerializer,
    ManualEventSerializer,
    PauseLinkSerializer,
    ReasonCreateSerializer,
    ReasonUpdateSerializer,
    break_data,
    event_data,
    exception_data,
    reason_data,
    reason_ref,
)

PAGE = frozenset({"page", "page_size"})
MAX_RANGE = timedelta(days=93)


def parse_moment(name: str, value: str) -> datetime:
    parsed = parse_datetime(value) if value else None
    if parsed is None or parsed.tzinfo is None:
        raise ValidationError({name: ["Usa fecha y hora ISO 8601 con zona horaria."]})
    return parsed


class DowntimeViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    """Base: sesión, permisos, parámetros estrictos y auditoría de rechazos."""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "head", "options"]

    entity: ClassVar[str] = ""
    list_params: ClassVar[frozenset[str]] = PAGE
    action_params: ClassVar[dict[str, frozenset[str]]] = {}
    gate: ClassVar[str] = "view_downtime"
    denied_action: ClassVar[str] = AuditEvent.Action.DOWNTIME_DENIED

    @property
    def access(self) -> DowntimeAccess:
        return get_access(self.request)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        allowed = (
            self.list_params
            if self.action == "list"
            else self.action_params.get(self.action or "", frozenset())
        )
        unknown = sorted(set(request.query_params) - allowed)
        if unknown:
            raise ValidationError({name[:80]: ["Parámetro no reconocido."] for name in unknown})
        if not self.allowed(self.access.user_capabilities()):
            raise PermissionDenied()

    def allowed(self, caps: dict[str, bool]) -> bool:
        return caps[self.gate]

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.DowntimeDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
                self.denied_action,
                getattr(exc, "entity_type", "") or self.entity,
                getattr(exc, "operation", self.action or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                plant_id=getattr(exc, "plant_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)

    @staticmethod
    def find(queryset: QuerySet[Any], pk: str) -> Any:
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        return get_object_or_404(queryset, pk=pk)

    def parse(self, serializer_class: Any) -> dict[str, Any]:
        data = self.request.data
        if not hasattr(data, "keys"):
            raise ValidationError({"non_field_errors": ["Envía un objeto JSON."]})
        serializer = serializer_class(data=data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def page(self, queryset: QuerySet[Any], render: Any) -> Response:
        items = self.paginate_queryset(queryset)
        return self.get_paginated_response([render(item) for item in items or []])

    def uuid_param(self, name: str) -> uuid.UUID | None:
        value = self.request.query_params.get(name, "")
        return parse_uuid(name, value) if value else None

    def choice_param(self, name: str, choices: list[str]) -> str | None:
        value = self.request.query_params.get(name, "")
        if value and value not in choices:
            raise ValidationError({name: ["Valor no válido."]})
        return value or None

    def bool_param(self, name: str) -> bool | None:
        value = self.request.query_params.get(name, "")
        if not value:
            return None
        if value not in ("true", "false"):
            raise ValidationError({name: ["Usa true o false."]})
        return value == "true"

    def range_params(self, required: bool = False) -> tuple[datetime | None, datetime | None]:
        raw_from = self.request.query_params.get("from", "")
        raw_to = self.request.query_params.get("to", "")
        if required and not (raw_from and raw_to):
            raise ValidationError({"from": ["Indica el periodo con from y to."]})
        start = parse_moment("from", raw_from) if raw_from else None
        end = parse_moment("to", raw_to) if raw_to else None
        if start and end:
            if end <= start:
                raise ValidationError({"to": ["El fin debe ser posterior al inicio."]})
            if end - start > MAX_RANGE:
                raise ValidationError({"to": ["El periodo máximo es de 93 días."]})
        return start, end

    @staticmethod
    def ref[T: Model](model: type[T], value: Any, name: str, **scope: Any) -> T | None:
        """Referencia del cuerpo dentro del alcance; ajena o inexistente: 400 neutral."""
        if value is None:
            return None
        found = model.objects.filter(pk=value, **scope).first()  # type: ignore[attr-defined]
        if found is None:
            raise ValidationError({name: [services.NOT_VISIBLE]})
        return found  # type: ignore[no-any-return]

    def mutate(self, operation: str, resource: str, perform: Any) -> Response:
        return idempotency.run(self.request, f"downtime.{operation}", resource, perform)

    def visible_lines(self, perms_: tuple[str, ...] = perms.READERS) -> QuerySet[ProductionLine]:
        return ProductionLine.objects.filter(self.access.lines_q(perms_))

    def visible_plants(self, perms_: tuple[str, ...] = perms.READERS) -> QuerySet[Plant]:
        return Plant.objects.filter(self.access.plants_q(perms_))


# --- Causas ---------------------------------------------------------------------------------------


class ReasonViewSet(DowntimeViewSet):
    entity = "downtime_reason"
    list_params = PAGE | {"company", "parent", "active", "planned", "category", "search", "leaf"}

    def base_queryset(self) -> QuerySet[DowntimeReason]:
        return (
            DowntimeReason.objects.filter(self.access.reasons_q())
            .prefetch_related("equipment_types")
            .annotate(active_children=Count("children", filter=Q(children__is_active=True)))
        )

    def render(self, reason: Any) -> dict[str, Any]:
        return reason_data(reason, children=getattr(reason, "active_children", None))

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        company = self.uuid_param("company")
        if company:
            queryset = queryset.filter(company_id=company)
        parent = request.query_params.get("parent", "")
        if parent == "none":
            queryset = queryset.filter(parent__isnull=True)
        elif parent:
            queryset = queryset.filter(parent_id=parse_uuid("parent", parent))
        for name in ("active", "planned"):
            value = self.bool_param(name)
            if value is not None:
                queryset = queryset.filter(**{"is_active" if name == "active" else name: value})
        leaf = self.bool_param("leaf")
        if leaf is not None:
            queryset = (
                queryset.filter(active_children=0) if leaf else queryset.exclude(active_children=0)
            )
        category = self.choice_param("category", LossCategory.values)
        if category:
            queryset = queryset.filter(category=category)
        search = request.query_params.get("search", "").strip()[:60]
        if search:
            queryset = queryset.filter(Q(code__icontains=search) | Q(name__icontains=search))
        return self.page(queryset.order_by("code"), self.render)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        reason = self.find(self.base_queryset(), pk or "")
        data = self.render(reason)
        data["can_manage"] = self.access.can_company(perms.MANAGE_REASONS, reason.company_id)
        return Response(data)

    def create(self, request: Request) -> Response:
        data = self.parse(ReasonCreateSerializer)
        companies = self.access.companies()
        scope = {} if companies is None else {"pk__in": companies}
        company = self.ref(Company, data["company"], "company", **scope)
        parent = self.ref(DowntimeReason, data.get("parent"), "parent", company=company)
        reason = services.create_reason(
            request._request,
            self.access,
            company=company,  # type: ignore[arg-type]
            parent=parent,
            code=data["code"],
            name=data["name"],
            planned=data.get("planned", False),
            category=data["category"],
            equipment_types=data.get("equipment_types"),
        )
        return Response(
            self.render(self.base_queryset().get(pk=reason.pk)), status.HTTP_201_CREATED
        )

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        reason = self.find(self.base_queryset(), pk or "")
        data = self.parse(ReasonUpdateSerializer)
        services.update_reason(request._request, self.access, reason, data)
        return Response(self.render(self.base_queryset().get(pk=reason.pk)))


class PauseLinkViewSet(DowntimeViewSet):
    """Causas de pausa del Sprint 07 y su causa de paro enlazada (decisión 2)."""

    entity = "pause_reason_link"
    list_params = PAGE | {"company"}

    def list(self, request: Request) -> Response:
        companies = self.access.companies()
        queryset = ExecutionReason.objects.filter(category=ReasonCategory.PAUSE)
        if companies is not None:
            queryset = queryset.filter(company_id__in=companies)
        company = self.uuid_param("company")
        if company:
            queryset = queryset.filter(company_id=company)
        links = {
            link.execution_reason_id: link
            for link in PauseReasonLink.objects.filter(
                execution_reason__in=queryset
            ).select_related("reason")
        }

        def render(item: ExecutionReason) -> dict[str, Any]:
            link = links.get(item.pk)
            return {
                "execution_reason": {
                    "id": str(item.pk),
                    "code": item.code,
                    "name": item.name,
                    "is_active": item.is_active,
                },
                "company": str(item.company_id),
                "reason": reason_ref(link.reason) if link else None,
            }

        return self.page(queryset.order_by("code"), render)

    def create(self, request: Request) -> Response:
        data = self.parse(PauseLinkSerializer)
        companies = self.access.companies()
        scope: dict[str, Any] = {"category": ReasonCategory.PAUSE}
        if companies is not None:
            scope["company_id__in"] = companies
        execution_reason = self.ref(
            ExecutionReason, data["execution_reason"], "execution_reason", **scope
        )
        reason = self.ref(
            DowntimeReason,
            data["reason"],
            "reason",
            company_id=execution_reason.company_id,  # type: ignore[union-attr]
        )
        services.link_pause_reason(request._request, self.access, execution_reason, reason)  # type: ignore[arg-type]
        return Response(
            {
                "execution_reason": str(execution_reason.pk),  # type: ignore[union-attr]
                "reason": reason_ref(reason),
            }
        )


# --- Paros ----------------------------------------------------------------------------------------


def conflict_ids(events: list[DowntimeEvent]) -> set[Any]:
    """Paros que se solapan con un paro vigente de otra fuente en la misma línea (decisión 3)."""
    found: set[Any] = set()
    for event in events:
        others = (
            DowntimeEvent.objects.filter(line_id=event.line_id, superseded_by__isnull=True)
            .exclude(source=event.source)
            .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=event.started_at))
        )
        if event.ended_at is not None:
            others = others.filter(started_at__lt=event.ended_at)
        if others.exists():
            found.add(event.pk)
    return found


class EventViewSet(DowntimeViewSet):
    entity = "downtime_event"
    list_params = PAGE | {
        "plant",
        "line",
        "status",
        "source",
        "from",
        "to",
        "include_superseded",
        "reason",
    }

    def base_queryset(self) -> QuerySet[DowntimeEvent]:
        return DowntimeEvent.objects.filter(self.access.visible_q()).select_related(
            "line", "equipment", "reason", "run__batch", "classified_by", "created_by"
        )

    def render_page(self, events: list[DowntimeEvent]) -> list[dict[str, Any]]:
        conflicts = conflict_ids([e for e in events if e.superseded_by_id is None])
        return [event_data(e, conflict=e.pk in conflicts) for e in events]

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line", "reason"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        if not self.bool_param("include_superseded"):
            queryset = queryset.filter(superseded_by__isnull=True)
        state = self.choice_param("status", ["unclassified", "classified"])
        if state:
            queryset = queryset.filter(reason__isnull=state == "unclassified")
        source = self.choice_param("source", DowntimeSource.values)
        if source:
            queryset = queryset.filter(source=source)
        start, end = self.range_params()
        if end:
            queryset = queryset.filter(started_at__lt=end)
        if start:
            queryset = queryset.filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))
        items = self.paginate_queryset(queryset.order_by("-started_at"))
        return self.get_paginated_response(self.render_page(list(items or [])))

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        event = self.find(self.base_queryset(), pk or "")
        data = self.render_page([event])[0]
        data["history"] = [event_data(e) for e in services.history(event)]
        data["capabilities"] = self.access.capabilities((event.plant_id, event.company_id))
        return Response(data)

    def create(self, request: Request) -> Response:
        data = self.parse(ManualEventSerializer)
        line = self.ref(ProductionLine, data["line"], "line", pk__in=self.visible_lines())
        equipment = self.ref(Equipment, data.get("equipment"), "equipment", line=line)
        plant = Plant.objects.get(pk=line.plant_id)  # type: ignore[union-attr]
        reason = self.ref(DowntimeReason, data.get("reason"), "reason", company_id=plant.company_id)

        def perform() -> Response:
            event = services.record_manual(
                request._request,
                self.access,
                line=line,  # type: ignore[arg-type]
                equipment=equipment,
                started_at=data["started_at"],
                ended_at=data.get("ended_at"),
                reason=reason,
                comment=data.get("comment", ""),
            )
            return Response(
                self.render_page([self.base_queryset().get(pk=event.pk)])[0],
                status.HTTP_201_CREATED,
            )

        return self.mutate("record", str(line.pk), perform)  # type: ignore[union-attr]

    def _act(self, pk: str, name: str, perform: Any) -> Response:
        event = self.find(self.base_queryset(), pk)

        def run() -> Response:
            result = perform(event)
            return Response(self.render_page([self.base_queryset().get(pk=result.pk)])[0])

        return self.mutate(name, str(event.pk), run)

    @action(detail=True, methods=["post"])
    def classify(self, request: Request, pk: str | None = None) -> Response:
        data = self.parse(ClassifySerializer)
        event = self.find(self.base_queryset(), pk or "")
        reason = self.ref(DowntimeReason, data["reason"], "reason", company_id=event.company_id)
        return self._act(
            pk or "",
            "classify",
            lambda e: services.classify(
                request._request,
                self.access,
                e,
                reason,
                data.get("comment", ""),  # type: ignore[arg-type]
            ),
        )

    @action(detail=True, methods=["post"])
    def end(self, request: Request, pk: str | None = None) -> Response:
        data = self.parse(EndSerializer)
        return self._act(
            pk or "",
            "end",
            lambda e: services.end_event(request._request, self.access, e, data["ended_at"]),
        )

    @action(detail=True, methods=["post"])
    def correct(self, request: Request, pk: str | None = None) -> Response:
        data = self.parse(CorrectSerializer)
        event = self.find(self.base_queryset(), pk or "")
        reason = self.ref(DowntimeReason, data.get("reason"), "reason", company_id=event.company_id)
        return self._act(
            pk or "",
            "correct",
            lambda e: services.correct(
                request._request,
                self.access,
                e,
                reason=reason,
                started_at=data.get("started_at"),
                ended_at=data.get("ended_at"),
                correction_reason=data["correction_reason"],
            ),
        )


class StateEventViewSet(DowntimeViewSet):
    """Estados automáticos recibidos (solo lectura: el contrato de entrada es interno)."""

    entity = "equipment_state_event"
    list_params = PAGE | {"plant", "line", "from", "to"}

    def list(self, request: Request) -> Response:
        queryset = EquipmentStateEvent.objects.filter(self.access.visible_q()).select_related(
            "line", "equipment"
        )
        for name in ("plant", "line"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        start, end = self.range_params()
        if end:
            queryset = queryset.filter(started_at__lt=end)
        if start:
            queryset = queryset.filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))

        def render(item: EquipmentStateEvent) -> dict[str, Any]:
            return {
                "id": str(item.pk),
                "line": {"id": str(item.line_id), "code": item.line.code},
                "equipment": (
                    {"id": str(item.equipment_id), "code": item.equipment.code}
                    if item.equipment
                    else None
                ),
                "state": item.state,
                "source": item.source,
                "started_at": item.started_at.isoformat(),
                "ended_at": item.ended_at.isoformat() if item.ended_at else None,
                "confidence": str(item.confidence),
                "conflict": item.conflict,
            }

        return self.page(queryset.order_by("-started_at"), render)


# --- Calendario -----------------------------------------------------------------------------------


class CalendarViewSet(DowntimeViewSet):
    """``/production-calendars/{planta}/``: el calendario versionado de cada planta."""

    entity = "production_calendar"
    action_params = {"retrieve": frozenset({"version"}), "windows": frozenset({"from", "to"})}

    def plant(self, pk: str) -> Plant:
        return self.find(self.visible_plants(), pk)  # type: ignore[no-any-return]

    def list(self, request: Request) -> Response:
        plants = self.visible_plants().order_by("name")
        versions = dict(
            ProductionCalendar.objects.filter(plant__in=plants).values_list("plant_id", "version")
        )

        def render(plant: Plant) -> dict[str, Any]:
            return {
                "plant": {"id": str(plant.pk), "code": plant.code, "name": plant.name},
                "timezone": plant.timezone,
                "version": versions.get(plant.pk, 0),
            }

        return self.page(plants, render)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        raw = request.query_params.get("version", "")
        version = None
        if raw:
            if not raw.isdigit():
                raise ValidationError({"version": ["Indica un número de versión."]})
            version = int(raw)
        state = calendar_state(plant, version)
        calendar = ProductionCalendar.objects.filter(plant=plant).first()
        shifts = Shift.objects.filter(plant=plant, is_active=True).order_by("start_time")
        breaks = (
            ShiftBreak.objects.filter(pk__in=[b.pk for b in state.breaks])
            .select_related("shift")
            .order_by("shift__start_time", "start_time")
        )
        exceptions = (
            CalendarException.objects.filter(pk__in=[e.pk for e in state.exceptions])
            .select_related("shift")
            .order_by("-date")
        )
        return Response(
            {
                "plant": {"id": str(plant.pk), "code": plant.code, "name": plant.name},
                "timezone": plant.timezone,
                "version": state.version,
                "current_version": calendar.version if calendar else 0,
                "shifts": [
                    {
                        "id": str(s.pk),
                        "code": s.code,
                        "name": s.name,
                        "start_time": s.start_time.strftime("%H:%M"),
                        "end_time": s.end_time.strftime("%H:%M"),
                        "crosses_midnight": s.crosses_midnight,
                    }
                    for s in shifts
                ],
                "breaks": [break_data(b) for b in breaks],
                "exceptions": [exception_data(e) for e in exceptions],
                "capabilities": self.access.capabilities(plant),
            }
        )

    @action(detail=True, methods=["get"])
    def windows(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        start, end = self.range_params(required=True)
        result = windows(plant, start, end)  # type: ignore[arg-type]
        return Response(
            {
                "results": [
                    {
                        "key": w.key,
                        "day": w.day.isoformat(),
                        "shift": w.shift_code,
                        "start": w.start.isoformat(),
                        "end": w.end.isoformat(),
                        "breaks": [[b0.isoformat(), b1.isoformat()] for b0, b1 in w.breaks],
                    }
                    for w in result
                ]
            }
        )

    @action(detail=True, methods=["post"])
    def breaks(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = self.parse(BreakSerializer)
        shift = self.ref(Shift, data["shift"], "shift", plant=plant)
        brk = services.add_break(
            request._request,
            self.access,
            plant,
            shift=shift,  # type: ignore[arg-type]
            name=data["name"],
            start_time=data["start_time"],
            minutes=data["minutes"],
        )
        return Response(break_data(brk), status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def exceptions(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = self.parse(ExceptionSerializer)
        shift = self.ref(Shift, data.get("shift"), "shift", plant=plant)
        exc = services.add_exception(
            request._request,
            self.access,
            plant,
            day=data["date"],
            kind=data["kind"],
            shift=shift,
            start_time=data.get("start_time"),
            end_time=data.get("end_time"),
            name=data["name"],
        )
        return Response(exception_data(exc), status.HTTP_201_CREATED)


class CalendarRowViewSet(DowntimeViewSet):
    """Retirar un descanso o una excepción: sube la versión del calendario."""

    entity = "production_calendar"
    model_class: ClassVar[type[Model]] = ShiftBreak

    def remove(self, request: Request, pk: str | None = None) -> Response:
        queryset = self.model_class.objects.filter(  # type: ignore[attr-defined]
            calendar__plant__in=self.visible_plants()
        )
        row = self.find(queryset, pk or "")
        if self.model_class is ShiftBreak:
            version = services.remove_break(request._request, self.access, row)
        else:
            version = services.remove_exception(request._request, self.access, row)
        return Response({"id": str(row.pk), "removed_in": version})


class BreakRowViewSet(CalendarRowViewSet):
    model_class = ShiftBreak


class ExceptionRowViewSet(CalendarRowViewSet):
    model_class = CalendarException
