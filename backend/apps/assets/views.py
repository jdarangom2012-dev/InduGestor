"""API v1 de recursos industriales (``/api/v1/assets/``).

Las vistas validan el formato y delegan en ``services`` (escrituras), ``configuration``
(validación y snapshot) y ``access`` (visibilidad). Fuera del alcance: 404. Visible sin
permiso: 403, auditado como ``assets.denied``. No hay DELETE ni edición de snapshots.
"""

import uuid
from typing import Any, ClassVar

from django.db.models import Model, Q, QuerySet
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import history_page, parse_bool, parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.organization.models import Plant
from apps.organization.scope import get_scope

from . import access as perms
from . import configuration, services
from .access import AssetsAccess, get_access
from .audit import audit_denied
from .models import (
    AssociationRole,
    Criticality,
    DeviceDefinition,
    DeviceStatus,
    EdgeNodeDefinition,
    Equipment,
    EquipmentDeviceAssociation,
    EquipmentStateDefinition,
    EquipmentStatus,
    EquipmentType,
    EquipmentTypeCapability,
    LogicalSignal,
    NodeStatus,
    PlannedDriver,
    PlantConfiguration,
    PlantConfigurationVersion,
    SignalPurpose,
    SignalStateMapping,
    SignalType,
)
from .serializers import (
    NOT_VISIBLE,
    AssociationSerializer,
    CapabilitiesSerializer,
    DeviceSerializer,
    EdgeNodeSerializer,
    EmptySerializer,
    EquipmentSerializer,
    EquipmentTypeSerializer,
    LogicalSignalSerializer,
    PublishSerializer,
    ReasonSerializer,
    StateDefinitionSerializer,
    StateMappingSerializer,
    TransitionSerializer,
    TypeCapabilitySerializer,
    VersionDetailSerializer,
    VersionSerializer,
    equipment_ref,
    location,
    value_body,
)

PAGE = frozenset({"page", "page_size"})
LIST = PAGE | {"search", "ordering"}


def parse_choice(name: str, value: str, choices: Any) -> str:
    if value not in choices.values:
        allowed = ", ".join(choices.values)
        raise ValidationError({name: [f"Valor no válido. Usa: {allowed}."]})
    return value


class AssetViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    """Base: sesión, permisos, parámetros estrictos, filtros, orden y auditoría de rechazos."""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    model: ClassVar[type[Model]]
    select: ClassVar[tuple[str, ...]] = ("created_by", "updated_by")
    search_fields: ClassVar[tuple[str, ...]] = ("code", "name")
    ordering_fields: ClassVar[dict[str, str]] = {
        "code": "code",
        "name": "name",
        "created_at": "created_at",
        "updated_at": "updated_at",
    }
    default_ordering: ClassVar[tuple[str, ...]] = ("code",)
    uuid_filters: ClassVar[dict[str, str]] = {}
    choice_filters: ClassVar[dict[str, Any]] = {}
    bool_filters: ClassVar[tuple[str, ...]] = ()
    # Parámetros de consulta permitidos por acción (además de los de ``list``).
    action_params: ClassVar[dict[str, frozenset[str]]] = {"history": PAGE}

    @property
    def access(self) -> AssetsAccess:
        return get_access(self.request)

    @property
    def entity_type(self) -> str:
        return getattr(self.model, "entity_type", "")

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        allowed = self.allowed_params()
        unknown = sorted(set(request.query_params) - allowed)
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        if not self.access.can_view_any():
            raise PermissionDenied()

    def allowed_params(self) -> frozenset[str]:
        if self.action == "list":
            return LIST | set(self.uuid_filters) | set(self.choice_filters) | set(self.bool_filters)
        return self.action_params.get(self.action or "", frozenset())

    def handle_exception(self, exc: Exception) -> Response:
        # Fuera de la transacción de la operación: el registro del rechazo no se revierte.
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.AssetsDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
                getattr(exc, "entity_type", self.entity_type),
                getattr(exc, "operation", self.action or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                plant_id=getattr(exc, "plant_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)

    # --- Consultas -----------------------------------------------------------------------------

    def visible_q(self) -> Q:
        return self.access.visible_q()

    def base_queryset(self) -> QuerySet[Any]:
        return self.model._default_manager.select_related(*self.select).filter(self.visible_q())

    def filter_list(self, queryset: QuerySet[Any]) -> QuerySet[Any]:
        params = self.request.query_params
        for name, lookup in self.uuid_filters.items():
            if params.get(name):
                queryset = queryset.filter(**{lookup: parse_uuid(name, params[name])})
        for name, choices in self.choice_filters.items():
            if params.get(name):
                queryset = queryset.filter(**{name: parse_choice(name, params[name], choices)})
        for name in self.bool_filters:
            if params.get(name):
                queryset = queryset.filter(**{name: parse_bool(name, params[name])})
        term = params.get("search", "").strip()
        if term:
            if len(term) > 100:
                raise ValidationError({"search": ["Máximo 100 caracteres."]})
            condition = Q()
            for field in self.search_fields:
                condition |= Q(**{f"{field}__icontains": term})
            queryset = queryset.filter(condition)
        return queryset.order_by(*self.ordering(params.get("ordering", "")))

    def ordering(self, value: str) -> list[str]:
        if not value:
            return [*self.default_ordering, "id"]
        result: list[str] = []
        for raw in value.split(","):
            key = raw.strip().removeprefix("-")
            if key not in self.ordering_fields:
                allowed = ", ".join(sorted(self.ordering_fields))
                raise ValidationError({"ordering": [f"Orden no permitido. Usa: {allowed}."]})
            result.append(("-" if raw.strip().startswith("-") else "") + self.ordering_fields[key])
        return [*result, "id"]

    def get_object(self) -> Any:
        return self.find(self.base_queryset(), self.kwargs.get("pk", ""))

    @staticmethod
    def find(queryset: QuerySet[Any], pk: str) -> Any:
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        return get_object_or_404(queryset, pk=pk)

    def paginated(self, queryset: QuerySet[Any], serializer_class: Any = None) -> Response:
        page = self.paginate_queryset(queryset)
        serializer = serializer_class or self.get_serializer_class()
        data = serializer(page, many=True, context=self.get_serializer_context()).data
        return self.get_paginated_response(data)

    def list(self, request: Request) -> Response:
        return self.paginated(self.filter_list(self.base_queryset()))

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return self.respond(self.get_object())

    # --- Escrituras ----------------------------------------------------------------------------

    def respond(
        self, obj: Any, serializer_class: Any = None, status_code: int = status.HTTP_200_OK
    ) -> Response:
        """Vuelve a leer el registro para responder con sus referencias actuales."""
        serializer = serializer_class or self.get_serializer_class()
        return Response(
            serializer(obj, context=self.get_serializer_context()).data, status=status_code
        )

    def parse(self, serializer_class: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        data = self.request.data
        if not isinstance(data, dict):
            raise ValidationError({"non_field_errors": ["Envía un objeto JSON."]})
        serializer = serializer_class(
            *args, data=data, context=self.get_serializer_context(), **kwargs
        )
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def require_any(self, perm: str, operation: str = "create") -> None:
        """Rechaza pronto a quien no tiene el permiso en ningún alcance."""
        if not self.access.authz.has_perm(perm):
            raise services.AssetsDenied(self.entity_type, operation)

    def reason(self) -> str:
        return str(self.parse(ReasonSerializer)["reason"])

    def transition_data(self, choices: Any) -> tuple[str, str]:
        data = self.parse(TransitionSerializer, choices=choices.choices)
        return data["target_status"], data["reason"]

    def history_allowed(self, obj: Any) -> bool:
        return self.access.can_in_plant(perms.VIEW_HISTORY, obj.plant)

    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if not self.history_allowed(obj):
            raise PermissionDenied()
        return history_page(self, self.entity_type, str(obj.pk))


# --- Tipos y capacidades ------------------------------------------------------------------------


class EquipmentTypeViewSet(AssetViewSet):
    model = EquipmentType
    serializer_class = EquipmentTypeSerializer
    select = ("company", "created_by", "updated_by")
    uuid_filters = {"company": "company_id"}
    bool_filters = ("is_active",)
    ordering_fields = {**AssetViewSet.ordering_fields, "is_active": "is_active"}
    action_params = {"history": PAGE, "capabilities": PAGE | {"is_active"}}
    http_method_names = [*AssetViewSet.http_method_names, "delete"]

    def visible_q(self) -> Q:
        return self.access.types_q()

    def history_allowed(self, obj: Any) -> bool:
        return self.access.can_view_type_history(obj.company_id)

    def create(self, request: Request) -> Response:
        self.require_any(perms.MANAGE_TYPES)
        data = self.parse(EquipmentTypeSerializer)
        obj = services.create_type(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        services._require_types(self.access, obj.company_id, "update", obj)
        data = self.parse(EquipmentTypeSerializer, obj, partial=True)
        return self.respond(services.update_type(request._request, self.access, obj, data))

    def destroy(self, request: Request, pk: str | None = None) -> Response:
        services.delete_type(request._request, self.access, self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _set_active(self, active: bool) -> Response:
        obj = self.get_object()
        services._require_types(
            self.access, obj.company_id, "activate" if active else "deactivate", obj
        )
        return self.respond(
            services.set_type_active(self.request._request, self.access, obj, active, self.reason())
        )

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(True)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(False)

    @action(detail=True, methods=["get", "post"])
    def capabilities(self, request: Request, pk: str | None = None) -> Response:
        kind = self.get_object()
        if request.method == "POST":
            services._require_types(self.access, kind.company_id, "create_capability", kind)
            data = self.parse(TypeCapabilitySerializer)
            item = services.create_capability(request._request, self.access, kind, data)
            return self.respond(item, TypeCapabilitySerializer, status.HTTP_201_CREATED)
        queryset = TypeCapabilityViewSet.queryset_for(kind.capabilities.all())
        if request.query_params.get("is_active"):
            queryset = queryset.filter(
                is_active=parse_bool("is_active", request.query_params["is_active"])
            )
        return self.paginated(
            queryset.order_by("sort_order", "code", "id"), TypeCapabilitySerializer
        )


class TypeCapabilityViewSet(AssetViewSet):
    model = EquipmentTypeCapability
    serializer_class = TypeCapabilitySerializer

    @staticmethod
    def queryset_for(queryset: QuerySet[Any]) -> QuerySet[Any]:
        return queryset.select_related(
            "equipment_type__company", "unit_dimension", "created_by", "updated_by"
        )

    def base_queryset(self) -> QuerySet[Any]:
        types = EquipmentType.objects.filter(self.access.types_q())
        return self.queryset_for(
            EquipmentTypeCapability.objects.filter(equipment_type__in=types.values("pk"))
        )

    def _authorized(self, operation: str) -> EquipmentTypeCapability:
        obj: EquipmentTypeCapability = self.get_object()
        services._require_types(self.access, obj.equipment_type.company_id, operation, obj)
        return obj

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self._authorized("update")
        data = self.parse(TypeCapabilitySerializer, obj, partial=True)
        return self.respond(services.update_capability(request._request, self.access, obj, data))

    def activate(self, request: Request, pk: str | None = None) -> Response:
        obj = self._authorized("activate")
        return self.respond(
            services.set_capability_active(request._request, self.access, obj, True, self.reason())
        )

    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        obj = self._authorized("deactivate")
        return self.respond(
            services.set_capability_active(request._request, self.access, obj, False, self.reason())
        )


# --- Equipos ------------------------------------------------------------------------------------


class PlantAssetViewSet(AssetViewSet):
    """Recursos con ``plant`` propio: autoriza la edición antes de leer el cuerpo."""

    manage_perm: ClassVar[str]

    def authorized(self, operation: str) -> Any:
        obj = self.get_object()
        if not self.access.can_in_plant(self.manage_perm, obj.plant):
            raise services.AssetsDenied(self.entity_type, operation, obj)
        return obj


class EquipmentViewSet(PlantAssetViewSet):
    model = Equipment
    serializer_class = EquipmentSerializer
    manage_perm = perms.MANAGE_EQUIPMENT
    select = (
        "plant",
        "area",
        "line",
        "parent__area",
        "parent__line",
        "equipment_type",
        "replaced_by",
        "created_by",
        "updated_by",
    )
    search_fields = ("code", "name", "serial_number", "asset_tag")
    uuid_filters = {
        "company": "company_id",
        "plant": "plant_id",
        "area": "area_id",
        "line": "line_id",
        "parent": "parent_id",
        "type": "equipment_type_id",
    }
    choice_filters = {"lifecycle_status": EquipmentStatus, "criticality": Criticality}
    ordering_fields = {
        **AssetViewSet.ordering_fields,
        "type": "equipment_type__code",
        "lifecycle_status": "lifecycle_status",
        "criticality": "criticality",
    }
    action_params = {
        "history": PAGE,
        "tree": frozenset({"plant", "include_inactive"}),
        "devices": PAGE | {"is_active"},
        "signals": PAGE | {"is_active"},
    }

    def create(self, request: Request) -> Response:
        self.require_any(self.manage_perm)
        data = self.parse(EquipmentSerializer)
        obj = services.create_equipment(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("update")
        data = self.parse(EquipmentSerializer, obj, partial=True)
        return self.respond(services.update_equipment(request._request, self.access, obj, data))

    @action(detail=True, methods=["post"])
    def transition(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("transition")
        target, reason = self.transition_data(EquipmentStatus)
        return self.respond(
            services.transition_equipment(request._request, self.access, obj, target, reason)
        )

    @action(detail=False, methods=["get"])
    def tree(self, request: Request) -> Response:
        """Árbol completo de una planta con número fijo de consultas (sin paginar)."""
        raw = request.query_params.get("plant", "")
        if not raw:
            raise ValidationError({"plant": ["Indica la planta."]})
        plant = Plant.objects.filter(self.access.plant_q(), pk=parse_uuid("plant", raw)).first()
        if plant is None:
            raise Http404
        include = request.query_params.get("include_inactive", "")
        queryset = Equipment.objects.filter(plant=plant).select_related(
            "area", "line", "equipment_type"
        )
        if not include or not parse_bool("include_inactive", include):
            queryset = queryset.exclude(lifecycle_status="retired")
        nodes: dict[uuid.UUID, dict[str, Any]] = {}
        order: list[Equipment] = list(queryset.order_by("code", "id"))
        for item in order:
            nodes[item.pk] = {
                **(equipment_ref(item) or {}),
                **location(item),
                "criticality": item.criticality,
                "equipment_type": item.equipment_type.code,
                "parent_id": str(item.parent_id) if item.parent_id else None,
                "children": [],
            }
        roots = []
        for item in order:
            parent = nodes.get(item.parent_id) if item.parent_id else None
            (parent["children"] if parent is not None else roots).append(nodes[item.pk])
        return Response({"plant": str(plant.pk), "count": len(order), "results": roots})

    @action(detail=True, methods=["get", "put"])
    def capabilities(self, request: Request, pk: str | None = None) -> Response:
        if request.method == "PUT":
            obj = self.authorized("capabilities")
            rows = self.parse(CapabilitiesSerializer)["values"]
            obj = services.replace_capabilities(request._request, self.access, obj, rows)
        else:
            obj = self.get_object()
        values = {v.definition_id: v for v in obj.capability_values.select_related("uom")}
        definitions = obj.equipment_type.capabilities.select_related("unit_dimension").order_by(
            "sort_order", "code"
        )
        return Response(
            {
                "equipment": str(obj.pk),
                "equipment_type": str(obj.equipment_type_id),
                "results": [
                    value_body(d, values.get(d.pk))
                    for d in definitions
                    if d.is_active or d.pk in values
                ],
            }
        )

    def _children(self, queryset: QuerySet[Any], serializer_class: Any) -> Response:
        raw = self.request.query_params.get("is_active", "")
        if raw:
            queryset = queryset.filter(is_active=parse_bool("is_active", raw))
        return self.paginated(queryset, serializer_class)

    @action(detail=True, methods=["get", "post"])
    def devices(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if request.method == "POST":
            if not self.access.can_in_plant(perms.MANAGE_DEVICES, obj.plant):
                raise services.AssetsDenied("device_association", "create", obj)
            data = self.parse(AssociationSerializer)
            item = services.create_association(request._request, self.access, obj, data)
            return self.respond(item, AssociationSerializer, status.HTTP_201_CREATED)
        return self._children(
            AssociationViewSet.queryset_for(obj.device_associations.all()).order_by(
                "-is_active", "role", "created_at", "id"
            ),
            AssociationSerializer,
        )

    @action(detail=True, methods=["get"])
    def signals(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        return self._children(
            obj.signals.select_related(*LogicalSignalViewSet.select).order_by("code", "id"),
            LogicalSignalSerializer,
        )


# --- Nodos, dispositivos y asociaciones ----------------------------------------------------------


class StateDefinitionViewSet(AssetViewSet):
    """Catálogo global pequeño: se entrega completo, sin paginar."""

    model = EquipmentStateDefinition
    action_params = {}

    def allowed_params(self) -> frozenset[str]:
        return frozenset()

    def list(self, request: Request) -> Response:
        states = EquipmentStateDefinition.objects.all()
        return Response({"results": StateDefinitionSerializer(states, many=True).data})


class EdgeNodeViewSet(PlantAssetViewSet):
    model = EdgeNodeDefinition
    serializer_class = EdgeNodeSerializer
    manage_perm = perms.MANAGE_DEVICES
    select = ("plant", "created_by", "updated_by")
    uuid_filters = {"company": "plant__company_id", "plant": "plant_id"}
    choice_filters = {"lifecycle_status": NodeStatus}
    ordering_fields = {**AssetViewSet.ordering_fields, "lifecycle_status": "lifecycle_status"}

    def create(self, request: Request) -> Response:
        self.require_any(self.manage_perm)
        data = self.parse(EdgeNodeSerializer)
        obj = services.create_node(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("update")
        data = self.parse(EdgeNodeSerializer, obj, partial=True)
        return self.respond(services.update_node(request._request, self.access, obj, data))

    @action(detail=True, methods=["post"])
    def transition(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("transition")
        target, reason = self.transition_data(NodeStatus)
        return self.respond(
            services.transition_node(request._request, self.access, obj, target, reason)
        )


class DeviceViewSet(PlantAssetViewSet):
    model = DeviceDefinition
    serializer_class = DeviceSerializer
    manage_perm = perms.MANAGE_DEVICES
    select = ("plant", "edge_node", "created_by", "updated_by")
    uuid_filters = {
        "company": "plant__company_id",
        "plant": "plant_id",
        "edge_node": "edge_node_id",
    }
    choice_filters = {"lifecycle_status": DeviceStatus, "planned_driver": PlannedDriver}
    ordering_fields = {
        **AssetViewSet.ordering_fields,
        "lifecycle_status": "lifecycle_status",
        "planned_driver": "planned_driver",
    }

    def filter_list(self, queryset: QuerySet[Any]) -> QuerySet[Any]:
        equipment = self.request.query_params.get("equipment", "")
        if equipment:
            queryset = queryset.filter(
                pk__in=EquipmentDeviceAssociation.objects.filter(
                    equipment_id=parse_uuid("equipment", equipment), is_active=True
                ).values("device_id")
            )
        return super().filter_list(queryset)

    def allowed_params(self) -> frozenset[str]:
        allowed = super().allowed_params()
        return allowed | {"equipment"} if self.action == "list" else allowed

    def create(self, request: Request) -> Response:
        self.require_any(self.manage_perm)
        data = self.parse(DeviceSerializer)
        obj = services.create_device(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("update")
        data = self.parse(DeviceSerializer, obj, partial=True)
        return self.respond(services.update_device(request._request, self.access, obj, data))

    @action(detail=True, methods=["post"])
    def transition(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("transition")
        target, reason = self.transition_data(DeviceStatus)
        return self.respond(
            services.transition_device(request._request, self.access, obj, target, reason)
        )

    @action(detail=True, methods=["post"], url_path="validate-config")
    def validate_config(self, request: Request, pk: str | None = None) -> Response:
        """Forma y referencias. Nunca abre un socket ni llama a HMI Lite."""
        obj = self.get_object()
        if not self.access.can_in_plant(perms.VALIDATE, obj.plant):
            raise services.AssetsDenied(self.entity_type, "validate_config", obj)
        self.parse(EmptySerializer)
        report = configuration.Report()
        data = configuration.PlantData(
            plant=obj.plant,
            equipment=[],
            definitions={},
            values={},
            nodes={obj.edge_node.pk: obj.edge_node} if obj.edge_node else {},
            devices={obj.pk: obj},
            associations=[],
            signals=[],
            mappings={},
        )
        configuration._check_device(report, data, obj)
        return Response(
            {
                "device": str(obj.pk),
                "valid": report.valid,
                "errors": report.errors,
                "warnings": report.warnings,
                "connection_tested": False,
            }
        )


class AssociationViewSet(PlantAssetViewSet):
    model = EquipmentDeviceAssociation
    serializer_class = AssociationSerializer
    manage_perm = perms.MANAGE_DEVICES

    @staticmethod
    def queryset_for(queryset: QuerySet[Any]) -> QuerySet[Any]:
        return queryset.select_related(
            "plant", "equipment", "device__edge_node", "created_by", "updated_by"
        )

    def base_queryset(self) -> QuerySet[Any]:
        return self.queryset_for(EquipmentDeviceAssociation.objects.filter(self.visible_q()))

    uuid_filters = {"plant": "plant_id", "equipment": "equipment_id", "device": "device_id"}
    choice_filters = {"role": AssociationRole}
    bool_filters = ("is_active",)
    search_fields = ("equipment__code", "equipment__name", "device__code", "device__name")
    ordering_fields = {
        "equipment": "equipment__code",
        "device": "device__code",
        "role": "role",
        "created_at": "created_at",
    }
    default_ordering = ("equipment__code", "role", "device__code")

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("update")
        data = self.parse(AssociationSerializer, obj, partial=True)
        return self.respond(services.update_association(request._request, self.access, obj, data))

    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("deactivate")
        return self.respond(
            services.deactivate_association(request._request, self.access, obj, self.reason())
        )


# --- Señales ------------------------------------------------------------------------------------


class LogicalSignalViewSet(PlantAssetViewSet):
    model = LogicalSignal
    serializer_class = LogicalSignalSerializer
    manage_perm = perms.MANAGE_SIGNALS
    select = ("plant", "equipment", "uom", "device_definition", "created_by", "updated_by")
    search_fields = ("code", "name", "equipment__code")
    uuid_filters = {
        "company": "plant__company_id",
        "plant": "plant_id",
        "equipment": "equipment_id",
        "device": "device_definition_id",
    }
    choice_filters = {"purpose": SignalPurpose, "data_type": SignalType}
    bool_filters = ("is_active", "writable_requested")
    ordering_fields = {
        **AssetViewSet.ordering_fields,
        "equipment": "equipment__code",
        "purpose": "purpose",
        "data_type": "data_type",
        "is_active": "is_active",
    }
    action_params = {"history": PAGE, "state_mappings": PAGE | {"is_active"}}

    def create(self, request: Request) -> Response:
        self.require_any(self.manage_perm)
        data = self.parse(LogicalSignalSerializer)
        obj = services.create_signal(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.authorized("update")
        data = self.parse(LogicalSignalSerializer, obj, partial=True)
        return self.respond(services.update_signal(request._request, self.access, obj, data))

    def _set_active(self, active: bool) -> Response:
        obj = self.authorized("activate" if active else "deactivate")
        return self.respond(
            services.set_signal_active(
                self.request._request, self.access, obj, active, self.reason()
            )
        )

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(True)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(False)

    @action(detail=True, methods=["get", "post"], url_path="state-mappings")
    def state_mappings(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if request.method == "POST":
            if not self.access.can_in_plant(self.manage_perm, obj.plant):
                raise services.AssetsDenied("state_mapping", "create", obj)
            data = self.parse(StateMappingSerializer)
            item = services.create_mapping(request._request, self.access, obj, data)
            return self.respond(item, StateMappingSerializer, status.HTTP_201_CREATED)
        queryset = StateMappingViewSet.queryset_for(obj.state_mappings.all())
        raw = request.query_params.get("is_active", "")
        if raw:
            queryset = queryset.filter(is_active=parse_bool("is_active", raw))
        return self.paginated(
            queryset.order_by("-is_active", "raw_value", "id"), StateMappingSerializer
        )


class StateMappingViewSet(AssetViewSet):
    model = SignalStateMapping
    serializer_class = StateMappingSerializer

    @staticmethod
    def queryset_for(queryset: QuerySet[Any]) -> QuerySet[Any]:
        return queryset.select_related(
            "logical_signal__plant", "state_definition", "created_by", "updated_by"
        )

    def base_queryset(self) -> QuerySet[Any]:
        return self.queryset_for(
            SignalStateMapping.objects.filter(self.access.visible_q("logical_signal__plant"))
        )

    def _authorized(self, operation: str) -> SignalStateMapping:
        obj: SignalStateMapping = self.get_object()
        if not self.access.can_in_plant(perms.MANAGE_SIGNALS, obj.logical_signal.plant):
            raise services.AssetsDenied(self.entity_type, operation, obj)
        return obj

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self._authorized("update")
        data = self.parse(StateMappingSerializer, obj, partial=True)
        return self.respond(services.update_mapping(request._request, self.access, obj, data))

    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        obj = self._authorized("deactivate")
        return self.respond(
            services.deactivate_mapping(request._request, self.access, obj, self.reason())
        )


# --- Configuración, versiones y diagnóstico ------------------------------------------------------


class PlantConfigurationViewSet(AssetViewSet):
    """Borrador, validación, publicación, versiones y diagnóstico de una planta."""

    model = PlantConfiguration
    action_params = {"versions": PAGE | {"ordering"}}

    def plant(self, perm: str, operation: str) -> Plant:
        """404 si la planta no es visible; 403 si es visible sin el permiso."""
        pk = self.kwargs["pk"]
        plant = self.find(Plant.objects.select_related("company"), pk)
        visible = (
            Plant.objects.filter(self.access.plant_q(), pk=plant.pk).exists()
            or get_scope(self.request).visible(Plant).filter(pk=plant.pk).exists()
        )
        if not visible:
            raise Http404
        if not self.access.can_in_plant(perm, plant):
            raise services.AssetsDenied(self.entity_type, operation, plant)
        return plant

    @staticmethod
    def config_of(plant: Plant) -> PlantConfiguration:
        config = (
            PlantConfiguration.objects.select_related(
                "last_published_version__published_by", "updated_by"
            )
            .filter(plant=plant)
            .first()
        )
        return config or PlantConfiguration(plant=plant)

    def status_body(self, plant: Plant, data: configuration.PlantData) -> dict[str, Any]:
        config = self.config_of(plant)
        last = config.last_published_version
        content = configuration.build_content(data)
        sha256 = configuration.content_hash(content, plant)
        difference = configuration.compare(last.snapshot if last else None, content)
        return {
            "plant": {
                "id": str(plant.pk),
                "code": plant.code,
                "name": plant.name,
                "is_active": plant.is_active,
            },
            "draft_revision": config.draft_revision,
            "dirty": config.dirty,
            "has_changes": last is None or last.sha256 != sha256,
            "updated_at": config.updated_at,
            "updated_by": config.updated_by.get_username() if config.updated_by else "",
            "last_published_version": VersionSerializer(last).data if last else None,
            "next_version": (last.version_number if last else 0) + 1,
            "changes": difference,
        }

    def draft(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(perms.VIEW, "draft")
        body = self.status_body(plant, configuration.load_plant(plant))
        body["capabilities"] = {
            "validate": self.access.can_in_plant(perms.VALIDATE, plant),
            "publish": self.access.can_in_plant(perms.PUBLISH, plant),
            "view_history": self.access.can_in_plant(perms.VIEW_HISTORY, plant),
            "view_diagnostics": self.access.can_in_plant(perms.VIEW_DIAGNOSTICS, plant),
        }
        return Response(body)

    def validate_draft(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(perms.VALIDATE, "validate")
        self.parse(EmptySerializer)
        report, config = services.validate_configuration(request._request, self.access, plant)
        last = config.last_published_version
        return Response(
            {
                "valid": report.valid,
                "errors": report.errors,
                "warnings": report.warnings,
                "summary": report.summary,
                "draft_revision": config.draft_revision,
                "compared_to_version": last.version_number if last else None,
            }
        )

    def publish(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(perms.PUBLISH, "publish")
        summary = self.parse(PublishSerializer)["change_summary"]
        version, report = services.publish_configuration(
            request._request, self.access, plant, summary
        )
        return Response(
            {
                **VersionDetailSerializer(version).data,
                "warnings": report.warnings,
                "summary": report.summary,
            },
            status=status.HTTP_201_CREATED,
        )

    def versions(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(perms.VIEW_HISTORY, "versions")
        ordering = request.query_params.get("ordering") or "-version_number"
        if ordering.removeprefix("-") not in ("version_number", "published_at"):
            raise ValidationError({"ordering": ["Usa version_number o published_at."]})
        queryset = (
            PlantConfigurationVersion.objects.filter(plant=plant)
            .defer("snapshot")
            .select_related("published_by")
            .order_by(ordering)
        )
        return self.paginated(queryset, VersionSerializer)

    def diagnostics(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(perms.VIEW_DIAGNOSTICS, "diagnostics")
        data = configuration.load_plant(plant)
        report = configuration.validate(data, include_drafts=True)
        body = self.status_body(plant, data)
        return Response(
            {
                "kind": "static",
                "live_data": False,
                "plant": body["plant"],
                "draft_revision": body["draft_revision"],
                "has_changes": body["has_changes"],
                "compared_to_version": (
                    body["last_published_version"]["version_number"]
                    if body["last_published_version"]
                    else None
                ),
                "changes": body["changes"]["totals"],
                "summary": report.summary,
                "errors": report.errors,
                "warnings": report.warnings,
            }
        )


class ConfigurationVersionViewSet(AssetViewSet):
    model = PlantConfigurationVersion
    serializer_class = VersionDetailSerializer
    select = ("plant", "published_by")
    action_params = {"compare": frozenset({"other"})}

    def _authorized(self) -> PlantConfigurationVersion:
        obj: PlantConfigurationVersion = self.get_object()
        if not self.history_allowed(obj):
            raise PermissionDenied()
        return obj

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return self.respond(self._authorized())

    def compare(self, request: Request, pk: str | None = None) -> Response:
        """Altas, bajas y cambios de ``other`` (base) a esta versión."""
        target = self._authorized()
        raw = request.query_params.get("other", "")
        if not raw:
            raise ValidationError({"other": ["Indica la versión con la que se compara."]})
        base = (
            self.base_queryset()
            .filter(pk=parse_uuid("other", raw), plant_id=target.plant_id)
            .first()
        )
        if base is None:
            raise ValidationError({"other": [NOT_VISIBLE]})
        return Response(
            {
                "base": VersionSerializer(base).data,
                "target": VersionSerializer(target).data,
                **configuration.compare(base.snapshot, target.snapshot),
            }
        )
