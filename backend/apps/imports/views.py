"""API v1 de importación de órdenes (perfiles, equivalencias, política y lotes).

Fuera del alcance: 404. Visible sin permiso: 403, auditado como ``imports.denied``. La carga
solo analiza; la confirmación crea o actualiza borradores. Nada se transmite al SCADA ni al PLC.
"""

import csv
import io
import uuid
from typing import Any, ClassVar

from django.db.models import Model, Prefetch, Q, QuerySet
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.audit.views import safe_cell
from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import parse_bool, parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.orders.audit import audit_denied
from apps.organization.models import Company

from . import access as perms
from . import definition as schema
from . import services
from .access import ImportsAccess, get_access
from .models import (
    BatchStatus,
    CodeMapping,
    Comparison,
    ImportBatch,
    ImportMessage,
    ImportPolicy,
    ImportProfile,
    ImportProfileVersion,
    MappingKind,
    Severity,
    StagedOrderLine,
    StagedStatus,
)
from .serializers import (
    CloneSerializer,
    MappingSerializer,
    PolicySerializer,
    ProfileCreateSerializer,
    ProfileUpdateSerializer,
    ReasonSerializer,
    UploadSerializer,
    ValidateSerializer,
    VersionWriteSerializer,
    batch_data,
    line_data,
    mapping_data,
    message_data,
    policy_data,
    profile_data,
    staged_data,
    version_data,
)

PAGE = frozenset({"page", "page_size"})


def choice(name: str, value: str, options: Any) -> str:
    if value not in options.values:
        raise ValidationError({name: [f"Usa: {', '.join(options.values)}."]})
    return value


class ImportsViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]
    parser_classes = [DecimalJSONParser]
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "head", "options"]

    model: ClassVar[type[Model]]
    list_params: ClassVar[frozenset[str]] = PAGE
    action_params: ClassVar[dict[str, frozenset[str]]] = {}

    @property
    def access(self) -> ImportsAccess:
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
        if not self.access.can_use():
            raise PermissionDenied()

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.ImportsDenied
        )
        if isinstance(exc, PermissionDenied) and sensitive and request.user.is_authenticated:
            audit_denied(
                request._request,
                "imports.denied",
                getattr(exc, "entity_type", "") or self.entity_type,
                getattr(exc, "operation", self.action or request.method or ""),
                company_id=getattr(exc, "company_id", None),
                plant_id=getattr(exc, "plant_id", None),
                entity_id=getattr(exc, "entity_id", ""),
            )
        return super().handle_exception(exc)

    def base_queryset(self) -> QuerySet[Any]:
        raise NotImplementedError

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

    def uuid_param(self, name: str) -> uuid.UUID | None:
        value = self.request.query_params.get(name, "")
        return parse_uuid(name, value) if value else None

    def visible_company(self, company_id: uuid.UUID, field: str = "company") -> Company:
        companies = self.access.companies(
            perms.VIEW_PROFILES,
            perms.MANAGE_PROFILES,
            perms.MANAGE_MAPPINGS,
            perms.MANAGE_POLICY,
            perms.UPLOAD,
        )
        found = Company.objects.filter(pk=company_id).first()
        if found is None or (companies is not None and company_id not in companies):
            raise ValidationError({field: [services.NOT_VISIBLE]})
        return found


# --- Perfiles -------------------------------------------------------------------------------------


