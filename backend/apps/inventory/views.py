"""API v1 de inventario operativo, consumos y trazabilidad (Sprint 08).

Las vistas validan el formato y delegan en ``services``. Fuera del alcance: 404. Visible sin el
permiso de la acción: 403, auditado como ``inventory.denied``. Una referencia ajena en el cuerpo
responde 400 neutral. Movimientos y consumos exigen ``Idempotency-Key``. Ningún endpoint lee ni
escribe PLC, OPC UA, Modbus o SCADA.
"""

import csv
import io
import uuid
from typing import Any, ClassVar

from django.db.models import Model, Q, QuerySet, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.assets.models import Equipment
from apps.catalog.models import Material, Product, ThirdParty
from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.execution import idempotency
from apps.execution.models import Batch, ProductionRun
from apps.organization.models import Company, Plant, ProductionLine

from . import access as perms
from . import services
from .access import InventoryAccess, get_access
from .audit import audit, audit_denied
from .models import (
    InventoryBalance,
    InventoryLot,
    InventoryMovement,
    LocationKind,
    LotStatus,
    MaterialConsumption,
    MovementType,
    StationType,
    StorageLocation,
    TransferRoute,
)
from .serializers import (
    CommentSerializer,
    ConsumeSerializer,
    LocationSerializer,
    LotStatusSerializer,
    MoveSerializer,
    PolicySerializer,
    ReasonSerializer,
    RouteSerializer,
    StationTypeSerializer,
    balance_data,
    consumption_data,
    location_data,
    lot_data,
    movement_data,
    policy_data,
    route_data,
    station_type_data,
)

PAGE = frozenset({"page", "page_size"})
Action = services.Action


class InventoryViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    """Base: sesión, permisos, parámetros estrictos y auditoría de rechazos."""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "put", "head", "options"]

    model: ClassVar[type[Model]]
    entity: ClassVar[str] = ""
    list_params: ClassVar[frozenset[str]] = PAGE
    action_params: ClassVar[dict[str, frozenset[str]]] = {}

    @property
    def access(self) -> InventoryAccess:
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
        if not self.access.can_view_any() and not self.allow_without_view():
            raise PermissionDenied()

    def allow_without_view(self) -> bool:
        return False

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.InventoryDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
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

    def parse(self, serializer_class: Any, *, partial: bool = False) -> dict[str, Any]:
        data = self.request.data
        if not hasattr(data, "keys"):
            raise ValidationError({"non_field_errors": ["Envía un objeto JSON."]})
        serializer = serializer_class(
            data=data, partial=partial, context=self.get_serializer_context()
        )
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

    def visible_plants(self, perms_: tuple[str, ...] = perms.READERS) -> QuerySet[Plant]:
        return Plant.objects.filter(self.access.plants_q(perms_))

    def plant_param(self, *perms_: str) -> Plant | None:
        plant_id = self.uuid_param("plant")
        if plant_id is None:
            return None
        plant = self.visible_plants(perms_ or perms.READERS).filter(pk=plant_id).first()
        if plant is None:
            raise ValidationError({"plant": [services.NOT_VISIBLE]})
        return plant

    def body_plant(self, plant_id: Any, *perms_: str) -> Plant:
        plant = (
            self.visible_plants(perms_ or perms.READERS)
            .select_related("company")
            .filter(pk=plant_id)
            .first()
        )
        if plant is None:
            raise ValidationError({"plant": [services.NOT_VISIBLE]})
        return plant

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
        return idempotency.run(self.request, f"inventory.{operation}", resource, perform)


# --- Política ------------------------------------------------------------------------------------


