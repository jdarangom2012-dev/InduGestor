"""API v1 de órdenes de producción, numeración, destinos de ejecución y planeación.

Las vistas validan el formato y delegan en ``services``. Fuera del alcance: 404. Visible sin el
permiso de la acción: 403, auditado como ``orders.denied``. La bandeja de salida solo se consulta:
ningún endpoint transmite al SCADA, a HMI Lite ni a un PLC.
"""

import uuid
from datetime import datetime
from typing import Any, ClassVar

from django.db.models import Model, Prefetch, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_datetime
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.organization.models import Company, Plant, ProductionLine

from . import access as perms
from . import services
from .access import OrdersAccess, get_access
from .audit import audit_denied
from .models import (
    ERP_ORIGINS,
    ExecutionOutbox,
    ExecutionRoute,
    OrderNumberSequence,
    OrderStatus,
    Origin,
    PlanningConstraint,
    ProductionOrder,
    SequenceScope,
    SequenceStatus,
)
from .serializers import (
    ConstraintSerializer,
    OrderCreateSerializer,
    OrderUpdateSerializer,
    ReasonSerializer,
    RescheduleSerializer,
    RouteSerializer,
    SequenceCloneSerializer,
    SequenceUpdateSerializer,
    SequenceWriteSerializer,
    SplitSerializer,
    constraint_data,
    history_data,
    order_data,
    outbox_data,
    requirement_data,
    route_data,
    sequence_data,
)

PAGE = frozenset({"page", "page_size"})
MAX_RANGE_DAYS = 92


def parse_moment(name: str, value: str) -> datetime:
    parsed = parse_datetime(value)
    if parsed is None or parsed.tzinfo is None:
        raise ValidationError({name: ["Usa fecha y hora ISO 8601 con zona horaria."]})
    return parsed


class OrdersViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    """Base: sesión, permisos, parámetros estrictos y auditoría de rechazos."""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    model: ClassVar[type[Model]]
    list_params: ClassVar[frozenset[str]] = PAGE
    action_params: ClassVar[dict[str, frozenset[str]]] = {}

    @property
    def access(self) -> OrdersAccess:
        return get_access(self.request)

    @property
    def entity_type(self) -> str:
        return getattr(self.model, "entity_type", "")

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
        if not self.access.can_view_any():
            raise PermissionDenied()

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.OrdersDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
                "orders.denied",
                getattr(exc, "entity_type", "") or self.entity_type,
                getattr(exc, "operation", self.action or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                plant_id=getattr(exc, "plant_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)

    def visible_q(self) -> Q:
        return self.access.visible_q()

    def base_queryset(self) -> QuerySet[Any]:
        return self.model._default_manager.filter(self.visible_q())

    def get_object(self) -> Any:
        return self.find(self.base_queryset(), self.kwargs.get("pk", ""))

    @staticmethod
    def find(queryset: QuerySet[Any], pk: str) -> Any:
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        return get_object_or_404(queryset, pk=pk)

    def parse(self, serializer_class: Any, **context: Any) -> dict[str, Any]:
        data = self.request.data
        if not hasattr(data, "keys"):
            raise ValidationError({"non_field_errors": ["Envía un objeto JSON."]})
        serializer = serializer_class(
            data=data, context={**self.get_serializer_context(), **context}
        )
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def reason(self) -> str:
        return str(self.parse(ReasonSerializer)["reason"])

    def page(self, queryset: QuerySet[Any], render: Any) -> Response:
        items = self.paginate_queryset(queryset)
        return self.get_paginated_response([render(item) for item in items or []])

    def require_any(self, perm: str, operation: str) -> None:
        if not self.access.authz.has_perm(perm):
            raise services.OrdersDenied(self.entity_type, operation)

    def uuid_param(self, name: str) -> uuid.UUID | None:
        value = self.request.query_params.get(name, "")
        return parse_uuid(name, value) if value else None


# --- Órdenes ------------------------------------------------------------------------------------

ORDER_FILTERS = frozenset(
    {"plant", "line", "product", "status", "origin", "search", "from", "to", "ordering"}
)
ORDERING = {
    "planned_start": "planned_start",
    "priority": "priority",
    "order_no": "order_no",
    "created_at": "created_at",
    "status": "status",
}


class ProductionOrderViewSet(OrdersViewSet):
    model = ProductionOrder
    list_params = PAGE | ORDER_FILTERS
    action_params: ClassVar[dict[str, frozenset[str]]] = {"history": PAGE}

    def base_queryset(self) -> QuerySet[Any]:
        return (
            ProductionOrder.objects.filter(self.visible_q())
            .select_related(
                "company",
                "plant",
                "product",
                "uom",
                "line",
                "recipe_version__recipe",
                "created_by",
                "updated_by",
                "released_by",
                "deviation_accepted_by",
            )
            .prefetch_related(
                Prefetch("outbox", queryset=ExecutionOutbox.objects.order_by("-created_at"))
            )
        )

    def render(self, order: ProductionOrder, *, detail: bool = False) -> dict[str, Any]:
        return services_data(order, self.access, detail)

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        params = request.query_params
        for name in ("plant", "line", "product"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        for name, choices in (("status", OrderStatus), ("origin", Origin)):
            if params.get(name):
                values = params[name].split(",")
                if any(v not in choices.values for v in values):
                    raise ValidationError({name: [f"Usa: {', '.join(choices.values)}."]})
                queryset = queryset.filter(**{f"{name}__in": values})
        if params.get("from"):
            queryset = queryset.filter(planned_end__gte=parse_moment("from", params["from"]))
        if params.get("to"):
            queryset = queryset.filter(planned_start__lte=parse_moment("to", params["to"]))
        term = params.get("search", "").strip()
        if term:
            if len(term) > 100:
                raise ValidationError({"search": ["Máximo 100 caracteres."]})
            queryset = queryset.filter(
                Q(order_no__icontains=term)
                | Q(external_no__icontains=term)
                | Q(product__code__icontains=term)
            )
        order = []
        for raw in [r for r in params.get("ordering", "").split(",") if r.strip()]:
            key = raw.strip().removeprefix("-")
            if key not in ORDERING:
                raise ValidationError({"ordering": [f"Usa: {', '.join(sorted(ORDERING))}."]})
            order.append(("-" if raw.strip().startswith("-") else "") + ORDERING[key])
        queryset = queryset.order_by(*(order or ["-created_at"]), "id")
        return self.page(queryset, lambda o: self.render(o))

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(self.render(self.get_object(), detail=True))

    def respond(self, order: ProductionOrder, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.find(self.base_queryset(), str(order.pk))
        return Response(self.render(fresh, detail=True), status=code)

    def create(self, request: Request) -> Response:
        self.require_any(perms.CREATE, "create")
        data = self.parse(OrderCreateSerializer)
        order = services.create_manual(request._request, self.access, services.OrderInput(**data))
        return self.respond(order, status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        data = self.parse(OrderUpdateSerializer, order=order)
        return self.respond(services.update_order(request._request, self.access, order, data))

    @action(detail=True, methods=["post"])
    def validate(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        self.parse(_Empty)
        return self.respond(services.plan(request._request, self.access, order))

    @action(detail=True, methods=["post"])
    def release(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        self.parse(_Empty)
        return self.respond(services.release(request._request, self.access, order))

    @action(detail=True, methods=["post"], url_path="accept-deviation")
    def accept_deviation(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        reason = self.reason()
        return self.respond(services.accept_deviation(request._request, self.access, order, reason))

    @action(detail=True, methods=["post"])
    def hold(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        return self.respond(services.hold(request._request, self.access, order, self.reason()))

    @action(detail=True, methods=["post"])
    def resume(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        return self.respond(services.resume(request._request, self.access, order, self.reason()))

    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        return self.respond(services.cancel(request._request, self.access, order, self.reason()))

    @action(detail=True, methods=["post"])
    def reschedule(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        data = self.parse(RescheduleSerializer, order=order)
        reason = data.pop("reason")
        return self.respond(services.reschedule(request._request, self.access, order, data, reason))

    @action(detail=True, methods=["post"])
    def split(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        data = self.parse(SplitSerializer, order=order)
        parts = [services.SplitPart(**part) for part in data["parts"]]
        children = services.split(request._request, self.access, order, parts, data["reason"])
        fresh = self.find(self.base_queryset(), str(order.pk))
        rendered = [self.render(self.find(self.base_queryset(), str(c.pk))) for c in children]
        return Response(
            {"order": self.render(fresh, detail=True), "children": rendered},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    def requirements(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        items = order.requirements.select_related("material", "uom", "location").order_by("line_no")
        return Response(
            {
                "order": str(order.pk),
                "source": "imported" if order.origin in ERP_ORIGINS else "recipe",
                "deviation": {
                    "status": order.deviation_status,
                    "differences": order.deviation_summary,
                },
                "results": [requirement_data(item) for item in items],
            }
        )

    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str | None = None) -> Response:
        order = self.get_object()
        queryset = order.history.select_related("actor").order_by("-created_at", "-id")
        return self.page(queryset, history_data)

    @action(detail=True, methods=["get"], url_path="execution-message")
    def execution_message(self, request: Request, pk: str | None = None) -> Response:
        """Contrato canónico registrado al liberar. No se transmite en el Sprint 06."""
        order = self.get_object()
        message = order.outbox.order_by("-created_at").first()
        if message is None:
            return Response(
                {
                    "code": "no_execution_message",
                    "message": "La orden no tiene mensaje de ejecución: no está liberada o la "
                    "planta no tiene destino de ejecución configurado.",
                    "fields": {},
                },
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(outbox_data(message))


class _Empty(ReasonSerializer):
    """Cuerpo vacío: cualquier campo responde 400."""

    reason = None  # type: ignore[assignment]


def services_data(order: ProductionOrder, access: OrdersAccess, detail: bool) -> dict[str, Any]:
    data = order_data(order, access, detail=detail)
    if detail and order.status in (OrderStatus.DRAFT, OrderStatus.PLANNED):
        data["readiness"] = services.readiness(order, release=order.status == OrderStatus.PLANNED)
    return data


# --- Cola y conflictos ---------------------------------------------------------------------------


class LineQueueViewSet(OrdersViewSet):
    """Órdenes liberadas o en proceso de una línea, por prioridad e inicio planeado."""

    model = ProductionOrder
    action_params: ClassVar[dict[str, frozenset[str]]] = {"queue": PAGE}

    def queue(self, request: Request, pk: str | None = None) -> Response:
        lines = ProductionLine.objects.filter(
            plant__in=Plant.objects.filter(self.access.plants_q())
        )
        line = self.find(lines, pk or "")
        queryset = (
            ProductionOrder.objects.filter(self.visible_q())
            .filter(line=line, status__in=(OrderStatus.RELEASED, OrderStatus.IN_PROGRESS))
            .select_related("company", "plant", "product", "uom", "line", "recipe_version__recipe")
            .prefetch_related("outbox")
            .order_by("priority", "planned_start", "order_no", "id")
        )
        # Sprint 09 (ADR-0005): aviso de reglas de secuencia que hoy impedirían iniciar.
        from apps.quality.services import sequence_warnings

        warnings: dict[Any, list[dict[str, Any]]] = {}

        def render(order: ProductionOrder) -> dict[str, Any]:
            recipe = order.recipe_version.recipe_id if order.recipe_version_id else None
            if recipe not in warnings:
                warnings[recipe] = sequence_warnings(line, recipe)
            return order_data(order, self.access) | {"sequence_warnings": warnings[recipe]}

        return self.page(queryset, render)


class ConflictsViewSet(OrdersViewSet):
    model = ProductionOrder
    action_params: ClassVar[dict[str, frozenset[str]]] = {
        "conflicts": frozenset({"plant", "line", "from", "to"})
    }

    def conflicts(self, request: Request) -> Response:
        params = request.query_params
        plant_id = self.uuid_param("plant")
        if plant_id is None:
            raise ValidationError({"plant": ["Este parámetro es obligatorio."]})
        plant = self.find(Plant.objects.filter(self.access.plants_q()), str(plant_id))
        start = parse_moment("from", params["from"]) if params.get("from") else None
        end = parse_moment("to", params["to"]) if params.get("to") else None
        if start is None or end is None:
            raise ValidationError({"from": ["Indica from y to."]})
        if end <= start or (end - start).days > MAX_RANGE_DAYS:
            raise ValidationError({"to": [f"Rango de 1 a {MAX_RANGE_DAYS} días."]})
        orders = ProductionOrder.objects.filter(
            plant=plant,
            line__isnull=False,
            status__in=services.SCHEDULED + (OrderStatus.DRAFT,),
            planned_start__lt=end,
            planned_end__gt=start,
        ).select_related("uom")
        line_id = self.uuid_param("line")
        if line_id is not None:
            orders = orders.filter(line_id=line_id)
        found: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for order in orders.order_by("planned_start", "id")[:500]:
            for item in services.order_conflicts(order):
                if item["kind"] == "overlap":
                    pair = tuple(sorted((item["order"], item["other_order"])))
                    if pair in seen:
                        continue
                    seen.add(pair)  # type: ignore[arg-type]
                found.append(item)
        return Response({"plant": str(plant.pk), "results": found, "count": len(found)})


# --- Secuencias ---------------------------------------------------------------------------------


class SequenceViewSet(OrdersViewSet):
    model = OrderNumberSequence
    list_params = PAGE | {"company", "plant", "status", "scope"}

    def base_queryset(self) -> QuerySet[Any]:
        return OrderNumberSequence.objects.filter(self.access.sequences_q()).select_related(
            "company", "plant"
        )

    def render(self, item: OrderNumberSequence) -> dict[str, Any]:
        return sequence_data(item, self.access)

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("company", "plant"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        for name, choices in (("status", SequenceStatus), ("scope", SequenceScope)):
            value = request.query_params.get(name)
            if value:
                if value not in choices.values:
                    raise ValidationError({name: [f"Usa: {', '.join(choices.values)}."]})
                queryset = queryset.filter(**{name: value})
        return self.page(
            queryset.order_by("company__code", "prefix", "-created_at", "id"), self.render
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(self.render(self.get_object()))

    def respond(self, item: OrderNumberSequence, code: int = status.HTTP_200_OK) -> Response:
        fresh = OrderNumberSequence.objects.select_related("company", "plant").get(pk=item.pk)
        return Response(self.render(fresh), status=code)

    def create(self, request: Request) -> Response:
        data = self.parse(SequenceWriteSerializer)
        plant = data.pop("plant", None)
        company_id = data.pop("company", None)
        if plant is not None:
            if company_id is not None and company_id != plant.company_id:
                raise ValidationError({"company": [services.NOT_VISIBLE]})
            company_id = plant.company_id
        elif company_id is None:
            raise ValidationError({"company": ["Indica la empresa o la planta."]})
        elif (
            not Company.objects.filter(pk=company_id)
            .filter(pk__in=Plant.objects.filter(self.access.plants_q()).values("company_id"))
            .exists()
        ):
            raise ValidationError({"company": [services.NOT_VISIBLE]})
        sequence = services.create_sequence(
            request._request, self.access, company_id=company_id, plant=plant, data=data
        )
        return self.respond(sequence, status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        sequence = self.get_object()
        data = self.parse(SequenceUpdateSerializer)
        if not data:
            raise ValidationError({"non_field_errors": ["No hay cambios."]})
        return self.respond(services.update_sequence(request._request, self.access, sequence, data))

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        sequence = self.get_object()
        reason = self.reason()
        return self.respond(
            services.activate_sequence(request._request, self.access, sequence, reason)
        )

    @action(detail=True, methods=["post"])
    def retire(self, request: Request, pk: str | None = None) -> Response:
        sequence = self.get_object()
        reason = self.reason()
        return self.respond(
            services.retire_sequence(request._request, self.access, sequence, reason)
        )

    @action(detail=True, methods=["post"])
    def clone(self, request: Request, pk: str | None = None) -> Response:
        source = self.get_object()
        given = "plant" in getattr(request.data, "keys", list)()
        data = self.parse(SequenceCloneSerializer)
        plant = data.pop("plant", None)
        if plant is not None and plant.company_id != source.company_id:
            raise ValidationError({"plant": [services.NOT_VISIBLE]})
        sequence = services.clone_sequence(
            request._request, self.access, source, data, plant, given
        )
        return self.respond(sequence, status.HTTP_201_CREATED)


# --- Destinos de ejecución y restricciones --------------------------------------------------------


class RouteViewSet(OrdersViewSet):
    model = ExecutionRoute
    list_params = PAGE | {"plant"}

    def base_queryset(self) -> QuerySet[Any]:
        return ExecutionRoute.objects.filter(self.visible_q()).select_related("plant", "line")

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        plant = self.uuid_param("plant")
        if plant is not None:
            queryset = queryset.filter(plant_id=plant)
        return self.page(queryset.order_by("plant__code", "line__code", "id"), route_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(route_data(self.get_object()))

    def create(self, request: Request) -> Response:
        self.require_any(perms.MANAGE_PLANNING, "create")
        data = self.parse(RouteSerializer)
        plant = data.pop("plant")
        route = ExecutionRoute(company_id=plant.company_id, plant=plant)
        route = services.save_route(request._request, self.access, route, data)
        return Response(route_data(route), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        route = self.get_object()
        data = self.parse(RouteSerializer, plant=route.plant)
        if data.pop("plant").pk != route.plant_id:
            raise ValidationError({"plant": ["La planta del destino no cambia."]})
        route = services.save_route(request._request, self.access, route, data)
        return Response(route_data(route))

    def destroy(self, request: Request, pk: str | None = None) -> Response:
        services.delete_route(request._request, self.access, self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConstraintViewSet(OrdersViewSet):
    model = PlanningConstraint
    list_params = PAGE | {"plant", "line", "is_active"}

    def base_queryset(self) -> QuerySet[Any]:
        return PlanningConstraint.objects.filter(self.visible_q()).select_related(
            "plant", "line", "capacity_uom"
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        if request.query_params.get("is_active"):
            from apps.catalog.views import parse_bool

            queryset = queryset.filter(
                is_active=parse_bool("is_active", request.query_params["is_active"])
            )
        return self.page(queryset.order_by("starts_at", "id"), constraint_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(constraint_data(self.get_object()))

    def create(self, request: Request) -> Response:
        self.require_any(perms.MANAGE_PLANNING, "create")
        data = self.parse(ConstraintSerializer)
        line = data["line"]
        item = PlanningConstraint(company_id=line.plant.company_id, plant=line.plant)
        item = services.save_constraint(request._request, self.access, item, data)
        return Response(constraint_data(item), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        item = self.get_object()
        serializer = ConstraintSerializer(
            item, data=request.data, partial=True, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        if "line" in data and data["line"].plant_id != item.plant_id:
            raise ValidationError({"line": [services.NOT_VISIBLE]})
        item = services.save_constraint(request._request, self.access, item, data)
        return Response(constraint_data(item))
