"""API v1 de la estructura organizacional.

Cada operación se autoriza en el backend con el alcance del usuario (``scope.py``). Las
escrituras se ejecutan en una transacción y se auditan; los intentos rechazados también.
"""

import uuid
from datetime import date
from typing import Any, ClassVar

from django.db import IntegrityError, transaction
from django.db.models import Model, ProtectedError, Q, QuerySet
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.common.authentication import SessionAuthentication401
from apps.common.errors import MESSAGES, Conflict
from apps.common.pagination import StandardPagination

from .audit import audit, audit_denied, diff, organization_of, snapshot
from .countries import COUNTRY_CODES
from .logos import content_type as logo_content_type
from .logos import logo_url
from .models import (
    Area,
    Company,
    CompanyLogo,
    OrganizationalModel,
    Plant,
    ProductionLine,
    Shift,
    Site,
    UserContext,
    available_timezones,
)
from .rules import first_inactive_ancestor, inactive_message, overlapping_shifts
from .scope import (
    PERM_ADD_COMPANY,
    PERM_ADD_SITE,
    PERM_MANAGE_COMPANY,
    PERM_MANAGE_PLANT,
    Scope,
    get_scope,
)
from .serializers import (
    AreaSerializer,
    CompanySerializer,
    PlantSerializer,
    ProductionLineSerializer,
    ShiftSerializer,
    SiteSerializer,
)

UNIQUE_CONSTRAINTS = {
    "org_company_code_ci_uniq": "Ya existe una empresa con este código.",
    "org_site_code_ci_uniq": "Ya existe una sede con este código en la empresa.",
    "org_plant_code_ci_uniq": "Ya existe una planta con este código en la sede.",
    "org_area_code_ci_uniq": "Ya existe un área con este código en la planta.",
    "org_line_code_ci_uniq": "Ya existe una línea con este código en la planta.",
    "org_shift_code_ci_uniq": "Ya existe un turno con este código en la planta.",
}
TRUE_VALUES = {"true", "1", "yes", "si", "sí"}
FALSE_VALUES = {"false", "0", "no"}


class OrganizationDenied(PermissionDenied):
    """403 con los datos que se registran en auditoría."""

    def __init__(self, entity_type: str, operation: str, obj: Model | None = None) -> None:
        super().__init__(MESSAGES["permission_denied"], code="permission_denied")
        self.entity_type = entity_type
        self.operation = operation
        self.obj = obj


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


def parse_date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: ["Fecha no válida. Usa AAAA-MM-DD."]}) from None


def integrity_error(error: IntegrityError) -> APIException:
    """Convierte la violación de una restricción de PostgreSQL en un error de validación."""
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    name = getattr(diag, "constraint_name", "") or ""
    if name in UNIQUE_CONSTRAINTS:
        return ValidationError({"code": [UNIQUE_CONSTRAINTS[name]]})
    if name == "ast_eq_line_area_fk":
        # Los equipos guardan área y línea: moverla los reubicaría sin aviso (Sprint 04).
        return Conflict(
            "La línea tiene equipos registrados y no puede cambiar de área.", code="has_equipment"
        )
    return ValidationError({"non_field_errors": ["Los datos no cumplen las reglas de integridad."]})


class ModelViewPermission(BasePermission):
    """Leer exige ``organization.view_<modelo>``. Escribir se autoriza en cada acción."""

    def has_permission(self, request: Request, view: Any) -> bool:
        model = view.model
        return bool(request.user.has_perm(f"organization.view_{model._meta.model_name}"))


