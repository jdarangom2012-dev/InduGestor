"""API v1 de recetas (``/api/v1/recipe-types/``, ``/api/v1/recipes/``, ``/api/v1/recipe-versions/``).

Las vistas validan el formato y delegan en ``services`` (escrituras y reglas), ``scaling``,
``compare`` y ``access`` (visibilidad). Fuera del alcance: 404. Visible sin permiso: 403,
auditado como ``recipes.denied``.
"""

import uuid
from datetime import date
from typing import Any, ClassVar

from django.db.models import Model, Q, QuerySet
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.assets.configuration import decimal_text
from apps.catalog.conversion import ConversionError, parse_quantity
from apps.catalog.models import Product, UnitOfMeasure
from apps.catalog.serializers import DecimalJSONParser, unit_ref
from apps.catalog.views import parse_bool, parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.errors import Conflict
from apps.common.pagination import StandardPagination
from apps.organization.models import Company

from . import access as perms
from . import services
from .access import RecipesAccess, get_access
from .audit import audit_denied
from .compare import compare
from .models import (
    Recipe,
    RecipeAttachment,
    RecipePolicy,
    RecipeType,
    RecipeVersion,
    VersionStatus,
)
from .scaling import FACTOR_PLACES, ScaleError, line_percent, q, scale
from .serializers import (
    AttachmentSerializer,
    CloneSerializer,
    CommentSerializer,
    ComponentsSerializer,
    ParametersSerializer,
    PolicyWriteSerializer,
    ReasonSerializer,
    RecipeSerializer,
    RecipeTypeSerializer,
    VersionDetailSerializer,
    VersionSerializer,
    VersionWriteSerializer,
    attachment_data,
    policy_data,
)

PAGE = frozenset({"page", "page_size"})
LIST = PAGE | {"search", "ordering"}


class RecipesViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    """Base: sesión, permisos, parámetros estrictos, filtros, orden y auditoría de rechazos."""

    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    model: ClassVar[type[Model]]
    select: ClassVar[tuple[str, ...]] = ("company", "created_by", "updated_by")
    search_fields: ClassVar[tuple[str, ...]] = ("code", "name")
    ordering_fields: ClassVar[dict[str, str]] = {
        "code": "code",
        "name": "name",
        "created_at": "created_at",
        "updated_at": "updated_at",
        "is_active": "is_active",
    }
    default_ordering: ClassVar[tuple[str, ...]] = ("code",)
    uuid_filters: ClassVar[dict[str, str]] = {"company": "company_id"}
    choice_filters: ClassVar[dict[str, Any]] = {}
    bool_filters: ClassVar[tuple[str, ...]] = ("is_active",)
    action_params: ClassVar[dict[str, frozenset[str]]] = {}

    @property
    def access(self) -> RecipesAccess:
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
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.RecipesDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
                getattr(exc, "entity_type", "") or self.entity_type,
                getattr(exc, "operation", self.action or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)

    # --- Consultas -----------------------------------------------------------------------------

    def visible_q(self) -> Q:
        return self.access.recipes_q()

    def base_queryset(self) -> QuerySet[Any]:
        return self.model._default_manager.select_related(*self.select).filter(self.visible_q())

    def filter_list(self, queryset: QuerySet[Any]) -> QuerySet[Any]:
        params = self.request.query_params
        for name, lookup in self.uuid_filters.items():
            if params.get(name):
                queryset = queryset.filter(**{lookup: parse_uuid(name, params[name])})
        for name, choices in self.choice_filters.items():
            if params.get(name):
                value = params[name]
                if value not in choices.values:
                    allowed = ", ".join(choices.values)
                    raise ValidationError({name: [f"Valor no válido. Usa: {allowed}."]})
                queryset = queryset.filter(**{name: value})
        for name in self.bool_filters:
            if params.get(name):
                queryset = queryset.filter(**{name: parse_bool(name, params[name])})
        term = params.get("search", "").strip()
        if term:
            if len(term) > 100:
                raise ValidationError({"search": ["Máximo 100 caracteres."]})
            condition = Q()
            for name in self.search_fields:
                condition |= Q(**{f"{name}__icontains": term})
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

    def respond(
        self, obj: Any, serializer_class: Any = None, status_code: int = status.HTTP_200_OK
    ) -> Response:
        serializer = serializer_class or self.get_serializer_class()
        fresh = self.find(self.base_queryset_for(serializer), str(obj.pk))
        return Response(
            serializer(fresh, context=self.get_serializer_context()).data, status=status_code
        )

    def base_queryset_for(self, serializer_class: Any) -> QuerySet[Any]:
        return self.base_queryset()

    def parse(self, serializer_class: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        data = self.request.data
        if not hasattr(data, "keys"):
            raise ValidationError({"non_field_errors": ["Envía un objeto JSON."]})
        context = {**self.get_serializer_context(), **kwargs.pop("context", {})}
        serializer = serializer_class(*args, data=data, context=context, **kwargs)
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def require_any(self, perm: str, operation: str = "create") -> None:
        """Rechaza pronto a quien no tiene el permiso en ningún alcance."""
        if not self.access.authz.has_perm(perm):
            raise services.RecipesDenied(self.entity_type, operation)

    def reason(self) -> str:
        return str(self.parse(ReasonSerializer)["reason"])

    def _set_active(self, active: bool, perm: str, service: Any) -> Response:
        obj = self.get_object()
        if not self.access.can(perm, obj.company_id):
            raise services.RecipesDenied(
                self.entity_type, "activate" if active else "deactivate", obj
            )
        return self.respond(service(self.request._request, self.access, obj, active, self.reason()))


# --- Tipos de receta ----------------------------------------------------------------------------


class RecipeTypeViewSet(RecipesViewSet):
    model = RecipeType
    serializer_class = RecipeTypeSerializer

    def visible_q(self) -> Q:
        return self.access.types_q()

    def create(self, request: Request) -> Response:
        self.require_any(perms.MANAGE_TYPES)
        data = self.parse(RecipeTypeSerializer)
        obj = services.create_type(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if not self.access.can(perms.MANAGE_TYPES, obj.company_id):
            raise services.RecipesDenied(obj.entity_type, "update", obj)
        data = self.parse(RecipeTypeSerializer, obj, partial=True)
        return self.respond(services.update_type(request._request, self.access, obj, data))

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(True, perms.MANAGE_TYPES, services.set_type_active)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(False, perms.MANAGE_TYPES, services.set_type_active)


# --- Política de la empresa ---------------------------------------------------------------------


class RecipePolicyViewSet(RecipesViewSet):
    """``/api/v1/recipe-policies/{company_id}/``: la política única de recetas de la empresa.

    La consulta quien ve recetas de la empresa; la cambia solo ``recipes.manage_policy`` con
    alcance corporativo, con motivo y auditoría. Sin registro guardado rige el valor por defecto.
    """

    model = RecipePolicy

    def company(self) -> Company:
        pk = self.kwargs.get("pk", "")
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        visible = self.access.visible_companies()
        if visible is not None and uuid.UUID(str(pk)) not in visible:
            raise Http404
        return get_object_or_404(Company, pk=pk)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        company = self.company()
        policy = services.policy_of(company)
        return Response(policy_data(policy, self.access.can(perms.MANAGE_POLICY, company.pk)))

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        company = self.company()
        if not self.access.can(perms.MANAGE_POLICY, company.pk):
            raise services.RecipesDenied(
                RecipePolicy.entity_type, "update_policy", company_id=company.pk
            )
        data = self.parse(PolicyWriteSerializer)
        reason = str(data.pop("reason"))
        policy = services.update_policy(request._request, self.access, company, data, reason)
        return Response(policy_data(policy, True))


# --- Recetas ------------------------------------------------------------------------------------


class RecipeViewSet(RecipesViewSet):
    model = Recipe
    serializer_class = RecipeSerializer
    select = ("company", "product", "recipe_type", "created_by", "updated_by")
    search_fields = ("code", "name", "product__code", "product__name")
    uuid_filters = {
        "company": "company_id",
        "product": "product_id",
        "recipe_type": "recipe_type_id",
    }
    ordering_fields = {
        **RecipesViewSet.ordering_fields,
        "product": "product__code",
        "recipe_type": "recipe_type__code",
    }
    action_params = {"versions": PAGE | {"status"}}

    def create(self, request: Request) -> Response:
        self.require_any(perms.CREATE)
        data = self.parse(RecipeSerializer)
        obj = services.create_recipe(request._request, self.access, data)
        return self.respond(obj, status_code=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        obj = self.get_object()
        if not self.access.can(perms.CREATE, obj.company_id):
            raise services.RecipesDenied(obj.entity_type, "update", obj)
        data = self.parse(RecipeSerializer, obj, partial=True)
        return self.respond(services.update_recipe(request._request, self.access, obj, data))

    @action(detail=True, methods=["post"])
    def activate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(True, perms.CREATE, services.set_recipe_active)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        return self._set_active(False, perms.CREATE, services.set_recipe_active)

    @action(detail=True, methods=["get", "post"])
    def versions(self, request: Request, pk: str | None = None) -> Response:
        recipe = self.get_object()
        if request.method == "POST":
            if not self.access.can(perms.CREATE, recipe.company_id):
                raise services.RecipesDenied(recipe.entity_type, "create_version", recipe)
            data = self.parse(VersionWriteSerializer)
            version = services.create_version(request._request, self.access, recipe, data)
            view = RecipeVersionViewSet(request=request, format_kwarg=None, kwargs={})
            view.action = "retrieve"
            return view.respond(version, VersionDetailSerializer, status.HTTP_201_CREATED)
        queryset = version_queryset(self.access).filter(recipe=recipe)
        value = request.query_params.get("status", "")
        if value:
            if value not in VersionStatus.values:
                allowed = ", ".join(VersionStatus.values)
                raise ValidationError({"status": [f"Valor no válido. Usa: {allowed}."]})
            queryset = queryset.filter(status=value)
        return self.paginated(queryset.order_by("-version_no", "id"), VersionSerializer)


# --- Versiones ----------------------------------------------------------------------------------


def version_queryset(access: RecipesAccess) -> QuerySet[RecipeVersion]:
    return RecipeVersion.objects.select_related(
        "recipe__company",
        "recipe__product",
        "recipe__recipe_type",
        "base_uom",
        "cloned_from",
        "created_by",
        "submitted_by",
        "approved_by",
        "obsoleted_by",
    ).filter(access.versions_q())


class RecipeVersionViewSet(RecipesViewSet):
    model = RecipeVersion
    serializer_class = VersionDetailSerializer
    search_fields = ("recipe__code", "recipe__name", "recipe__product__code")
    uuid_filters = {
        "company": "company_id",
        "recipe": "recipe_id",
        "product": "recipe__product_id",
    }
    choice_filters = {"status": VersionStatus}
    bool_filters = ()
    ordering_fields = {
        "recipe": "recipe__code",
        "version_no": "version_no",
        "status": "status",
        "effective_from": "effective_from",
        "created_at": "created_at",
        "updated_at": "updated_at",
    }
    default_ordering = ("recipe__code", "-version_no")
    action_params = {
        "scale": frozenset({"quantity", "uom"}),
        "compare": frozenset({"other"}),
        "validate_content": frozenset(),
    }

    def base_queryset(self) -> QuerySet[Any]:
        return version_queryset(self.access)

    def list(self, request: Request) -> Response:
        return self.paginated(self.filter_list(self.base_queryset()), VersionSerializer)

    def _authorized(self, perm: str, operation: str) -> RecipeVersion:
        version: RecipeVersion = self.get_object()
        if not self.access.can(perm, version.company_id):
            raise services.RecipesDenied(version.entity_type, operation, version)
        return version

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.EDIT_DRAFT, "update")
        data = self.parse(VersionWriteSerializer, partial=True, context={"version": version})
        return self.respond(services.update_version(request._request, self.access, version, data))

    @action(detail=True, methods=["put"])
    def components(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.EDIT_DRAFT, "replace_components")
        rows = self.parse(ComponentsSerializer)["components"]
        return self.respond(
            services.replace_components(request._request, self.access, version, rows)
        )

    @action(detail=True, methods=["put"])
    def parameters(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.EDIT_DRAFT, "replace_parameters")
        rows = self.parse(ParametersSerializer)["parameters"]
        return self.respond(
            services.replace_parameters(request._request, self.access, version, rows)
        )

    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def attachments(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.EDIT_DRAFT, "add_attachment")
        data = self.parse(AttachmentSerializer)
        upload = data["file"]
        name = str(upload.name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name or len(name) > 200 or any(ord(char) < 32 for char in name):
            raise ValidationError({"file": ["Nombre de archivo no válido."]})
        if upload.size > services.ATTACHMENT_MAX_BYTES:
            raise ValidationError({"file": ["El archivo supera 10 MB."]})
        item = services.add_attachment(
            request._request,
            self.access,
            version,
            file_name=name,
            content=upload.read(),
            document_type=data["document_type"],
            is_binding=data["is_binding"] == "true",
        )
        return Response(attachment_data(item), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def clone(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.CREATE, "clone")
        data = self.parse(CloneSerializer)
        created = services.clone_version(request._request, self.access, version, data)
        return self.respond(created, status_code=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def submit(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.SUBMIT, "submit")
        comment = self.parse(CommentSerializer).get("comment", "")
        return self.respond(services.submit(request._request, self.access, version, comment))

    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.APPROVE, "approve")
        comment = self.parse(CommentSerializer).get("comment", "")
        return self.respond(services.approve(request._request, self.access, version, comment))

    @action(detail=True, methods=["post"], url_path="return")
    def return_to_draft(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.APPROVE, "return")
        return self.respond(
            services.return_to_draft(request._request, self.access, version, self.reason())
        )

    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.APPROVE, "reject")
        return self.respond(services.reject(request._request, self.access, version, self.reason()))

    @action(detail=True, methods=["post"])
    def obsolete(self, request: Request, pk: str | None = None) -> Response:
        version = self._authorized(perms.OBSOLETE, "obsolete")
        return self.respond(
            services.obsolete(request._request, self.access, version, self.reason())
        )

    @action(detail=True, methods=["get"], url_path="validate")
    def validate_content(self, request: Request, pk: str | None = None) -> Response:
        version = self.get_object()
        found = services.content_issues(version)
        return Response({"valid": not found, "issues": [issue.as_dict() for issue in found]})

    @action(detail=True, methods=["get"])
    def scale(self, request: Request, pk: str | None = None) -> Response:
        version: RecipeVersion = self.get_object()
        params = request.query_params
        try:
            requested = parse_quantity(params.get("quantity"), "quantity")
        except ConversionError as error:
            raise ValidationError({error.field: [error.message]}) from None
        unit = version.base_uom
        if params.get("uom"):
            unit = UnitOfMeasure.objects.filter(
                pk=parse_uuid("uom", params["uom"]), is_active=True
            ).first()
            if unit is None:
                raise ValidationError({"uom": ["No existe o no tienes acceso."]})
        components = list(
            version.components.select_related("material__base_uom", "uom").order_by("line_no")
        )
        try:
            result = scale(version, components, requested, unit)
        except ScaleError as error:
            if error.code in ("invalid_quantity", "uom_not_convertible"):
                raise ValidationError({error.field: [error.message]}) from None
            raise Conflict(error.message, code=error.code) from None
        return Response(
            {
                "version": {
                    "id": str(version.pk),
                    "version_no": version.version_no,
                    "status": version.status,
                    "content_hash": version.content_hash,
                },
                "requested_quantity": decimal_text(result.requested),
                "requested_uom": unit_ref(result.requested_uom),
                "quantity": decimal_text(result.quantity),
                "base_quantity": decimal_text(version.base_quantity),
                "base_uom": unit_ref(version.base_uom),
                "factor": decimal_text(q(result.factor, FACTOR_PLACES)),
                "exact_total": decimal_text(result.exact_total),
                "total": decimal_text(result.total),
                "residual": decimal_text(result.residual),
                "residual_tolerance": decimal_text(result.residual_tolerance),
                "balance_line": result.balance_line,
                "lines": [
                    {
                        "line_no": line.component.line_no,
                        "sequence": line.component.sequence,
                        "phase": line.component.phase,
                        "material": {
                            "id": str(line.component.material_id),
                            "code": line.component.material.code,
                            "name": line.component.material.name,
                        },
                        "uom": unit_ref(line.component.uom),
                        "base_quantity": decimal_text(line.component.quantity),
                        "percent": decimal_text(line_percent(line.component, version)),
                        "exact_quantity": decimal_text(line.exact),
                        "quantity": decimal_text(line.quantity),
                        "adjustment": decimal_text(line.adjustment),
                        "tolerance_mode": line.component.tolerance_mode,
                        "min_quantity": decimal_text(q(line.quantity - line.lower_limit)),
                        "max_quantity": decimal_text(q(line.quantity + line.upper_limit)),
                        "optional": line.component.optional,
                        "is_balance": line.component.is_balance,
                    }
                    for line in result.lines
                ],
            }
        )

    @action(detail=True, methods=["get"])
    def compare(self, request: Request, pk: str | None = None) -> Response:
        version: RecipeVersion = self.get_object()
        other_id = request.query_params.get("other", "")
        if not other_id:
            raise ValidationError({"other": ["Indica la versión con la que se compara."]})
        parse_uuid("other", other_id)
        other = self.find(self.base_queryset(), other_id)
        for item in (version, other):
            if not self.access.can_compare(item.company_id):
                raise services.RecipesDenied(item.entity_type, "compare", item)
        if other.company_id != version.company_id:
            raise ValidationError({"other": ["Solo se comparan versiones de la misma empresa."]})
        context = self.get_serializer_context()
        return Response(
            {
                "base": VersionSerializer(version, context=context).data,
                "other": VersionSerializer(other, context=context).data,
                **compare(version, other),
            }
        )


# --- Adjuntos -----------------------------------------------------------------------------------


class AttachmentViewSet(RecipesViewSet):
    model = RecipeAttachment
    http_method_names = ["get", "delete", "head", "options"]

    def base_queryset(self) -> QuerySet[Any]:
        versions = RecipeVersion.objects.filter(self.access.versions_q()).values("pk")
        return RecipeAttachment.objects.select_related("version").filter(version__in=versions)

    def download(self, request: Request, pk: str | None = None) -> HttpResponse:
        item: RecipeAttachment = self.get_object()
        response = HttpResponse(bytes(item.content), content_type=item.content_type)
        safe = "".join(char if char.isalnum() or char in "._- " else "_" for char in item.file_name)
        response["Content-Disposition"] = f'attachment; filename="{safe}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response

    def destroy(self, request: Request, pk: str | None = None) -> Response:
        item: RecipeAttachment = self.get_object()
        if not self.access.can(perms.EDIT_DRAFT, item.company_id):
            raise services.RecipesDenied(item.entity_type, "remove_attachment", item)
        services.remove_attachment(request._request, self.access, item)
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Versiones elegibles de un producto ---------------------------------------------------------


class EligibleVersionsViewSet(RecipesViewSet):
    model = RecipeVersion
    action_params = {"eligible": frozenset({"date"})}

    def eligible(self, request: Request, pk: str | None = None) -> Response:
        try:
            product_id = uuid.UUID(str(pk))
        except ValueError:
            raise Http404 from None
        companies = self.access.visible_companies()
        products = Product.objects.all()
        if companies is not None:
            products = products.filter(company_id__in=companies)
        product = get_object_or_404(products, pk=product_id)
        raw = request.query_params.get("date", "")
        if raw:
            try:
                on = date.fromisoformat(raw)
            except ValueError:
                raise ValidationError({"date": ["Usa el formato AAAA-MM-DD."]}) from None
        else:
            on = timezone.localdate(timezone=_zone(product.company.timezone))
        queryset = services.eligible_versions(product.pk, on).filter(self.access.versions_q())
        context = self.get_serializer_context()
        return Response(
            {
                "product": {"id": str(product.pk), "code": product.code, "name": product.name},
                "date": on.isoformat(),
                "results": VersionSerializer(queryset, many=True, context=context).data,
            }
        )


def _zone(name: str) -> Any:
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - zona inválida: UTC
        return ZoneInfo("UTC")