class PolicyViewSet(InventoryViewSet):
    model = Plant
    entity = "inventory_policy"

    def allow_without_view(self) -> bool:
        return self.access.authz.has_perm(perms.MANAGE_POLICY)

    def plant(self, pk: str) -> Plant:
        plants = Plant.objects.filter(
            self.access.plants_q((*perms.READERS, perms.MANAGE_POLICY, perms.TRACE))
        )
        return self.find(plants.select_related("company"), pk)  # type: ignore[no-any-return]

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = policy_data(services.policy_for(plant))
        data["capabilities"] = self.access.capabilities(plant)
        return Response(data)

    def update(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = self.parse(PolicySerializer)
        policy = services.save_policy(request._request, self.access, plant, data)
        return Response(policy_data(policy))


# --- Tipos de estación -----------------------------------------------------------------------------


class StationTypeViewSet(InventoryViewSet):
    model = StationType
    entity = "station_type"
    list_params = PAGE | {"company", "active"}

    def allow_without_view(self) -> bool:
        return bool(self.access.companies_with(perms.MANAGE_STATION_TYPES))

    def base_queryset(self) -> QuerySet[StationType]:
        if self.access.is_superuser:
            return StationType.objects.all()
        companies = set(self.visible_plants().values_list("company_id", flat=True))
        companies |= self.access.companies_with(perms.MANAGE_STATION_TYPES)
        return StationType.objects.filter(company_id__in=companies)

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        company = self.uuid_param("company")
        if company is not None:
            queryset = queryset.filter(company_id=company)
        active = self.choice_param("active", ["true", "false"])
        if active is not None:
            queryset = queryset.filter(is_active=active == "true")
        return self.page(queryset.order_by("code"), station_type_data)

    def create(self, request: Request) -> Response:
        data = self.parse(StationTypeSerializer)
        for name in ("company", "code", "name"):
            if not data.get(name):
                raise ValidationError({name: ["Este campo es requerido."]})
        companies = Company.objects.all()
        if not self.access.is_superuser:
            companies = companies.filter(
                Q(pk__in=self.visible_plants().values("company_id"))
                | Q(pk__in=self.access.companies_with(perms.MANAGE_STATION_TYPES))
            )
        company = self.ref(Company, data.pop("company"), "company", pk__in=companies)
        item = StationType(company=company)
        services.save_station_type(request._request, self.access, item, data)
        return Response(station_type_data(item), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")
        data = self.parse(StationTypeSerializer)
        data.pop("company", None)
        services.save_station_type(request._request, self.access, item, data)
        return Response(station_type_data(item))


# --- Ubicaciones -----------------------------------------------------------------------------------


def _levels(locations: list[StorageLocation]) -> dict[uuid.UUID, Any]:
    rows = (
        InventoryBalance.objects.filter(location__in=locations)
        .exclude(quantity=0)
        .values("location_id")
        .annotate(total=Sum("quantity"))
    )
    return {row["location_id"]: services.fixed(row["total"]) for row in rows}


class LocationViewSet(InventoryViewSet):
    model = StorageLocation
    entity = "storage_location"
    list_params = PAGE | {"plant", "kind", "line", "active", "material", "search"}

    def base_queryset(self) -> QuerySet[StorageLocation]:
        return StorageLocation.objects.select_related(
            "plant", "line", "equipment__storage_capacity_uom", "assigned_material"
        ).filter(self.access.visible_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        material = self.uuid_param("material")
        if material is not None:
            queryset = queryset.filter(assigned_material_id=material)
        kind = self.choice_param("kind", LocationKind.values)
        if kind:
            queryset = queryset.filter(kind=kind)
        active = self.choice_param("active", ["true", "false"])
        if active is not None:
            queryset = queryset.filter(is_active=active == "true")
        text = request.query_params.get("search", "").strip()[:100]
        if text:
            queryset = queryset.filter(Q(code__icontains=text) | Q(name__icontains=text))
        page = self.paginate_queryset(queryset.order_by("plant__code", "code"))
        items = list(page or [])
        levels = _levels(items)
        return self.get_paginated_response(
            [location_data(i, level=levels.get(i.pk, "0.000000")) for i in items]
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")
        balances = (
            InventoryBalance.objects.select_related(
                "location", "lot__material__base_uom", "lot__product__base_uom", "lot__owner"
            )
            .filter(location=item)
            .exclude(quantity=0)
            .order_by("lot__lot_code")
        )
        data = location_data(item, level=_levels([item]).get(item.pk, "0.000000"))
        data["balances"] = [balance_data(b) for b in balances[:200]]
        data["capabilities"] = self.access.capabilities(item.plant)
        return Response(data)

    def _resolve(self, plant: Plant, data: dict[str, Any]) -> dict[str, Any]:
        changes = {k: v for k, v in data.items() if k != "plant"}
        if "line" in changes:
            changes["line"] = self.ref(ProductionLine, changes["line"], "line", plant=plant)
        if "equipment" in changes:
            changes["equipment"] = self.ref(
                Equipment, changes["equipment"], "equipment", plant=plant
            )
        if "assigned_material" in changes:
            changes["assigned_material"] = self.ref(
                Material,
                changes["assigned_material"],
                "assigned_material",
                company_id=plant.company_id,
            )
        return changes

    def create(self, request: Request) -> Response:
        data = self.parse(LocationSerializer)
        for name in ("plant", "code", "name", "kind"):
            if not data.get(name):
                raise ValidationError({name: ["Este campo es requerido."]})
        plant = self.body_plant(data["plant"])
        item = StorageLocation(plant=plant, company_id=plant.company_id)
        services.save_location(request._request, self.access, item, self._resolve(plant, data))
        fresh = self.base_queryset().get(pk=item.pk)
        return Response(location_data(fresh, level="0.000000"), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")
        data = self.parse(LocationSerializer)
        if "kind" in data and data["kind"] != item.kind:
            raise ValidationError({"kind": ["El tipo de una ubicación no cambia."]})
        services.save_location(request._request, self.access, item, self._resolve(item.plant, data))
        fresh = self.base_queryset().get(pk=item.pk)
        return Response(location_data(fresh, level=_levels([fresh]).get(fresh.pk, "0.000000")))


class RouteViewSet(InventoryViewSet):
    model = TransferRoute
    entity = "transfer_route"
    list_params = PAGE | {"plant", "source", "target"}

    def base_queryset(self) -> QuerySet[TransferRoute]:
        return TransferRoute.objects.select_related("plant", "source", "target").filter(
            self.access.visible_q()
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "source", "target"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        return self.page(queryset.order_by("source__code", "target__code"), route_data)

    def create(self, request: Request) -> Response:
        data = self.parse(RouteSerializer)
        for name in ("plant", "source", "target"):
            if not data.get(name):
                raise ValidationError({name: ["Este campo es requerido."]})
        plant = self.body_plant(data["plant"])
        changes = {
            "source": self.ref(StorageLocation, data["source"], "source", plant=plant),
            "target": self.ref(StorageLocation, data["target"], "target", plant=plant),
            "is_enabled": data.get("is_enabled", True),
        }
        item = TransferRoute(plant=plant, company_id=plant.company_id)
        services.save_route(request._request, self.access, item, changes)
        return Response(route_data(item), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")
        data = self.parse(RouteSerializer)
        if set(data) - {"is_enabled"}:
            raise ValidationError({"non_field_errors": ["Solo se habilita o deshabilita la ruta."]})
        services.save_route(request._request, self.access, item, data)
        return Response(route_data(item))


# --- Lotes y saldos --------------------------------------------------------------------------------


def _lot_queryset() -> QuerySet[InventoryLot]:
    return InventoryLot.objects.select_related(
        "material__base_uom", "product__base_uom", "owner", "source_batch"
    )


class LotViewSet(InventoryViewSet):
    model = InventoryLot
    entity = "inventory_lot"
    list_params = PAGE | {"company", "material", "product", "status", "owner", "q", "search"}
    action_params: ClassVar[dict[str, frozenset[str]]] = {"scan": frozenset({"plant", "code"})}

    def companies(self) -> set[uuid.UUID]:
        return set(self.visible_plants().values_list("company_id", flat=True))

    def base_queryset(self) -> QuerySet[InventoryLot]:
        queryset = _lot_queryset()
        if self.access.is_superuser:
            return queryset
        return queryset.filter(company_id__in=self.companies())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("company", "material", "product", "owner"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        state = self.choice_param("status", LotStatus.values)
        if state:
            queryset = queryset.filter(status=state)
        text = (request.query_params.get("q") or request.query_params.get("search", "")).strip()[
            :60
        ]
        if text:
            queryset = queryset.filter(lot_code__icontains=text)
        return self.page(queryset.order_by("lot_code", "id"), lot_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        lot = self.find(self.base_queryset(), pk or "")
        data = lot_data(lot)
        balances = (
            InventoryBalance.objects.select_related("location", "lot")
            .filter(lot=lot)
            .filter(self.access.visible_q())
            .exclude(quantity=0)
            .order_by("location__code")
        )
        data["balances"] = [
            {
                "location": {"id": str(b.location_id), "code": b.location.code},
                "plant": str(b.plant_id),
                "quantity": services.fixed(b.quantity),
            }
            for b in balances[:200]
        ]
        return Response(data)

    @action(detail=True, methods=["post"], url_path="set-status")
    def set_status(self, request: Request, pk: str | None = None) -> Response:
        lot = self.find(self.base_queryset(), pk or "")
        data = self.parse(LotStatusSerializer)
        lot = services.set_lot_status(
            request._request, self.access, lot, data["status"], data["reason"]
        )
        return Response(lot_data(_lot_queryset().get(pk=lot.pk)))

    @action(detail=False, methods=["get"])
    def scan(self, request: Request) -> Response:
        """Etiqueta escaneada: lotes de la empresa con ese código y su saldo en la planta."""
        plant = self.plant_param()
        if plant is None:
            raise ValidationError({"plant": ["Indica la planta."]})
        lots = services.scan(self.access, request.query_params.get("code", ""), plant)
        results = []
        for lot in lots:
            data = lot_data(lot)
            total = InventoryBalance.objects.filter(lot=lot, plant=plant).aggregate(
                t=Sum("quantity")
            )["t"]
            data["plant_balance"] = services.fixed(total or 0)
            data["problems"] = services.lot_problems(lot, plant)
            results.append(data)
        return Response({"results": results})


class BalanceViewSet(InventoryViewSet):
    model = InventoryBalance
    entity = "inventory_balance"
    list_params = PAGE | {"plant", "location", "lot", "material", "product", "kind", "zero"}

    def list(self, request: Request) -> Response:
        queryset = InventoryBalance.objects.select_related(
            "location",
            "lot__material__base_uom",
            "lot__product__base_uom",
            "lot__owner",
            "lot__source_batch",
        ).filter(self.access.visible_q())
        for name in ("plant", "location", "lot"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        for name in ("material", "product"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"lot__{name}_id": value})
        kind = self.choice_param("kind", LocationKind.values)
        if kind:
            queryset = queryset.filter(location__kind=kind)
        if self.choice_param("zero", ["true", "false"]) != "true":
            queryset = queryset.exclude(quantity=0)
        return self.page(queryset.order_by("location__code", "lot__lot_code", "id"), balance_data)


# --- Movimientos -----------------------------------------------------------------------------------


def _movement_queryset() -> QuerySet[InventoryMovement]:
    return InventoryMovement.objects.select_related(
        "lot__material__base_uom",
        "lot__product__base_uom",
        "from_location",
        "to_location",
        "entered_uom",
        "actor",
        "approved_by",
    )


class MovementViewSet(InventoryViewSet):
    model = InventoryMovement
    entity = "inventory_movement"
    list_params = PAGE | {"plant", "lot", "location", "type", "run", "source"}

    def base_queryset(self) -> QuerySet[InventoryMovement]:
        return _movement_queryset().filter(self.access.visible_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "lot", "run"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        location = self.uuid_param("location")
        if location is not None:
            queryset = queryset.filter(Q(from_location_id=location) | Q(to_location_id=location))
        kind = self.choice_param("type", MovementType.values)
        if kind:
            queryset = queryset.filter(movement_type=kind)
        source = self.choice_param("source", ["manual", "hmi_lite", "existing_scada"])
        if source:
            queryset = queryset.filter(source=source)
        return self.page(queryset.order_by("-created_at", "-id"), movement_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(movement_data(self.find(self.base_queryset(), pk or "")))

    def _input(self, plant: Plant, data: dict[str, Any]) -> services.MoveInput:
        company = plant.company_id
        spec = services.LotSpec(
            lot=self.ref(InventoryLot, data.get("lot"), "lot", company_id=company),
            material=self.ref(Material, data.get("material"), "material", company_id=company),
            product=self.ref(Product, data.get("product"), "product", company_id=company),
            lot_code=(data.get("lot_code") or "").strip(),
            owner=self.ref(ThirdParty, data.get("owner"), "owner", company_id=company),
            expiry_date=data.get("expiry_date"),
            source_batch=self.ref(
                Batch, data.get("source_batch"), "source_batch", company_id=company
            ),
        )
        locations = {
            name: self.ref(StorageLocation, data.get(name), name, plant=plant)
            for name in ("from_location", "to_location", "location")
        }
        return services.MoveInput(
            quantity=data["quantity"],
            uom=data["uom"],
            lot=spec,
            from_location=locations["from_location"],
            to_location=locations["to_location"] or locations["location"],
            reason=(data.get("reason") or "").strip(),
            reference=data.get("reference", ""),
        )

    def _record(self, operation: str, perform: Any) -> Response:
        def wrapped() -> Response:
            data = self.parse(MoveSerializer)
            plant = self.body_plant(data["plant"])
            movement = perform(plant, data)
            fresh = _movement_queryset().get(pk=movement.pk)
            return Response(movement_data(fresh), status=status.HTTP_201_CREATED)

        return self.mutate(operation, "movements", wrapped)

    @action(detail=False, methods=["post"])
    def receive(self, request: Request) -> Response:
        def perform(plant: Plant, data: dict[str, Any]) -> InventoryMovement:
            return services.receive(request._request, self.access, plant, self._input(plant, data))

        return self._record("receive", perform)

    def _between(self, kind: str) -> Response:
        request = self.request

        def perform(plant: Plant, data: dict[str, Any]) -> InventoryMovement:
            return services.move(
                request._request, self.access, plant, kind, self._input(plant, data)
            )

        return self._record(kind, perform)

    @action(detail=False, methods=["post"])
    def issue(self, request: Request) -> Response:
        return self._between(MovementType.ISSUE)

    @action(detail=False, methods=["post"])
    def transfer(self, request: Request) -> Response:
        return self._between(MovementType.TRANSFER)

    @action(detail=False, methods=["post"], url_path="return")
    def return_(self, request: Request) -> Response:
        return self._between(MovementType.RETURN)

    def _adjust(self, direction: str) -> Response:
        request = self.request

        def perform(plant: Plant, data: dict[str, Any]) -> InventoryMovement:
            reason = services.clean_reason_text(data.get("reason", ""))
            move = self._input(plant, data)
            move.reason = reason
            location = move.to_location or move.from_location
            move.to_location = location if direction == "in" else None
            move.from_location = location if direction == "out" else None
            return services.adjust(request._request, self.access, plant, direction, move)

        return self._record(f"adjust_{direction}", perform)

    @action(detail=False, methods=["post"], url_path="adjust-in")
    def adjust_in(self, request: Request) -> Response:
        return self._adjust("in")

    @action(detail=False, methods=["post"], url_path="adjust-out")
    def adjust_out(self, request: Request) -> Response:
        return self._adjust("out")

    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: str | None = None) -> Response:
        movement = self.find(self.base_queryset().select_related("plant"), pk or "")

        def wrapped() -> Response:
            data = self.parse(ReasonSerializer)
            reversal = services.reverse_movement(
                request._request, self.access, movement, data["reason"]
            )
            fresh = _movement_queryset().get(pk=reversal.pk)
            return Response(movement_data(fresh), status=status.HTTP_201_CREATED)

        return self.mutate("reverse_movement", str(movement.pk), wrapped)


# --- Consumos --------------------------------------------------------------------------------------


def _consumption_queryset() -> QuerySet[MaterialConsumption]:
    return MaterialConsumption.objects.select_related(
        "material__base_uom",
        "lot",
        "location",
        "entered_uom",
        "station_type",
        "recorded_by",
        "approved_by",
        "plant",
    )


class RunInventoryViewSet(InventoryViewSet):
    """Consumos y conciliación de una ejecución."""

    model = ProductionRun
    entity = "material_consumption"
    action_params: ClassVar[dict[str, frozenset[str]]] = {"consumptions": PAGE | {"pending"}}

    def run(self, pk: str, *, trace: bool = False) -> ProductionRun:
        scope = (
            self.access.visible_q() | self.access.trace_q() if trace else self.access.visible_q()
        )
        runs = ProductionRun.objects.select_related("plant", "line", "batch").filter(scope)
        return self.find(runs, pk)  # type: ignore[no-any-return]

    def allow_without_view(self) -> bool:
        return self.access.authz.has_perm(perms.TRACE)

    def consumptions(self, request: Request, pk: str | None = None) -> Response:
        if request.method == "POST":
            return self.record(request, pk)
        run = self.run(pk or "")
        queryset = _consumption_queryset().filter(run=run)
        if self.choice_param("pending", ["true", "false"]) == "true":
            queryset = queryset.filter(
                requires_validation=True, reverses__isnull=True, validation__isnull=True
            )
        return self.page(queryset.order_by("recorded_at", "id"), consumption_data)

    def record(self, request: Request, pk: str | None) -> Response:
        run = self.run(pk or "")

        def wrapped() -> Response:
            data = self.parse(ConsumeSerializer)
            company = run.company_id
            item = services.record_consumption(
                request._request,
                self.access,
                run,
                services.ConsumptionInput(
                    quantity=data["quantity"],
                    uom=data["uom"],
                    lot=self.ref(InventoryLot, data.get("lot"), "lot", company_id=company),
                    lot_code=(data.get("lot_code") or "").strip(),
                    material=self.ref(
                        Material, data.get("material"), "material", company_id=company
                    ),
                    requirement_line_no=data.get("requirement_line_no"),
                    location=self.ref(
                        StorageLocation, data.get("location"), "location", plant_id=run.plant_id
                    ),
                    cycle_no=data.get("cycle_no"),
                    station_type=self.ref(
                        StationType,
                        data.get("station_type"),
                        "station_type",
                        company_id=company,
                        is_active=True,
                    ),
                    exception_reason=data.get("exception_reason", ""),
                ),
            )
            fresh = _consumption_queryset().get(pk=item.pk)
            return Response(consumption_data(fresh), status=status.HTTP_201_CREATED)

        return self.mutate("consume", str(run.pk), wrapped)

    def reconciliation(self, request: Request, pk: str | None = None) -> Response:
        run = self.run(pk or "", trace=True)
        if not self.access.can(perms.TRACE, run.plant):
            raise services.InventoryDenied("reconciliation", "view", run)
        return Response(services.reconciliation(run))


class ConsumptionViewSet(InventoryViewSet):
    model = MaterialConsumption
    entity = "material_consumption"
    list_params = PAGE | {"plant", "run", "lot", "pending", "source"}

    def base_queryset(self) -> QuerySet[MaterialConsumption]:
        return _consumption_queryset().filter(self.access.visible_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "run", "lot"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        if self.choice_param("pending", ["true", "false"]) == "true":
            queryset = queryset.filter(
                requires_validation=True, reverses__isnull=True, validation__isnull=True
            )
        source = self.choice_param("source", ["manual", "hmi_lite", "existing_scada"])
        if source:
            queryset = queryset.filter(source=source)
        return self.page(queryset.order_by("-recorded_at", "-id"), consumption_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(consumption_data(self.find(self.base_queryset(), pk or "")))

    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")

        def wrapped() -> Response:
            data = self.parse(ReasonSerializer)
            reversal = services.reverse_consumption(
                request._request, self.access, item, data["reason"]
            )
            fresh = _consumption_queryset().get(pk=reversal.pk)
            return Response(consumption_data(fresh), status=status.HTTP_201_CREATED)

        return self.mutate("reverse_consumption", str(item.pk), wrapped)

    @action(detail=True, methods=["post"])
    def validate(self, request: Request, pk: str | None = None) -> Response:
        item = self.find(self.base_queryset(), pk or "")

        def wrapped() -> Response:
            data = self.parse(CommentSerializer)
            services.validate_consumption(
                request._request, self.access, item, data.get("comment", "")
            )
            fresh = _consumption_queryset().get(pk=item.pk)
            return Response(consumption_data(fresh))

        return self.mutate("validate_consumption", str(item.pk), wrapped)


# --- Trazabilidad ----------------------------------------------------------------------------------


class TraceabilityViewSet(InventoryViewSet):
    """Genealogía hacia atrás (``?batch=``) y hacia adelante (``?lot=``) y su exportación."""

    model = InventoryLot
    entity = "traceability"
    action_params: ClassVar[dict[str, frozenset[str]]] = {
        "backward": frozenset({"batch"}),
        "forward": frozenset({"lot"}),
        "export": frozenset({"batch", "lot"}),
    }

    def allow_without_view(self) -> bool:
        return self.access.authz.has_perm(perms.TRACE)

    def trace_plants(self) -> QuerySet[Plant]:
        return self.visible_plants((perms.TRACE,))

    def graph(self) -> tuple[dict[str, Any], Any]:
        batch_id = self.uuid_param("batch")
        lot_id = self.uuid_param("lot")
        if (batch_id is None) == (lot_id is None):
            raise ValidationError({"non_field_errors": ["Indica un lote producido o un lote."]})
        visible = Q(plant__in=self.trace_plants())
        if batch_id is not None:
            readable = self.visible_plants((*perms.READERS, perms.TRACE))
            batch = self.find(
                Batch.objects.select_related("product").filter(plant__in=readable),
                str(batch_id),
            )
            if not self.trace_plants().filter(pk=batch.plant_id).exists():
                raise services.InventoryDenied("traceability", "view", batch)
            return services.backward(batch, visible), batch
        readable_companies = self.visible_plants((*perms.READERS, perms.TRACE)).values("company_id")
        lot = self.find(_lot_queryset().filter(company_id__in=readable_companies), str(lot_id))
        if not self.trace_plants().filter(company_id=lot.company_id).exists():
            raise services.InventoryDenied("traceability", "view", lot, company_id=lot.company_id)
        return services.forward(lot, visible), lot

    @action(detail=False, methods=["get"])
    def backward(self, request: Request) -> Response:
        if not request.query_params.get("batch"):
            raise ValidationError({"batch": ["Indica el lote producido."]})
        return Response(self.graph()[0])

    @action(detail=False, methods=["get"])
    def forward(self, request: Request) -> Response:
        if not request.query_params.get("lot"):
            raise ValidationError({"lot": ["Indica el lote."]})
        return Response(self.graph()[0])

    @action(detail=False, methods=["get"])
    def export(self, request: Request) -> HttpResponse:
        graph, root = self.graph()
        plant_id = getattr(root, "plant_id", None)
        allowed = self.visible_plants((perms.EXPORT,))
        if plant_id is not None:
            if not allowed.filter(pk=plant_id).exists():
                raise services.InventoryDenied("traceability", "export", root)
        elif not allowed.filter(company_id=root.company_id).exists():
            raise services.InventoryDenied(
                "traceability", "export", root, company_id=root.company_id
            )
        nodes = {}
        for node in graph["nodes"]:
            key = f"{node['type']}:{node['id']}"
            item = node.get("item") or node.get("product") or {}
            nodes[key] = (node["type"], node["code"], item.get("code", ""))
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "nivel",
                "origen_tipo",
                "origen",
                "origen_item",
                "destino_tipo",
                "destino",
                "destino_item",
                "cantidad",
                "unidad",
            ]
        )
        for edge in graph["edges"]:
            source = nodes.get(edge["from"], ("", "", ""))
            target = nodes.get(edge["to"], ("", "", ""))
            writer.writerow(
                [edge["depth"], *source, *target, edge.get("quantity", ""), edge.get("uom", "")]
            )
        audit(
            request._request,
            Action.TRACEABILITY_EXPORTED,
            root,
            code=getattr(root, "code", "") or getattr(root, "lot_code", ""),
            direction="backward" if isinstance(root, Batch) else "forward",
            edges=len(graph["edges"]),
        )
        response = HttpResponse(
            "\ufeff" + buffer.getvalue(), content_type="text/csv; charset=utf-8"
        )
        name = "trazabilidad.csv"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
