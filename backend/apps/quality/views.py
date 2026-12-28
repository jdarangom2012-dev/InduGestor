"""API v1 de calidad en proceso y liberación (Sprint 09).

Las vistas validan el formato y delegan en ``services``. Fuera del alcance: 404. Visible sin el
permiso de la acción: 403, auditado como ``quality.denied``. Una referencia ajena en el cuerpo
responde 400 neutral. Las acciones que cambian estado exigen ``Idempotency-Key``. Ningún endpoint
lee ni escribe PLC, OPC UA, Modbus o SCADA.
"""

import uuid
from typing import Any, ClassVar

from django.db.models import Model, Q, QuerySet
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.catalog.serializers import DecimalJSONParser
from apps.catalog.views import parse_uuid
from apps.common.authentication import SessionAuthentication401
from apps.common.pagination import StandardPagination
from apps.execution import idempotency
from apps.execution.models import Batch, QualityStatus
from apps.organization.models import Company, Plant, ProductionLine
from apps.recipes.models import Recipe

from . import access as perms
from . import services
from .access import QualityAccess, get_access
from .audit import audit_denied
from .models import (
    CleaningRecord,
    Inspection,
    InspectionEvidence,
    InspectionStatus,
    NonConformance,
    NonConformanceStatus,
    QualityDecision,
    QualityPlan,
    QualityPlanVersion,
    SequenceRule,
    Severity,
    Stage,
)
from .serializers import (
    CleaningSerializer,
    CloseSerializer,
    CommentSerializer,
    DecisionSerializer,
    EvidenceSerializer,
    InspectionCreateSerializer,
    NonConformanceCreateSerializer,
    PlanCreateSerializer,
    PlanUpdateSerializer,
    PolicySerializer,
    ReasonSerializer,
    ResultsSerializer,
    RuleSerializer,
    TreatSerializer,
    VersionSerializer,
    batch_ref,
    cleaning_data,
    decision_data,
    evidence_data,
    inspection_data,
    nonconformance_data,
    pending_data,
    plan_data,
    policy_data,
    rule_data,
    version_data,
)

PAGE = frozenset({"page", "page_size"})