class OrganizationViewSet(viewsets.ModelViewSet):  # type: ignore[type-arg]
    model: ClassVar[type[OrganizationalModel]]
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated, ModelViewPermission]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "patch", "delete", "head", "options"]

    # Filtros por identificador: parámetro -> búsqueda.
    uuid_filters: ClassVar[dict[str, str]] = {}
    search_fields: ClassVar[list[str]] = ["code", "name"]
    ordering_fields: ClassVar[dict[str, str]] = {
        "code": "code",
        "name": "name",
        "created_at": "created_at",
        "updated_at": "updated_at",
        "is_active": "is_active",
    }
    default_ordering: ClassVar[list[str]] = ["name"]
    select: ClassVar[list[str]] = []

    # --- Consultas -----------------------------------------------------------------------------

    @property
    def scope(self) -> Scope:
        return get_scope(self.request)

    def get_queryset(self) -> QuerySet[Any]:
        queryset = self.scope.visible(self.model).select_related(
            *self.select, "created_by", "updated_by", "deactivated_by"
        )
        if self.action == "list":
            queryset = self.filter_queryset_params(queryset)
        return queryset

    def filter_queryset_params(self, queryset: QuerySet[Any]) -> QuerySet[Any]:
        params = self.request.query_params
        for name, lookup in self.uuid_filters.items():
            if params.get(name):
                queryset = queryset.filter(**{lookup: parse_uuid(name, params[name])})
        if params.get("is_active"):
            queryset = queryset.filter(is_active=parse_bool("is_active", params["is_active"]))
        term = params.get("search", "").strip()
        if term:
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

    # --- Autorización y auditoría --------------------------------------------------------------

    def deny(self, operation: str, obj: Model | None = None) -> None:
        raise OrganizationDenied(self.model.entity_type, operation, obj)

    def handle_exception(self, exc: Exception) -> Response:
        # Se ejecuta fuera de la transacción de la operación: el registro no se revierte.
        request = self.request
        if (
            isinstance(exc, PermissionDenied)
            and request.method not in ("GET", "HEAD", "OPTIONS")
            and request.user.is_authenticated
        ):
            obj = getattr(exc, "obj", None)
            company_id, plant_id = organization_of(obj) if obj is not None else (None, None)
            audit_denied(
                request._request,
                getattr(exc, "entity_type", self.model.entity_type),
                getattr(exc, "operation", self.action or request.method or ""),
                entity_id=getattr(obj, "pk", ""),
                company_id=company_id,
                plant_id=plant_id,
            )
        return super().handle_exception(exc)

    def required_create_perms(self) -> tuple[str, ...]:
        return (PERM_MANAGE_COMPANY,)

    def authorize_create(self, data: dict[str, Any]) -> None:
        raise NotImplementedError

    # --- Escrituras ----------------------------------------------------------------------------

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        if not any(self.scope.has_perm(perm) for perm in self.required_create_perms()):
            self.deny("create")
        try:
            with transaction.atomic():
                serializer = self.get_serializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                self.authorize_create(serializer.validated_data)
                obj = serializer.save(created_by=request.user, updated_by=request.user)
                self.after_create(obj)
                audit(request._request, AuditEvent.Action.ORG_CREATED, obj, values=snapshot(obj))
        except IntegrityError as error:
            raise integrity_error(error) from None
        return Response(self.get_serializer(obj).data, status=status.HTTP_201_CREATED)

    def after_create(self, obj: Model) -> None:
        return None

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        partial = kwargs.pop("partial", False)
        try:
            with transaction.atomic():
                obj = self.get_object()
                if not self.scope.can_manage(obj):
                    self.deny("update", obj)
                before = snapshot(obj)
                serializer = self.get_serializer(obj, data=request.data, partial=partial)
                serializer.is_valid(raise_exception=True)
                obj = serializer.save(updated_by=request.user)
                changes = diff(before, snapshot(obj))
                if changes:
                    audit(request._request, AuditEvent.Action.ORG_UPDATED, obj, changes=changes)
        except IntegrityError as error:
            raise integrity_error(error) from None
        return Response(self.get_serializer(obj).data)

    def dependents(self, obj: Model) -> dict[str, int]:
        return {}

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        with transaction.atomic():
            obj = self.get_object()
            if not self.scope.can_change_status(obj):
                self.deny("delete", obj)
            related = {name: count for name, count in self.dependents(obj).items() if count}
            if related:
                raise Conflict(
                    "No se puede eliminar: tiene registros relacionados. Desactívalo para "
                    "conservar el histórico.",
                    code="has_dependents",
                )
            values = snapshot(obj)
            audit(request._request, AuditEvent.Action.ORG_DELETED, obj, values=values)
            try:
                with transaction.atomic():
                    obj.delete()
            except ProtectedError:
                raise Conflict(
                    "No se puede eliminar: tiene registros relacionados. Desactívalo para "
                    "conservar el histórico.",
                    code="has_dependents",
                ) from None
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        with transaction.atomic():
            obj = self.get_object()
            if not self.scope.can_change_status(obj):
                self.deny("activate", obj)
            if obj.is_active:
                raise Conflict("El registro ya está activo.", code="already_active")
            blocker = first_inactive_ancestor(obj)
            if blocker is not None:
                raise Conflict(
                    f"No se puede activar. {inactive_message(blocker)}",
                    code="inactive_parent",
                )
            self.before_activate(obj)
            obj.is_active = True
            obj.deactivated_at = None
            obj.deactivated_by = None
            obj.deactivation_reason = ""
            obj.updated_by = request.user
            obj.save()
            reason = str(request.data.get("reason", "") or "").strip()[:500]
            audit(request._request, AuditEvent.Action.ORG_ACTIVATED, obj, reason=reason)
        return Response(self.get_serializer(obj).data)

    def before_activate(self, obj: Model) -> None:
        return None

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        with transaction.atomic():
            obj = self.get_object()
            if not self.scope.can_change_status(obj):
                self.deny("deactivate", obj)
            reason = str(request.data.get("reason", "") or "").strip()
            if len(reason) < 5:
                raise ValidationError(
                    {"reason": ["Indica el motivo de la desactivación (mínimo 5 caracteres)."]}
                )
            if len(reason) > 500:
                raise ValidationError({"reason": ["Máximo 500 caracteres."]})
            if not obj.is_active:
                raise Conflict("El registro ya está inactivo.", code="already_inactive")
            obj.is_active = False
            obj.deactivated_at = timezone.now()
            obj.deactivated_by = request.user
            obj.deactivation_reason = reason
            obj.updated_by = request.user
            obj.save()
            audit(request._request, AuditEvent.Action.ORG_DEACTIVATED, obj, reason=reason)
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["get"])
    def history(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        events = AuditEvent.objects.filter(
            entity_type=self.model.entity_type, entity_id=str(obj.pk)
        ).order_by("-created_at", "-id")
        page = self.paginate_queryset(events)
        data = [
            {
                "id": event.id,
                "created_at": event.created_at,
                "action": event.action,
                "action_label": event.get_action_display(),
                "username": event.username,
                "result": event.details.get("result", ""),
                "reason": event.details.get("reason", ""),
                "changes": event.changes or event.details.get("changes", {}),
                "correlation_id": event.correlation_id,
            }
            for event in (page if page is not None else events)
        ]
        return self.get_paginated_response(data)


class CompanyViewSet(OrganizationViewSet):
    model = Company
    serializer_class = CompanySerializer
    search_fields = ["code", "legal_name", "trade_name", "tax_id"]
    ordering_fields = {
        **OrganizationViewSet.ordering_fields,
        "name": "trade_name",
        "trade_name": "trade_name",
        "legal_name": "legal_name",
        "country": "country",
    }
    default_ordering = ["trade_name"]

    def get_queryset(self) -> QuerySet[Any]:
        queryset = super().get_queryset()
        if self.action == "list" and self.request.query_params.get("country"):
            queryset = queryset.filter(country=self.request.query_params["country"].strip().upper())
        return queryset

    def required_create_perms(self) -> tuple[str, ...]:
        return (PERM_ADD_COMPANY,)

    def authorize_create(self, data: dict[str, Any]) -> None:
        if not self.scope.can_create_company():
            self.deny("create")

    def dependents(self, obj: Model) -> dict[str, int]:
        return {"sites": Site.objects.filter(company=obj).count()}

    @action(detail=True, methods=["get"])
    def logo(self, request: Request, pk: str | None = None) -> HttpResponse:
        """Logo de una empresa visible (PNG o JPG). Se carga desde la administración."""
        logo = CompanyLogo.objects.filter(company=self.get_object()).first()
        if logo is None:
            raise NotFound("La empresa no tiene logo.")
        content = bytes(logo.content)
        response = HttpResponse(content, content_type=logo_content_type(content))
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        # La ruta lleva la versión del logo: la copia del navegador nunca queda vieja.
        response["Cache-Control"] = "private, max-age=86400"
        return response


class SiteViewSet(OrganizationViewSet):
    model = Site
    serializer_class = SiteSerializer
    select = ["company"]
    uuid_filters = {"company": "company_id"}
    search_fields = ["code", "name", "city"]
    ordering_fields = {**OrganizationViewSet.ordering_fields, "city": "city"}

    def required_create_perms(self) -> tuple[str, ...]:
        return (PERM_ADD_SITE,)

    def authorize_create(self, data: dict[str, Any]) -> None:
        if not self.scope.can_create_site():
            self.deny("create")

    def dependents(self, obj: Model) -> dict[str, int]:
        return {"plants": Plant.objects.filter(site=obj).count()}


class PlantViewSet(OrganizationViewSet):
    model = Plant
    serializer_class = PlantSerializer
    select = ["site", "site__company"]
    uuid_filters = {"company": "site__company_id", "site": "site_id"}
    search_fields = ["code", "name", "site__name"]
    ordering_fields = {**OrganizationViewSet.ordering_fields, "site": "site__name"}

    def authorize_create(self, data: dict[str, Any]) -> None:
        if not self.scope.can_manage_company(data["site"].company_id):
            self.deny("create")

    def dependents(self, obj: Model) -> dict[str, int]:
        return {
            "areas": Area.objects.filter(plant=obj).count(),
            "lines": ProductionLine.objects.filter(plant=obj).count(),
            "shifts": Shift.objects.filter(plant=obj).count(),
        }


class PlantChildViewSet(OrganizationViewSet):
    def required_create_perms(self) -> tuple[str, ...]:
        return (PERM_MANAGE_COMPANY, PERM_MANAGE_PLANT)

    def plant_of(self, data: dict[str, Any]) -> Plant:
        return data["plant"]

    def authorize_create(self, data: dict[str, Any]) -> None:
        if not self.scope.can_manage_plant(self.plant_of(data)):
            self.deny("create")


class AreaViewSet(PlantChildViewSet):
    model = Area
    serializer_class = AreaSerializer
    select = ["plant", "plant__site", "parent"]
    uuid_filters = {
        "company": "plant__site__company_id",
        "plant": "plant_id",
        "parent": "parent_id",
    }
    ordering_fields = {**OrganizationViewSet.ordering_fields, "sort_order": "sort_order"}
    default_ordering = ["sort_order", "name"]

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        if params.get("root") and parse_bool("root", params["root"]):
            queryset = queryset.filter(parent__isnull=True)
        return queryset

    def dependents(self, obj: Model) -> dict[str, int]:
        return {
            "children": Area.objects.filter(parent=obj).count(),
            "lines": ProductionLine.objects.filter(area=obj).count(),
        }


class ProductionLineViewSet(PlantChildViewSet):
    model = ProductionLine
    serializer_class = ProductionLineSerializer
    select = ["plant", "plant__site", "area"]
    uuid_filters = {"company": "plant__site__company_id", "plant": "plant_id", "area": "area_id"}
    search_fields = ["code", "name", "area__name"]
    ordering_fields = {
        **OrganizationViewSet.ordering_fields,
        "sort_order": "sort_order",
        "area": "area__name",
        "nominal_capacity": "nominal_capacity",
    }
    default_ordering = ["sort_order", "name"]

    def plant_of(self, data: dict[str, Any]) -> Plant:
        return data["area"].plant


class ShiftViewSet(PlantChildViewSet):
    model = Shift
    serializer_class = ShiftSerializer
    select = ["plant", "plant__site"]
    uuid_filters = {"company": "plant__site__company_id", "plant": "plant_id"}
    ordering_fields = {
        **OrganizationViewSet.ordering_fields,
        "start_time": "start_time",
        "effective_from": "effective_from",
    }
    default_ordering = ["start_time", "name"]

    def get_queryset(self) -> QuerySet[Any]:
        return super().get_queryset().prefetch_related("breaks")

    def extra_filters(self, queryset: QuerySet[Any], params: Any) -> QuerySet[Any]:
        if params.get("date"):
            day = parse_date("date", params["date"])
            queryset = queryset.filter(effective_from__lte=day).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gte=day)
            )
        return queryset

    def before_activate(self, obj: Model) -> None:
        assert isinstance(obj, Shift)
        Plant.objects.select_for_update().filter(pk=obj.plant_id).first()
        clashes = overlapping_shifts(
            obj.plant, obj.start_time, obj.end_time, obj.effective_from, obj.effective_to, obj.pk
        )
        if clashes:
            codes = ", ".join(shift.code for shift in clashes)
            raise Conflict(
                f"No se puede activar: se solapa con turnos vigentes ({codes}).",
                code="shift_overlap",
            )


