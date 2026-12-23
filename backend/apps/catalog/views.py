"""API v1 del catálogo (``/api/v1/catalog/``).

Las vistas validan el formato y delegan en ``services`` (escrituras) y en ``access``
(visibilidad). Fuera del alcance: 404. Visible sin permiso: 403, auditado como
``catalog.denied``. No hay DELETE: el estado se cambia con ``activate``/``deactivate`` y motivo.
"""

import csv
import io
import uuid
from typing import Any, ClassVar

from django.conf import settings
from django.db.models import Model, Q, QuerySet
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.audit.services import record
from apps.audit.views import safe_cell
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination

from . import services
from .access import EXPORT, CatalogAccess, get_access
from .audit import audit_denied
from .conversion import ConversionError, convert, parse_quantity
from .models import (
    AlternateCode,
    CatalogItem,
    Category,
    Dimension,
    Material,
    MaterialCategory,
    MaterialType,
    PersonType,
    Product,
    ProductCategory,
    ThirdParty,
    UnitOfMeasure,
)
from .serializers import (
    AlternateCodeSerializer,
    ConvertSerializer,
    DecimalJSONParser,
    DimensionSerializer,
    MaterialCategorySerializer,
    MaterialSerializer,
    ProductCategorySerializer,
    ProductSerializer,
    ReasonSerializer,
    ThirdPartySerializer,
    UnitSerializer,
)

TRUE_VALUES = {"true", "1"}
FALSE_VALUES = {"false", "0"}