class QualityViewSet(viewsets.GenericViewSet):  # type: ignore[type-arg]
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
    def access(self) -> QualityAccess:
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
        if not self.access.user_capabilities()["view_quality"]:
            raise PermissionDenied()

    def handle_exception(self, exc: Exception) -> Response:
        request = self.request
        sensitive = request.method not in ("GET", "HEAD", "OPTIONS") or isinstance(
            exc, services.QualityDenied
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

    def visible_plants(self, perms_: tuple[str, ...] = perms.READERS) -> QuerySet[Plant]:
        return Plant.objects.filter(self.access.plants_q(perms_))

    def plan_companies(self) -> QuerySet[Company]:
        return Company.objects.filter(self.access.companies_q())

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
        return idempotency.run(self.request, f"quality.{operation}", resource, perform)


# --- Política -------------------------------------------------------------------------------------


class PolicyViewSet(QualityViewSet):
    model = Plant
    entity = "quality_policy"

    def plant(self, pk: str) -> Plant:
        return self.find(self.visible_plants().select_related("company"), pk)  # type: ignore[no-any-return]

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = policy_data(services.policy_for(plant))
        data["capabilities"] = self.access.capabilities(plant)
        return Response(data)

    def update(self, request: Request, pk: str | None = None) -> Response:
        plant = self.plant(pk or "")
        data = self.parse(PolicySerializer)
        return Response(
            policy_data(services.save_policy(request._request, self.access, plant, data))
        )


# --- Planes y versiones ------------------------------------------------------------------------------


class PlanViewSet(QualityViewSet):
    model = QualityPlan
    entity = "quality_plan"
    list_params = PAGE | {"company", "product", "stage", "active", "search"}

    def base_queryset(self) -> QuerySet[QualityPlan]:
        return QualityPlan.objects.select_related("product").filter(self.access.plans_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("company", "product"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        stage = self.choice_param("stage", Stage.values)
        if stage:
            queryset = queryset.filter(stage=stage)
        active = self.choice_param("active", ["true", "false"])
        if active is not None:
            queryset = queryset.filter(is_active=active == "true")
        text = request.query_params.get("search", "").strip()[:100]
        if text:
            queryset = queryset.filter(
                Q(code__icontains=text) | Q(name__icontains=text) | Q(product__code__icontains=text)
            )
        return self.page(queryset.order_by("code"), plan_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        plan = self.find(self.base_queryset(), pk or "")
        return Response(plan_data(plan, self.access.plan_capabilities(plan.company_id)))

    def create(self, request: Request) -> Response:
        data = self.parse(PlanCreateSerializer)
        company = self.ref(Company, data["company"], "company", pk__in=self.plan_companies())
        assert company is not None
        product = self.ref(Product, data["product"], "product", company_id=company.pk)
        assert product is not None
        plan = services.create_plan(
            request._request,
            self.access,
            company=company,
            product=product,
            stage=data["stage"],
            code=data["code"],
            name=data["name"],
        )
        return Response(plan_data(plan), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        plan = self.find(self.base_queryset(), pk or "")
        data = self.parse(PlanUpdateSerializer)
        plan = services.update_plan(request._request, self.access, plan, data)
        return Response(plan_data(plan))

    @action(detail=True, methods=["post"], url_path="new-version")
    def new_version(self, request: Request, pk: str | None = None) -> Response:
        plan = self.find(self.base_queryset(), pk or "")

        def perform() -> Response:
            version = services.new_version(request._request, self.access, plan)
            return Response(version_data(version), status=status.HTTP_201_CREATED)

        return self.mutate("new_version", str(plan.pk), perform)


class VersionViewSet(QualityViewSet):
    model = QualityPlanVersion
    entity = "quality_plan_version"

    def base_queryset(self) -> QuerySet[QualityPlanVersion]:
        return QualityPlanVersion.objects.select_related(
            "plan__product", "created_by", "submitted_by", "approved_by"
        ).filter(self.access.plans_q())

    def respond(self, version: QualityPlanVersion, code: int = status.HTTP_200_OK) -> Response:
        version = self.base_queryset().get(pk=version.pk)
        return Response(
            version_data(version, self.access.plan_capabilities(version.company_id)), status=code
        )

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return self.respond(self.find(self.base_queryset(), pk or ""))

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        version = self.find(self.base_queryset(), pk or "")
        data = self.parse(VersionSerializer)
        rows = data.pop("parameters", None)
        parameters = None
        if rows is not None:
            parameters = []
            for index, row in enumerate(rows):
                uom = row.pop("uom", None)
                options = row.pop("options", None)
                parameters.append(
                    services.ParameterInput(
                        **row,
                        uom=self.ref(UnitOfMeasure, uom, f"parameters[{index}].uom")
                        if uom
                        else None,
                        options=[dict(o) for o in options] if options is not None else None,
                    )
                )
        services.save_version(request._request, self.access, version, data, parameters)
        return self.respond(version)

    def _act(self, pk: str, operation: str, run: Any, serializer: Any = None) -> Response:
        version = self.find(self.base_queryset(), pk)
        data = self.parse(serializer) if serializer else {}

        def perform() -> Response:
            return self.respond(run(version, data))

        return self.mutate(operation, str(version.pk), perform)

    @action(detail=True, methods=["post"])
    def submit(self, request: Request, pk: str | None = None) -> Response:
        return self._act(
            pk or "",
            "submit",
            lambda v, d: services.submit_version(request._request, self.access, v),
        )

    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        return self._act(
            pk or "",
            "approve",
            lambda v, d: services.approve_version(
                request._request, self.access, v, d.get("comment", "")
            ),
            CommentSerializer,
        )

    @action(detail=True, methods=["post"], url_path="return")
    def return_to_draft(self, request: Request, pk: str | None = None) -> Response:
        return self._act(
            pk or "",
            "return",
            lambda v, d: services.return_version(
                request._request, self.access, v, d.get("comment", "")
            ),
            CommentSerializer,
        )

    @action(detail=True, methods=["post"])
    def obsolete(self, request: Request, pk: str | None = None) -> Response:
        return self._act(
            pk or "",
            "obsolete",
            lambda v, d: services.obsolete_version(request._request, self.access, v, d["reason"]),
            ReasonSerializer,
        )


# --- Inspecciones ----------------------------------------------------------------------------------


class InspectionViewSet(QualityViewSet):
    model = Inspection
    entity = "inspection"
    list_params = PAGE | {"plant", "batch", "stage", "status", "conformity"}

    def base_queryset(self) -> QuerySet[Inspection]:
        return Inspection.objects.select_related("batch__product", "inspector").filter(
            self.access.visible_q()
        )

    def respond(self, inspection: Inspection, code: int = status.HTTP_200_OK) -> Response:
        inspection = self.base_queryset().get(pk=inspection.pk)
        return Response(
            inspection_data(
                inspection,
                detail=True,
                capabilities=self.access.capabilities((inspection.plant_id, inspection.company_id)),
            ),
            status=code,
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "batch"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        stage = self.choice_param("stage", Stage.values)
        if stage:
            queryset = queryset.filter(stage=stage)
        state = self.choice_param("status", InspectionStatus.values)
        if state:
            queryset = queryset.filter(status=state)
        conformity = self.choice_param("conformity", ["pending", "conform", "nonconform", "review"])
        if conformity:
            queryset = queryset.filter(conformity=conformity)
        return self.page(queryset.order_by("-sampling_time", "id"), inspection_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return self.respond(self.find(self.base_queryset(), pk or ""))

    def create(self, request: Request) -> Response:
        data = self.parse(InspectionCreateSerializer)
        batch = self.ref(
            Batch,
            data.pop("batch"),
            "batch",
            plant__in=self.visible_plants(),
        )
        assert batch is not None

        def perform() -> Response:
            inspection = services.create_inspection(request._request, self.access, batch, **data)
            return self.respond(inspection, status.HTTP_201_CREATED)

        return self.mutate("create_inspection", str(batch.pk), perform)

    @action(detail=True, methods=["post"])
    def results(self, request: Request, pk: str | None = None) -> Response:
        inspection = self.find(self.base_queryset(), pk or "")
        rows = [dict(r) for r in self.parse(ResultsSerializer)["results"]]

        def perform() -> Response:
            return self.respond(
                services.record_results(request._request, self.access, inspection, rows)
            )

        return self.mutate("results", str(inspection.pk), perform)

    @action(detail=True, methods=["post"], parser_classes=[MultiPartParser])
    def evidences(self, request: Request, pk: str | None = None) -> Response:
        inspection = self.find(self.base_queryset(), pk or "")
        serializer = EvidenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data["file"]
        name = str(upload.name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not name or len(name) > 200 or any(ord(char) < 32 for char in name):
            raise ValidationError({"file": ["Nombre de archivo no válido."]})
        if upload.size > services.EVIDENCE_MAX_BYTES:
            raise ValidationError({"file": ["El archivo supera 10 MB."]})
        item = services.add_evidence(
            request._request, self.access, inspection, file_name=name, content=upload.read()
        )
        return Response(evidence_data(item), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def complete(self, request: Request, pk: str | None = None) -> Response:
        inspection = self.find(self.base_queryset(), pk or "")
        comment = self.parse(CommentSerializer).get("comment", "")

        def perform() -> Response:
            return self.respond(
                services.complete_inspection(request._request, self.access, inspection, comment)
            )

        return self.mutate("complete", str(inspection.pk), perform)


class EvidenceViewSet(QualityViewSet):
    model = InspectionEvidence
    entity = "inspection_evidence"

    def download(self, request: Request, pk: str | None = None) -> HttpResponse:
        inspections = Inspection.objects.filter(self.access.visible_q()).values("pk")
        item: InspectionEvidence = self.find(
            InspectionEvidence.objects.filter(inspection__in=inspections), pk or ""
        )
        response = HttpResponse(bytes(item.content), content_type=item.content_type)
        safe = "".join(char if char.isalnum() or char in "._- " else "_" for char in item.file_name)
        response["Content-Disposition"] = f'attachment; filename="{safe}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        response["Cache-Control"] = "private, no-store"
        return response


# --- Lote: estado, historial y decisión ---------------------------------------------------------------


class BatchQualityViewSet(QualityViewSet):
    model = Batch
    entity = "batch"

    def batch(self, pk: str) -> Batch:
        queryset = Batch.objects.select_related("product").filter(self.access.visible_q())
        return self.find(queryset, pk)  # type: ignore[no-any-return]

    def body(self, batch: Batch) -> dict[str, Any]:
        plant = Plant.objects.get(pk=batch.plant_id)
        decisions = QualityDecision.objects.select_related("actor").filter(batch=batch)
        inspections = (
            Inspection.objects.select_related("batch__product", "inspector")
            .filter(batch=batch)
            .order_by("-sampling_time")
        )
        nonconformances = NonConformance.objects.select_related(
            "batch", "opened_by", "closed_by"
        ).filter(batch=batch)
        return {
            "batch": batch_ref(batch),
            "release_problems": services.release_problems(batch, services.today(plant)),
            "decisions": [decision_data(d) for d in decisions.order_by("-created_at")],
            "inspections": [inspection_data(i) for i in inspections],
            "non_conformances": [
                nonconformance_data(n) for n in nonconformances.order_by("-created_at")
            ],
            "capabilities": self.access.capabilities(plant),
        }

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(self.body(self.batch(pk or "")))

    def decide(self, request: Request, pk: str | None = None) -> Response:
        batch = self.batch(pk or "")
        data = self.parse(DecisionSerializer)
        expected = data.get("expected_status")
        if expected is not None and expected not in QualityStatus.values:
            raise ValidationError({"expected_status": ["Valor no válido."]})
        inspection = self.ref(Inspection, data.get("inspection"), "inspection", batch=batch)

        def perform() -> Response:
            services.decide(
                request._request,
                self.access,
                batch,
                status=data["status"],
                reason=data.get("reason", ""),
                expected_status=expected,
                inspection=inspection,
            )
            fresh = Batch.objects.select_related("product").get(pk=batch.pk)
            return Response(self.body(fresh), status=status.HTTP_201_CREATED)

        return self.mutate("decide", str(batch.pk), perform)


# --- Bandeja de pendientes ---------------------------------------------------------------------------


class PendingViewSet(QualityViewSet):
    model = Inspection
    entity = "quality_pending"
    action_params = {"pending": frozenset({"plant", "line"})}

    def pending(self, request: Request) -> Response:
        plant_id = self.uuid_param("plant")
        if plant_id is None:
            raise ValidationError({"plant": ["Este parámetro es requerido."]})
        plant = self.visible_plants().filter(pk=plant_id).first()
        if plant is None:
            raise ValidationError({"plant": [services.NOT_VISIBLE]})
        line = None
        line_id = self.uuid_param("line")
        if line_id is not None:
            line = ProductionLine.objects.filter(pk=line_id, plant=plant).first()
            if line is None:
                raise ValidationError({"line": [services.NOT_VISIBLE]})
        items = services.pending(plant, line)
        return Response(
            {
                "results": [pending_data(i) for i in items],
                "capabilities": self.access.capabilities(plant),
            }
        )


# --- No conformidades --------------------------------------------------------------------------------


class NonConformanceViewSet(QualityViewSet):
    model = NonConformance
    entity = "non_conformance"
    list_params = PAGE | {"plant", "batch", "status", "severity", "search"}

    def base_queryset(self) -> QuerySet[NonConformance]:
        return NonConformance.objects.select_related("batch", "opened_by", "closed_by").filter(
            self.access.visible_q()
        )

    def respond(self, nc: NonConformance, code: int = status.HTTP_200_OK) -> Response:
        nc = self.base_queryset().get(pk=nc.pk)
        return Response(
            nonconformance_data(nc, self.access.capabilities((nc.plant_id, nc.company_id))),
            status=code,
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "batch"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        state = self.choice_param("status", NonConformanceStatus.values)
        if state:
            queryset = queryset.filter(status=state)
        severity = self.choice_param("severity", Severity.values)
        if severity:
            queryset = queryset.filter(severity=severity)
        text = request.query_params.get("search", "").strip()[:100]
        if text:
            queryset = queryset.filter(
                Q(code__icontains=text)
                | Q(description__icontains=text)
                | Q(batch__code__icontains=text)
            )
        # La pantalla ofrece «Tratar» y «Cerrar» desde la lista: cada fila lleva sus capacidades.
        cache: dict[Any, dict[str, bool]] = {}

        def render(nc: NonConformance) -> dict[str, Any]:
            if nc.plant_id not in cache:
                cache[nc.plant_id] = self.access.capabilities((nc.plant_id, nc.company_id))
            return nonconformance_data(nc, cache[nc.plant_id])

        return self.page(queryset.order_by("-created_at", "id"), render)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return self.respond(self.find(self.base_queryset(), pk or ""))

    def create(self, request: Request) -> Response:
        data = self.parse(NonConformanceCreateSerializer)
        plant = self.ref(Plant, data["plant"], "plant", pk__in=self.visible_plants())
        assert plant is not None
        batch = self.ref(Batch, data.get("batch"), "batch", plant=plant)
        inspection = self.ref(Inspection, data.get("inspection"), "inspection", plant=plant)

        def perform() -> Response:
            nc = services.open_nonconformance(
                request._request,
                self.access,
                plant,
                severity=data["severity"],
                description=data["description"],
                batch=batch,
                inspection=inspection,
            )
            return self.respond(nc, status.HTTP_201_CREATED)

        return self.mutate("open_nonconformance", str(plant.pk), perform)

    @action(detail=True, methods=["post"])
    def treat(self, request: Request, pk: str | None = None) -> Response:
        nc = self.find(self.base_queryset(), pk or "")
        data = self.parse(TreatSerializer)

        def perform() -> Response:
            return self.respond(
                services.treat_nonconformance(
                    request._request,
                    self.access,
                    nc,
                    disposition=data["disposition"],
                    treatment=data.get("treatment", ""),
                )
            )

        return self.mutate("treat", str(nc.pk), perform)

    @action(detail=True, methods=["post"])
    def close(self, request: Request, pk: str | None = None) -> Response:
        nc = self.find(self.base_queryset(), pk or "")
        data = self.parse(CloseSerializer)

        def perform() -> Response:
            return self.respond(
                services.close_nonconformance(
                    request._request,
                    self.access,
                    nc,
                    comment=data["comment"],
                    disposition=data.get("disposition"),
                )
            )

        return self.mutate("close", str(nc.pk), perform)


# --- Reglas de secuencia y limpiezas ------------------------------------------------------------------


class SequenceRuleViewSet(QualityViewSet):
    model = SequenceRule
    entity = "sequence_rule"
    list_params = PAGE | {"company", "line", "active", "search"}

    def base_queryset(self) -> QuerySet[SequenceRule]:
        return SequenceRule.objects.select_related(
            "line", "source_recipe", "source_material", "target_recipe", "created_by"
        ).filter(self.access.plans_q())

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        company = self.uuid_param("company")
        if company is not None:
            queryset = queryset.filter(company_id=company)
        line = self.uuid_param("line")
        if line is not None:
            queryset = queryset.filter(Q(line_id=line) | Q(line__isnull=True))
        active = self.choice_param("active", ["true", "false"])
        if active is not None:
            queryset = queryset.filter(is_active=active == "true")
        text = request.query_params.get("search", "").strip()[:100]
        if text:
            queryset = queryset.filter(Q(code__icontains=text) | Q(description__icontains=text))
        return self.page(queryset.order_by("code", "-version_no"), rule_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(rule_data(self.find(self.base_queryset(), pk or "")))

    def create(self, request: Request) -> Response:
        data = self.parse(RuleSerializer)
        company = self.ref(Company, data["company"], "company", pk__in=self.plan_companies())
        assert company is not None
        scope = {"company_id": company.pk}
        rule = services.create_rule(
            request._request,
            self.access,
            company=company,
            code=data["code"],
            line=self.ref(ProductionLine, data.get("line"), "line", plant__company_id=company.pk),
            source_recipe=self.ref(Recipe, data.get("source_recipe"), "source_recipe", **scope),
            source_material=self.ref(
                Material, data.get("source_material"), "source_material", **scope
            ),
            target_recipe=self.ref(Recipe, data["target_recipe"], "target_recipe", **scope),  # type: ignore[arg-type]
            action=data["action"],
            cleaning_valid_hours=data.get("cleaning_valid_hours"),
            description=data.get("description", ""),
        )
        return Response(rule_data(rule), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def deactivate(self, request: Request, pk: str | None = None) -> Response:
        rule = self.find(self.base_queryset(), pk or "")
        reason = self.parse(ReasonSerializer)["reason"]
        rule = services.deactivate_rule(request._request, self.access, rule, reason)
        return Response(rule_data(rule))


class CleaningViewSet(QualityViewSet):
    model = CleaningRecord
    entity = "cleaning_record"
    list_params = PAGE | {"plant", "line"}

    def base_queryset(self) -> QuerySet[CleaningRecord]:
        return CleaningRecord.objects.select_related("line", "responsible", "recorded_by").filter(
            self.access.visible_q()
        )

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        return self.page(queryset.order_by("-ended_at", "id"), cleaning_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(cleaning_data(self.find(self.base_queryset(), pk or "")))

    def create(self, request: Request) -> Response:
        data = self.parse(CleaningSerializer)
        line = self.ref(
            ProductionLine,
            data["line"],
            "line",
            plant__in=self.visible_plants(),
        )
        assert line is not None
        responsible = None
        if data.get("responsible"):
            responsible = services.user_by_public_id(data["responsible"])
            if responsible is None:
                raise ValidationError({"responsible": [services.NOT_VISIBLE]})

        def perform() -> Response:
            record = services.record_cleaning(
                request._request,
                self.access,
                line,
                cleaning_type=data["cleaning_type"],
                started_at=data["started_at"],
                ended_at=data["ended_at"],
                responsible=responsible,
                observation=data.get("observation", ""),
            )
            record = self.base_queryset().get(pk=record.pk)
            return Response(cleaning_data(record), status=status.HTTP_201_CREATED)

        return self.mutate("record_cleaning", str(line.pk), perform)