# --- Árbol, catálogos y contexto ---------------------------------------------------------------


class _OrganizationAPIView(APIView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]


class TreePermission(BasePermission):
    perms = (
        "organization.view_company",
        "organization.view_site",
        "organization.view_plant",
        "organization.view_area",
        "organization.view_productionline",
    )

    def has_permission(self, request: Request, view: Any) -> bool:
        return bool(request.user.has_perms(self.perms))


def _node(obj: OrganizationalModel, **extra: Any) -> dict[str, Any]:
    return {
        "id": obj.pk,
        "code": obj.code,  # type: ignore[attr-defined]
        "name": obj.display_name,
        "is_active": obj.is_active,
        **extra,
    }


class TreeView(_OrganizationAPIView):
    """Árbol Empresa > Sede > Planta > Área (anidadas) > Línea con 5 consultas en total."""

    permission_classes = [IsAuthenticated, TreePermission]

    def get(self, request: Request) -> Response:
        scope = get_scope(request)
        params = request.query_params
        include_inactive = parse_bool("include_inactive", params.get("include_inactive", "true"))
        companies = scope.visible(Company)
        sites = scope.visible(Site)
        plants = scope.visible(Plant).select_related("site")
        areas = scope.visible(Area)
        lines = scope.visible(ProductionLine)

        if params.get("plant"):
            plant_id = parse_uuid("plant", params["plant"])
            plant = plants.filter(pk=plant_id).first()
            if plant is None:
                raise NotFound(MESSAGES["not_found"])
            companies = companies.filter(pk=plant.site.company_id)
            sites = sites.filter(pk=plant.site_id)
            plants = plants.filter(pk=plant_id)
            areas = areas.filter(plant_id=plant_id)
            lines = lines.filter(plant_id=plant_id)
        if params.get("company"):
            company_id = parse_uuid("company", params["company"])
            if not companies.filter(pk=company_id).exists():
                raise NotFound(MESSAGES["not_found"])
            companies = companies.filter(pk=company_id)
            sites = sites.filter(company_id=company_id)
            plants = plants.filter(site__company_id=company_id)
            areas = areas.filter(plant__site__company_id=company_id)
            lines = lines.filter(plant__site__company_id=company_id)
        if not include_inactive:
            companies, sites, plants, areas, lines = (
                qs.filter(is_active=True) for qs in (companies, sites, plants, areas, lines)
            )

        line_map: dict[Any, list[dict[str, Any]]] = {}
        for line in lines.order_by("sort_order", "name", "id"):
            line_map.setdefault(line.area_id, []).append(
                _node(
                    line,
                    nominal_capacity=(
                        str(line.nominal_capacity) if line.nominal_capacity is not None else None
                    ),
                    capacity_unit=line.capacity_unit,
                )
            )
        area_nodes: dict[Any, dict[str, Any]] = {}
        area_list = list(areas.order_by("sort_order", "name", "id"))
        for area in area_list:
            area_nodes[area.pk] = _node(
                area, sort_order=area.sort_order, lines=line_map.get(area.pk, []), children=[]
            )
        roots_by_plant: dict[Any, list[dict[str, Any]]] = {}
        for area in area_list:
            node = area_nodes[area.pk]
            if area.parent_id and area.parent_id in area_nodes:
                area_nodes[area.parent_id]["children"].append(node)
            else:
                roots_by_plant.setdefault(area.plant_id, []).append(node)
        plants_by_site: dict[Any, list[dict[str, Any]]] = {}
        for plant in plants.order_by("name", "id"):
            plants_by_site.setdefault(plant.site_id, []).append(
                _node(plant, timezone=plant.timezone, areas=roots_by_plant.get(plant.pk, []))
            )
        sites_by_company: dict[Any, list[dict[str, Any]]] = {}
        for site in sites.order_by("name", "id"):
            sites_by_company.setdefault(site.company_id, []).append(
                _node(site, city=site.city, plants=plants_by_site.get(site.pk, []))
            )
        data = [
            _node(company, sites=sites_by_company.get(company.pk, []))
            for company in companies.order_by("trade_name", "id")
        ]
        return Response({"companies": data})