def parse_uuid(name: str, value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ValidationError({name: ["Identificador no válido."]}) from None


def parse_bool(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in TRUE_VALUES:
        return True
    if lowered in FALSE_VALUES:
        return False
    raise ValidationError({name: ["Usa true o false."]})


def history_page(view: Any, entity_type: str | tuple[str, ...], entity_id: str) -> Response:
    types = (entity_type,) if isinstance(entity_type, str) else entity_type
    events = AuditEvent.objects.filter(entity_type__in=types, entity_id=entity_id).order_by(
        "-created_at", "-id"
    )
    page = view.paginate_queryset(events)
    data = [
        {
            "id": str(event.public_id),
            "created_at": event.created_at,
            "action": event.action,
            "action_label": event.get_action_display(),
            "outcome": event.outcome,
            "username": event.username,
            "reason": event.details.get("reason", ""),
            "changes": event.changes,
            "correlation_id": event.correlation_id,
            "company_id": str(event.company_id) if event.company_id else None,
        }
        for event in page
    ]
    return view.get_paginated_response(data)


class CatalogViewMixin:
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    request: Request
    entity_type: ClassVar[str] = ""

    @property
    def access(self) -> CatalogAccess:
        return get_access(self.request)

    def handle_exception(self, exc: Exception) -> Response:
        # Fuera de la transacción de la operación: el registro del rechazo no se revierte.
        request = self.request
        if (
            isinstance(exc, PermissionDenied)
            and request.method not in ("GET", "HEAD", "OPTIONS")
            and request.user.is_authenticated
        ):
            audit_denied(
                request._request,
                getattr(exc, "entity_type", self.entity_type),
                getattr(exc, "operation", getattr(self, "action", "") or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)  # type: ignore[misc]


class CatalogViewSet(CatalogViewMixin, viewsets.GenericViewSet):  # type: ignore[type-arg]
    model: ClassVar[type[Model]]
    http_method_names = ["get", "post", "patch", "head", "options"]
    search_fields: ClassVar[list[str]] = ["code", "name"]
    ordering_fields: ClassVar[dict[str, str]] = {
        "code": "code",
        "name": "name",
        "is_active": "is_active",
        "created_at": "created_at",
        "updated_at": "updated_at",
    }
    default_ordering: ClassVar[list[str]] = ["code"]
    select: ClassVar[list[str]] = []
    allowed_filters: ClassVar[set[str]] = {"search", "is_active", "ordering", "page", "page_size"}

    # --- Consultas -----------------------------------------------------------------------------

    def base_queryset(self) -> QuerySet[Any]:
        return self.model._default_manager.select_related(*self.select).filter(
            self.access.visible_q()
        )

    def get_queryset(self) -> QuerySet[Any]:
        queryset = self.base_queryset()
        if self.action == "list":
            queryset = self.filter_list(queryset, self.request.query_params)
        return queryset

    def filter_list(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        unknown = sorted(set(params) - self.allowed_filters)
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        if params.get("is_active"):
            queryset = queryset.filter(is_active=parse_bool("is_active", params["is_active"]))
        term = params.get("search", "").strip()
        if term:
            if len(term) > 100:
                raise ValidationError({"search": ["Máximo 100 caracteres."]})
            condition = Q()
            for field in self.search_fields:
                condition |= Q(**{f"{field}__icontains": term})
            queryset = queryset.filter(condition)
        queryset = self.extra_filters(queryset, params)
        return queryset.order_by(*self.ordering(params.get("ordering", "")))

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        return queryset

    def ordering(self, value: str) -> list[str]:
        if not value:
            return [*self.default_ordering, "id"]
        result: list[str] = []
        for raw in value.split(","):
            item = raw.strip()
            descending = item.startswith("-")
            key = item.removeprefix("-")
            if key not in self.ordering_fields:
                allowed = ", ".join(sorted(self.ordering_fields))
                raise ValidationError({"ordering": [f"Orden no permitido: {key}. Usa: {allowed}."]})
            result.append(("-" if descending else "") + self.ordering_fields[key])
        return [*result, "id"]

    def get_object(self) -> Any:
        pk = self.kwargs.get("pk", "")
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        return get_object_or_404(self.base_queryset(), pk=pk)

    def list(self, request: Request) -> Response:
        queryset = self.get_queryset()
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(self.get_serializer(self.get_object()).data)

    def reason(self) -> str:
        serializer = ReasonSerializer(data=self.request.data)
        serializer.is_valid(raise_exception=True)
        return str(serializer.validated_data["reason"])

    def history_types(self) -> str | tuple[str, ...]:
        return self.entity_type

    def history_company(self, obj: Any) -> uuid.UUID | None:
        return getattr(obj, "company_id", None)

    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if not self.access.can_view_history(self.history_company(obj)):
            raise PermissionDenied()
        return history_page(self, self.history_types(), str(obj.pk))


# --- Unidades -----------------------------------------------------------------------------------


class DimensionView(CatalogViewMixin, APIView):
    def get(self, request: Request) -> Response:
        if not self.access.can_view_units():
            raise PermissionDenied()
        return Response(DimensionSerializer(Dimension.objects.all(), many=True).data)


class UnitViewSet(CatalogViewSet):
    model = UnitOfMeasure
    entity_type = "unit"
    serializer_class = UnitSerializer
    select = ["dimension"]
    search_fields = ["code", "name", "symbol"]
    default_ordering = ["dimension__sort_order", "-is_base", "code"]
    ordering_fields = {**CatalogViewSet.ordering_fields, "dimension": "dimension__sort_order"}
    allowed_filters = {*CatalogViewSet.allowed_filters, "dimension", "is_base"}

    def base_queryset(self) -> QuerySet[Any]:
        access = self.access
        if not access.can_view_units():
            raise PermissionDenied()
        queryset = UnitOfMeasure.objects.select_related("dimension")
        if not access.sees_inactive_units():
            queryset = queryset.filter(is_active=True)
        return queryset

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        if params.get("dimension"):
            queryset = queryset.filter(dimension__code=params["dimension"].strip())
        if params.get("is_base"):
            queryset = queryset.filter(is_base=parse_bool("is_base", params["is_base"]))
        return queryset

    def create(self, request: Request) -> Response:
        if not self.access.can_manage_units():
            raise services.CatalogDenied("unit", "create")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = services.create_unit(request._request, self.access, dict(serializer.validated_data))
        return Response(self.get_serializer(unit).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        unit = self.get_object()
        if not self.access.can_manage_units():
            raise services.CatalogDenied("unit", "update", None, unit)
        serializer = self.get_serializer(unit, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        unit = services.update_unit(
            request._request, self.access, unit, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(unit).data)

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        unit = self.get_object()
        unit = services.set_unit_active(request._request, self.access, unit, True, self.reason())
        return Response(self.get_serializer(unit).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        unit = self.get_object()
        unit = services.set_unit_active(request._request, self.access, unit, False, self.reason())
        return Response(self.get_serializer(unit).data)

    def history_company(self, obj: Any) -> uuid.UUID | None:
        return None

    @action(detail=False, methods=["post"])
    def convert(self, request: Request) -> Response:
        access = self.access
        if not access.can_view_units():
            raise PermissionDenied()
        serializer = ConvertSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        units = self.base_queryset()
        found = {}
        for name in ("from_uom", "to_uom"):
            found[name] = find_unit(units, str(data[name]))
            if found[name] is None:
                raise ValidationError({name: ["Unidad desconocida."]})
        try:
            value = parse_quantity(data["value"])
            result = convert(value, found["from_uom"], found["to_uom"])
        except ConversionError as error:
            raise ValidationError({error.field: [error.message]}) from None
        return Response(
            {
                "value": str(result.value),
                "input_value": str(value),
                "from_uom": result.source.code,
                "to_uom": result.target.code,
                "display_decimals": result.decimals,
                "dimension": result.source.dimension.code,
            }
        )


def find_unit(queryset: QuerySet[Any], identifier: str) -> UnitOfMeasure | None:
    identifier = identifier.strip()
    try:
        return queryset.filter(pk=uuid.UUID(identifier)).first()
    except ValueError:
        return queryset.filter(code__iexact=identifier).first()


# --- Categorías ---------------------------------------------------------------------------------


class CategoryViewSet(CatalogViewSet):
    model: ClassVar[type[Category]]
    select = ["company", "parent"]
    default_ordering = ["sort_order", "name"]
    ordering_fields = {**CatalogViewSet.ordering_fields, "sort_order": "sort_order"}
    allowed_filters = {*CatalogViewSet.allowed_filters, "company", "parent", "root"}

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        if params.get("company"):
            queryset = queryset.filter(company_id=parse_uuid("company", params["company"]))
        if params.get("parent"):
            queryset = queryset.filter(parent_id=parse_uuid("parent", params["parent"]))
        if params.get("root") and parse_bool("root", params["root"]):
            queryset = queryset.filter(parent__isnull=True)
        return queryset

    def create(self, request: Request) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        category = services.create_category(
            request._request, self.access, self.model, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(category).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        category = self.get_object()
        serializer = self.get_serializer(category, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        category = services.update_category(
            request._request, self.access, category, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(category).data)

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        obj = services.set_category_active(
            request._request, self.access, self.get_object(), True, self.reason()
        )
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        obj = services.set_category_active(
            request._request, self.access, self.get_object(), False, self.reason()
        )
        return Response(self.get_serializer(obj).data)

    @action(detail=False, methods=["get"])
    def tree(self, request: Request) -> Response:
        params = request.query_params
        unknown = sorted(set(params) - {"company", "include_inactive"})
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        if not params.get("company"):
            raise ValidationError({"company": ["Indica la empresa."]})
        company_id = parse_uuid("company", params["company"])
        if not self.access.can_view_company(company_id):
            raise Http404
        include_inactive = parse_bool(
            "include_inactive", params.get("include_inactive", "false") or "false"
        )
        queryset = self.base_queryset().filter(company_id=company_id)
        if not include_inactive:
            queryset = queryset.filter(is_active=True)
        rows = list(
            queryset.order_by("sort_order", "name", "id").values(
                "id", "code", "name", "parent_id", "sort_order", "is_active"
            )
        )
        nodes = {row["id"]: {**row, "id": str(row["id"]), "children": []} for row in rows}
        roots = []
        for row in rows:
            node = nodes[row["id"]]
            parent = nodes.get(row["parent_id"])
            node["parent_id"] = str(row["parent_id"]) if row["parent_id"] else None
            (parent["children"] if parent else roots).append(node)
        return Response({"company": str(company_id), "count": len(rows), "results": roots})


class MaterialCategoryViewSet(CategoryViewSet):
    model = MaterialCategory
    entity_type = "material_category"
    serializer_class = MaterialCategorySerializer


class ProductCategoryViewSet(CategoryViewSet):
    model = ProductCategory
    entity_type = "product_category"
    serializer_class = ProductCategorySerializer


# --- Materiales y productos ---------------------------------------------------------------------


class ItemViewSet(CatalogViewSet):
    model: ClassVar[type[CatalogItem]]
    select = ["company", "category", "base_uom", "created_by", "updated_by"]
    allowed_filters = {
        *CatalogViewSet.allowed_filters,
        "company",
        "category",
        "base_uom",
        "lot_control",
        "expiry_control",
    }
    ordering_fields = {**CatalogViewSet.ordering_fields, "category": "category__name"}

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        for name, lookup in (
            ("company", "company_id"),
            ("category", "category_id"),
            ("base_uom", "base_uom_id"),
        ):
            if params.get(name):
                queryset = queryset.filter(**{lookup: parse_uuid(name, params[name])})
        for name in ("lot_control", "expiry_control"):
            if params.get(name):
                queryset = queryset.filter(**{name: parse_bool(name, params[name])})
        return queryset

    def create(self, request: Request) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = services.create_item(
            request._request, self.access, self.model, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(item).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        item = self.get_object()
        serializer = self.get_serializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        item = services.update_item(
            request._request, self.access, item, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        obj = services.set_item_active(
            request._request, self.access, self.get_object(), True, self.reason()
        )
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        obj = services.set_item_active(
            request._request, self.access, self.get_object(), False, self.reason()
        )
        return Response(self.get_serializer(obj).data)

    def history_types(self) -> tuple[str, ...]:
        return (self.entity_type,)

    # Solo la exportación tiene límite de frecuencia propio (``catalog_export``).
    throttle_scope = "catalog_export"

    def get_throttles(self) -> list[Any]:
        if self.action == "export":
            return [ScopedRateThrottle()]
        return super().get_throttles()

    @action(detail=False, methods=["get"], url_path="export")
    def export(self, request: Request) -> HttpResponse:
        """CSV con las columnas del importador y los filtros de la lista (empresa obligatoria)."""
        params = request.query_params
        if not params.get("company"):
            raise ValidationError({"company": ["Indica la empresa."]})
        company_id = parse_uuid("company", params["company"])
        access = self.access
        if not access.can_view_company(company_id):
            raise Http404
        kind = f"{self.entity_type}s"  # materials | products, como en la importación
        if not access.can(EXPORT, company_id):
            audit_denied(request._request, self.entity_type, "export", company_id=company_id)
            raise PermissionDenied()
        queryset = self.filter_list(self.base_queryset(), params).select_related(
            *self.export_select
        )
        limit = settings.CATALOG_EXPORT_MAX_ROWS
        items = list(queryset[: limit + 1])
        used = {k: v for k, v in params.items() if k not in ("page", "page_size")}
        if len(items) > limit:
            record(
                request._request,
                AuditEvent.Action.CATALOG_EXPORTED,
                actor=request.user,
                entity_type=self.entity_type,
                company_id=company_id,
                outcome=AuditEvent.Outcome.FAILURE,
                catalog_type=kind,
                filters=used,
                failure_code="export_too_large",
            )
            raise ValidationError(
                {"company": [f"La exportación supera {limit} filas. Acota los filtros."]}
            )
        alternates = current_alternates(self.entity_type, items)
        buffer = io.StringIO()
        buffer.write("\ufeff")  # BOM: las hojas de cálculo abren el UTF-8 correctamente.
        writer = csv.writer(buffer, lineterminator="\r\n")
        columns = EXPORT_COLUMNS[kind]
        writer.writerow(columns)
        for item in items:
            row = export_row(item, alternates.get(item.pk))
            writer.writerow([safe_cell(row.get(column, "")) for column in columns])
        record(
            request._request,
            AuditEvent.Action.CATALOG_EXPORTED,
            actor=request.user,
            entity_type=self.entity_type,
            company_id=company_id,
            catalog_type=kind,
            filters=used,
            rows=len(items),
        )
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{kind}-{stamp}.csv"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response

    export_select: ClassVar[list[str]] = ["base_uom", "category"]

    @action(detail=True, methods=["get", "post"], url_path="alternate-codes")
    def alternate_codes(self, request: Request, pk: str | None = None) -> Response:
        item = self.get_object()
        if request.method == "POST":
            serializer = AlternateCodeSerializer(
                data=request.data, context=self.get_serializer_context()
            )
            serializer.is_valid(raise_exception=True)
            code = services.create_alternate_code(
                request._request, self.access, item, dict(serializer.validated_data)
            )
            return Response(
                AlternateCodeSerializer(code, context=self.get_serializer_context()).data,
                status=status.HTTP_201_CREATED,
            )
        params = request.query_params
        unknown = sorted(set(params) - {"is_active", "page", "page_size"})
        if unknown:
            raise ValidationError({name: ["Parámetro no reconocido."] for name in unknown})
        codes = item.alternate_codes.select_related(self.entity_type).order_by(
            "system", "code", "id"
        )
        if params.get("is_active"):
            codes = codes.filter(is_active=parse_bool("is_active", params["is_active"]))
        page = self.paginate_queryset(codes)
        return self.get_paginated_response(
            AlternateCodeSerializer(page, many=True, context=self.get_serializer_context()).data
        )


class MaterialViewSet(ItemViewSet):
    model = Material
    entity_type = "material"
    serializer_class = MaterialSerializer
    allowed_filters = {*ItemViewSet.allowed_filters, "material_type"}
    ordering_fields = {**ItemViewSet.ordering_fields, "material_type": "material_type"}

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        queryset = super().extra_filters(queryset, params)
        if params.get("material_type"):
            value = params["material_type"].strip()
            if value not in MaterialType.values:
                raise ValidationError({"material_type": ["Tipo de material no válido."]})
            queryset = queryset.filter(material_type=value)
        return queryset


class ProductViewSet(ItemViewSet):
    model = Product
    entity_type = "product"
    serializer_class = ProductSerializer
    select = [*ItemViewSet.select, "presentation_uom"]
    export_select = [*ItemViewSet.export_select, "presentation_uom"]


# --- Exportación --------------------------------------------------------------------------------

EXPORT_COLUMNS = {
    "materials": [
        "code",
        "name",
        "base_uom",
        "material_type",
        "lot_control",
        "expiry_control",
        "description",
        "category_code",
        "shelf_life_days",
        "alternate_system",
        "alternate_code",
    ],
    "products": [
        "code",
        "name",
        "base_uom",
        "lot_control",
        "expiry_control",
        "description",
        "category_code",
        "shelf_life_days",
        "presentation_description",
        "presentation_quantity",
        "presentation_uom",
        "alternate_system",
        "alternate_code",
    ],
}


def current_alternates(owner_field: str, items: list[Any]) -> dict[Any, AlternateCode]:
    """Primer código alterno vigente de cada registro (por sistema y código), en una consulta."""
    if not items:
        return {}
    from .search import current_codes

    result: dict[Any, AlternateCode] = {}
    codes = AlternateCode.objects.filter(
        current_codes(timezone.now()), **{f"{owner_field}__in": items}
    ).order_by("system", "code", "id")
    for code in codes:
        result.setdefault(getattr(code, f"{owner_field}_id"), code)
    return result


def _decimal(value: Any) -> str:
    if value is None:
        return ""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def export_row(item: Any, alternate: AlternateCode | None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "code": item.code,
        "name": item.name,
        "base_uom": item.base_uom.code,
        "lot_control": "true" if item.lot_control else "false",
        "expiry_control": "true" if item.expiry_control else "false",
        "description": item.description,
        "category_code": item.category.code if item.category_id else "",
        "shelf_life_days": item.shelf_life_days or "",
        "alternate_system": alternate.system if alternate else "",
        "alternate_code": alternate.code if alternate else "",
    }
    if isinstance(item, Material):
        row["material_type"] = item.material_type
    else:
        row["presentation_description"] = item.presentation_description
        row["presentation_quantity"] = _decimal(item.presentation_quantity)
        row["presentation_uom"] = item.presentation_uom.code if item.presentation_uom_id else ""
    return row


class AlternateCodeViewSet(CatalogViewSet):
    """Detalle, edición, baja e historial de un código alterno (se crean desde su dueño)."""

    model = AlternateCode
    entity_type = "alternate_code"
    serializer_class = AlternateCodeSerializer
    select = ["material", "product"]

    def base_queryset(self) -> QuerySet[Any]:
        access = self.access
        return AlternateCode.objects.select_related(*self.select).filter(
            access.visible_q("material__company_id", "material__is_active")
            | access.visible_q("product__company_id", "product__is_active")
        )

    def list(self, request: Request) -> Response:
        raise Http404

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        code = self.get_object()
        serializer = self.get_serializer(code, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        code = services.update_alternate_code(
            request._request, self.access, code, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(code).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        code = services.deactivate_alternate_code(
            request._request, self.access, self.get_object(), self.reason()
        )
        return Response(self.get_serializer(code).data)


# --- Terceros (Sprint 08) -------------------------------------------------------------------------


class ThirdPartyViewSet(CatalogViewSet):
    model = ThirdParty
    entity_type = "third_party"
    serializer_class = ThirdPartySerializer
    select = ["company"]
    search_fields = ["code", "name", "tax_id"]
    allowed_filters = {*CatalogViewSet.allowed_filters, "company", "person_type"}

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        if params.get("company"):
            queryset = queryset.filter(company_id=parse_uuid("company", params["company"]))
        if params.get("person_type"):
            if params["person_type"] not in PersonType.values:
                raise ValidationError({"person_type": ["Valor no permitido."]})
            queryset = queryset.filter(person_type=params["person_type"])
        return queryset

    def create(self, request: Request) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        party = services.create_third_party(
            request._request, self.access, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(party).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        party = self.get_object()
        serializer = self.get_serializer(party, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        party = services.update_third_party(
            request._request, self.access, party, dict(serializer.validated_data)
        )
        return Response(self.get_serializer(party).data)

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        party = services.set_third_party_active(
            request._request, self.access, self.get_object(), True, self.reason()
        )
        return Response(self.get_serializer(party).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        party = services.set_third_party_active(
            request._request, self.access, self.get_object(), False, self.reason()
        )
        return Response(self.get_serializer(party).data)