class ProfileViewSet(ImportsViewSet):
    model = ImportProfile
    list_params = PAGE | {"company", "is_active", "search"}

    def base_queryset(self) -> QuerySet[Any]:
        return (
            ImportProfile.objects.filter(self.access.profiles_q())
            .select_related("company")
            .prefetch_related(
                Prefetch(
                    "versions",
                    queryset=ImportProfileVersion.objects.select_related(
                        "approved_by", "created_by"
                    ),
                )
            )
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        company = self.uuid_param("company")
        if company is not None:
            queryset = queryset.filter(company_id=company)
        if request.query_params.get("is_active"):
            queryset = queryset.filter(
                is_active=parse_bool("is_active", request.query_params["is_active"])
            )
        term = request.query_params.get("search", "").strip()[:100]
        if term:
            queryset = queryset.filter(Q(code__icontains=term) | Q(name__icontains=term))
        return self.page(
            queryset.order_by("company__code", "code", "id"),
            lambda p: profile_data(p, self.access),
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(profile_data(self.get_object(), self.access, versions=True))

    def create(self, request: Request) -> Response:
        data = self.parse(ProfileCreateSerializer)
        company = self.visible_company(data.pop("company"))
        definition = data.pop("definition")
        profile = services.create_profile(
            request._request, self.access, company.pk, data, definition
        )
        fresh = self.find(self.base_queryset(), str(profile.pk))
        return Response(
            profile_data(fresh, self.access, versions=True), status=status.HTTP_201_CREATED
        )

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        profile = self.get_object()
        data = self.parse(ProfileUpdateSerializer)
        if not data:
            raise ValidationError({"non_field_errors": ["No hay cambios."]})
        services.update_profile(request._request, self.access, profile, data)
        fresh = self.find(self.base_queryset(), str(profile.pk))
        return Response(profile_data(fresh, self.access, versions=True))

    @action(detail=True, methods=["post"])
    def versions(self, request: Request, pk: str | None = None) -> Response:
        profile = self.get_object()
        data = self.parse(VersionWriteSerializer)
        if "definition" not in data:
            raise ValidationError({"definition": ["Este campo es obligatorio."]})
        version = services.create_version(
            request._request,
            self.access,
            profile,
            data["definition"],
            data.get("change_summary", ""),
        )
        return Response(version_data(version, self.access), status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="validate-definition")
    def validate_definition(self, request: Request) -> Response:
        """Prueba una definición sin guardarla."""
        data = self.parse(ValidateSerializer)
        try:
            normalized = schema.validate(data["definition"])
        except schema.DefinitionErrors as error:
            return Response({"valid": False, "errors": error.errors})
        return Response({"valid": True, "errors": {}, "effective": normalized})


class VersionViewSet(ImportsViewSet):
    model = ImportProfileVersion

    def base_queryset(self) -> QuerySet[Any]:
        return ImportProfileVersion.objects.filter(self.access.profiles_q()).select_related(
            "profile", "approved_by", "created_by"
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(version_data(self.get_object(), self.access))

    def respond(self, version: ImportProfileVersion, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.find(self.base_queryset(), str(version.pk))
        return Response(version_data(fresh, self.access), status=code)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        version = self.get_object()
        data = self.parse(VersionWriteSerializer)
        if not data:
            raise ValidationError({"non_field_errors": ["No hay cambios."]})
        return self.respond(
            services.update_version(
                request._request,
                self.access,
                version,
                data.get("definition"),
                data.get("change_summary"),
            )
        )

    @action(detail=True, methods=["post"])
    def validate(self, request: Request, pk: str | None = None) -> Response:
        version = self.get_object()
        self.parse(_Empty)
        try:
            schema.validate(version.definition)
        except schema.DefinitionErrors as error:
            return Response({"valid": False, "errors": error.errors})
        return Response({"valid": True, "errors": {}})

    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        version = self.get_object()
        reason = self.reason()
        return self.respond(
            services.approve_version(request._request, self.access, version, reason)
        )

    @action(detail=True, methods=["post"])
    def retire(self, request: Request, pk: str | None = None) -> Response:
        version = self.get_object()
        reason = self.reason()
        return self.respond(services.retire_version(request._request, self.access, version, reason))

    @action(detail=True, methods=["post"])
    def clone(self, request: Request, pk: str | None = None) -> Response:
        source = self.get_object()
        data = self.parse(CloneSerializer)
        version = services.create_version(
            request._request,
            self.access,
            source.profile,
            source.definition,
            data.get("change_summary") or f"Clonada de la versión {source.version_no}",
            cloned_from=source,
        )
        return self.respond(version, status.HTTP_201_CREATED)


class _Empty(ReasonSerializer):
    reason = None  # type: ignore[assignment]


# --- Equivalencias y política ------------------------------------------------------------------


class MappingViewSet(ImportsViewSet):
    model = CodeMapping
    list_params = PAGE | {"company", "system", "kind", "is_active", "search"}

    def base_queryset(self) -> QuerySet[Any]:
        return CodeMapping.objects.filter(self.access.mappings_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        params = request.query_params
        company = self.uuid_param("company")
        if company is not None:
            queryset = queryset.filter(company_id=company)
        if params.get("system"):
            queryset = queryset.filter(system__iexact=params["system"][:50])
        if params.get("kind"):
            queryset = queryset.filter(kind=choice("kind", params["kind"], MappingKind))
        if params.get("is_active"):
            queryset = queryset.filter(is_active=parse_bool("is_active", params["is_active"]))
        term = params.get("search", "").strip()[:100]
        if term:
            queryset = queryset.filter(
                Q(external_code__icontains=term) | Q(internal_value__icontains=term)
            )
        return self.page(queryset.order_by("system", "kind", "external_code", "id"), mapping_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(mapping_data(self.get_object()))

    def create(self, request: Request) -> Response:
        data = self.parse(MappingSerializer)
        missing = [n for n in ("company", "system", "kind", "external_code") if n not in data]
        if missing:
            raise ValidationError({name: ["Este campo es obligatorio."] for name in missing})
        company = self.visible_company(data.pop("company"))
        mapping = CodeMapping(company=company)
        mapping = services.save_mapping(request._request, self.access, mapping, data)
        return Response(mapping_data(mapping), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        mapping = self.get_object()
        data = self.parse(MappingSerializer)
        if "company" in data:
            raise ValidationError({"company": ["La empresa de la equivalencia no cambia."]})
        mapping = services.save_mapping(request._request, self.access, mapping, data)
        return Response(mapping_data(mapping))


class PolicyViewSet(ImportsViewSet):
    model = ImportPolicy

    def get_object(self) -> ImportPolicy:
        try:
            company_id = uuid.UUID(str(self.kwargs.get("pk", "")))
        except ValueError:
            raise Http404 from None
        companies = self.access.companies(
            perms.MANAGE_POLICY, perms.VIEW_PROFILES, perms.UPLOAD, perms.CONFIRM, perms.VIEW
        )
        if companies is not None and company_id not in companies:
            raise Http404
        if not Company.objects.filter(pk=company_id).exists():
            raise Http404
        return ImportPolicy.for_company(company_id)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(policy_data(self.get_object()))

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        policy = self.get_object()
        data = self.parse(PolicySerializer)
        if not data:
            raise ValidationError({"non_field_errors": ["No hay cambios."]})
        return Response(
            policy_data(
                services.update_policy(request._request, self.access, policy.company_id, data)
            )
        )


# --- Lotes ---------------------------------------------------------------------------------------


class BatchViewSet(ImportsViewSet):
    model = ImportBatch
    list_params = PAGE | {"plant", "status"}
    action_params: ClassVar[dict[str, frozenset[str]]] = {
        "orders": PAGE | {"comparison", "status", "result"},
        "lines": PAGE | {"staged_order"},
        "messages": PAGE | {"severity"},
        "report": frozenset(),
    }

    def get_parsers(self) -> list[Any]:
        if (
            getattr(self, "action", None) == "create"
            or self.request.method == "POST"
            and (self.request.content_type or "").startswith("multipart/")
        ):
            return [MultiPartParser()]
        return super().get_parsers()

    def base_queryset(self) -> QuerySet[Any]:
        return ImportBatch.objects.filter(self.access.batches_q()).select_related(
            "plant", "profile_version__profile", "created_by", "confirmed_by"
        )

    def get_object(self) -> ImportBatch:
        batch = super().get_object()
        return services.expire_if_due(self.request._request, batch)

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        plant = self.uuid_param("plant")
        if plant is not None:
            queryset = queryset.filter(plant_id=plant)
        if request.query_params.get("status"):
            queryset = queryset.filter(
                status=choice("status", request.query_params["status"], BatchStatus)
            )
        return self.page(
            queryset.order_by("-created_at", "id"), lambda b: batch_data(b, self.access)
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(batch_data(self.get_object(), self.access, detail=True))

    def respond(self, batch: ImportBatch, code: int = status.HTTP_200_OK) -> Response:
        fresh = self.find(self.base_queryset(), str(batch.pk))
        return Response(batch_data(fresh, self.access, detail=True), status=code)

    # Solo la carga tiene límite de frecuencia por usuario (``import_upload``).
    throttle_scope = "import_upload"

    def get_throttles(self) -> list[Any]:
        if self.action == "create":
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def create(self, request: Request) -> Response:
        if not self.access.authz.has_perm(perms.UPLOAD):
            raise services.ImportsDenied("import_batch", "upload")
        serializer = UploadSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        files = {
            name: data[name] for name in ("file", "header_file", "detail_file") if name in data
        }
        batch = services.upload(
            request._request,
            self.access,
            plant=data["plant"],
            version=data["profile_version"],
            files=files,
            duplicate_reason=data.get("duplicate_reason", ""),
            reprocess_of=data.get("reprocess_of"),
        )
        return self.respond(batch, status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def orders(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        queryset = batch.orders.all()
        params = request.query_params
        if params.get("comparison"):
            queryset = queryset.filter(
                comparison=choice("comparison", params["comparison"], Comparison)
            )
        if params.get("status"):
            queryset = queryset.filter(status=choice("status", params["status"], StagedStatus))
        if params.get("result"):
            value = params["result"]
            if value not in ("created", "updated", "skipped", "rejected"):
                raise ValidationError({"result": ["Usa: created, updated, skipped, rejected."]})
            queryset = queryset.filter(result=value)
        return self.page(queryset.order_by("source_row", "external_no", "id"), staged_data)

    @action(detail=True, methods=["get"])
    def lines(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        queryset = StagedOrderLine.objects.filter(batch=batch)
        staged = self.uuid_param("staged_order")
        if staged is not None:
            queryset = queryset.filter(staged_order_id=staged)
        return self.page(queryset.order_by("source_file__role", "source_row", "id"), line_data)

    @action(detail=True, methods=["get"])
    def messages(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        queryset = ImportMessage.objects.filter(batch=batch)
        if request.query_params.get("severity"):
            queryset = queryset.filter(
                severity=choice("severity", request.query_params["severity"], Severity)
            )
        return self.page(queryset.order_by("row", "created_at", "id"), message_data)

    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        self.parse(_Empty)
        return self.respond(services.confirm(request._request, self.access, batch))

    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        batch = self.get_object()
        return self.respond(services.cancel(request._request, self.access, batch, self.reason()))

    def report(self, request: Request, pk: str | None = None) -> HttpResponse:
        batch = self.get_object()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        version = batch.profile_version
        writer.writerow(["lote", str(batch.pk)])
        writer.writerow(["perfil", safe_cell(version.profile.code), "versión", version.version_no])
        writer.writerow(["estado", batch.status])
        for file in batch.files.order_by("role"):
            writer.writerow(["archivo", file.role, safe_cell(file.original_name), file.sha256])
        writer.writerow([])
        writer.writerow(
            [
                "orden externa",
                "orden interna",
                "comparación",
                "resultado",
                "severidad",
                "código",
                "campo",
                "fila",
                "mensaje",
            ]
        )
        from apps.orders.models import ProductionOrder

        order_ids = {o.result_order_id or o.target_order_id for o in batch.orders.all()} - {None}
        numbers = dict(
            ProductionOrder.objects.filter(pk__in=order_ids).values_list("pk", "order_no")
        )
        messages: dict[Any, list[ImportMessage]] = {}
        for message in batch.messages.order_by("row", "created_at"):
            messages.setdefault(message.staged_order_id, []).append(message)
        for staged in batch.orders.order_by("source_row", "external_no"):
            number = numbers.get(staged.result_order_id or staged.target_order_id, "")
            base = [
                safe_cell(staged.external_no),
                safe_cell(number),
                staged.comparison,
                staged.result or ("pendiente" if staged.status == "valid" else "rechazada"),
            ]
            items = messages.get(staged.pk) or [None]
            for item in items:
                if item is None:
                    writer.writerow([*base, "", "", "", staged.source_row or "", ""])
                else:
                    writer.writerow(
                        [
                            *base,
                            item.severity,
                            item.code,
                            item.field,
                            item.row or "",
                            safe_cell(item.message),
                        ]
                    )
        for item in messages.get(None, []):
            writer.writerow(
                [
                    "",
                    "",
                    "",
                    "",
                    item.severity,
                    item.code,
                    item.field,
                    item.row or "",
                    safe_cell(item.message),
                ]
            )
        response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="importacion-{batch.pk}.csv"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