class CatalogsView(_OrganizationAPIView):
    """Valores permitidos para país y zona horaria."""

    def get(self, request: Request) -> Response:
        return Response(
            {
                "countries": sorted(COUNTRY_CODES),
                "timezones": sorted(available_timezones()),
            }
        )


class ContextSerializer(serializers.Serializer):  # type: ignore[type-arg]
    company = serializers.UUIDField()
    plant = serializers.UUIDField(allow_null=True, required=False)


def _company_option(company: Company) -> dict[str, Any]:
    return {
        "id": company.pk,
        "code": company.code,
        "name": company.trade_name,
        "country": company.country,
        "timezone": company.timezone,
        "logo_url": logo_url(company),
    }


def _plant_option(plant: Plant) -> dict[str, Any]:
    return {
        "id": plant.pk,
        "code": plant.code,
        "name": plant.name,
        "timezone": plant.timezone,
        "company": plant.site.company_id,
        "site": plant.site_id,
        "site_name": plant.site.name,
    }


class ContextView(_OrganizationAPIView):
    """Empresa y planta activas. Solo ofrece organizaciones activas dentro del alcance."""

    def options(self, scope: Scope) -> tuple[list[Company], list[Plant]]:
        companies = list(scope.visible(Company).filter(is_active=True).order_by("trade_name", "id"))
        plants = list(
            scope.visible(Plant)
            .filter(is_active=True, site__is_active=True, site__company__is_active=True)
            .select_related("site")
            .order_by("name", "id")
        )
        return companies, plants

    def payload(self, request: Request, saved: UserContext | None = None) -> dict[str, Any]:
        scope = get_scope(request)
        companies, plants = self.options(scope)
        if saved is None:
            saved = UserContext.objects.filter(user=request.user).first()
        company = next((c for c in companies if saved and c.pk == saved.company_id), None)
        if company is None and companies:
            company = companies[0]
        company_plants = [p for p in plants if company and p.site.company_id == company.pk]
        plant = next((p for p in company_plants if saved and p.pk == saved.plant_id), None)
        if plant is None and company_plants:
            plant = company_plants[0]
        permissions = sorted(
            perm for perm in request.user.get_all_permissions() if perm.startswith("organization.")
        )
        return {
            "company": _company_option(company) if company else None,
            "plant": _plant_option(plant) if plant else None,
            "companies": [_company_option(c) for c in companies],
            "plants": [_plant_option(p) for p in plants],
            "permissions": permissions,
        }

    def get(self, request: Request) -> Response:
        return Response(self.payload(request))

    def put(self, request: Request) -> Response:
        data = ContextSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        scope = get_scope(request)
        companies, plants = self.options(scope)
        company = next((c for c in companies if c.pk == data.validated_data["company"]), None)
        if company is None:
            raise ValidationError({"company": ["Empresa no disponible para tu usuario."]})
        plant_id = data.validated_data.get("plant")
        plant = None
        if plant_id is not None:
            plant = next(
                (p for p in plants if p.pk == plant_id and p.site.company_id == company.pk), None
            )
            if plant is None:
                raise ValidationError({"plant": ["Planta no disponible en la empresa elegida."]})
        with transaction.atomic():
            context, _ = UserContext.objects.select_for_update().get_or_create(user=request.user)
            previous = {"company": context.company_id, "plant": context.plant_id}
            context.company = company
            context.plant = plant
            context.save()
            if previous != {"company": company.pk, "plant": getattr(plant, "pk", None)}:
                audit(
                    request._request,
                    AuditEvent.Action.CONTEXT_CHANGED,
                    plant or company,
                    previous=previous,
                    current={"company": company.pk, "plant": getattr(plant, "pk", None)},
                )
        return Response(self.payload(request, context))
