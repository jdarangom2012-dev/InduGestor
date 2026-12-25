"""API v1 de OEE (Sprint 10): velocidades ideales, consulta y snapshots.

``GET /oee/`` calcula en vivo con la fórmula ``oee-v1``. ``POST /oee/recalculate/`` guarda
snapshots de solo inserción (motivo obligatorio, ``Idempotency-Key``). Fuera del alcance: 404;
visible sin permiso: 403 auditado como ``oee.denied``. Ningún endpoint lee PLC.
"""

from typing import Any

from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.assets.serializers import LineField
from apps.audit.models import AuditEvent
from apps.catalog.models import Product, UnitOfMeasure
from apps.catalog.views import parse_uuid
from apps.downtime import access as perms
from apps.downtime.serializers import Strict
from apps.downtime.views import DowntimeViewSet, parse_moment
from apps.organization.models import Plant, ProductionLine
from apps.security.serializers import user_ref

from . import services
from .engine import fixed
from .models import TEXT_MAX, Granularity, IdealRate, OeeSnapshot

PAGE = frozenset({"page", "page_size"})


class RateSerializer(Strict):
    line = serializers.UUIDField()
    product = serializers.UUIDField()
    rate_per_hour = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=0)
    uom = serializers.UUIDField()
    effective_from = serializers.DateTimeField(required=False, allow_null=True)
    reason = LineField(TEXT_MAX, required=False)

    def validate_rate_per_hour(self, value: Any) -> Any:
        if value <= 0:
            raise serializers.ValidationError("Debe ser mayor que cero.")
        return value


class RecalculateSerializer(Strict):
    scope = serializers.CharField(max_length=60)
    granularity = serializers.ChoiceField(choices=Granularity.choices)
    to = serializers.DateTimeField()
    reason = serializers.CharField(max_length=TEXT_MAX, allow_blank=True)

    def to_internal_value(self, data: Any) -> Any:
        # «from» es palabra reservada en Python: se valida aparte.
        data = dict(data)
        raw = data.pop("from", None)
        values = super().to_internal_value(data)
        if raw is None:
            raise serializers.ValidationError({"from": ["Este campo es requerido."]})
        values["from"] = parse_moment("from", str(raw))
        return values


def rate_data(rate: IdealRate) -> dict[str, Any]:
    return {
        "id": str(rate.pk),
        "plant": str(rate.plant_id),
        "line": {"id": str(rate.line_id), "code": rate.line.code, "name": rate.line.name},
        "product": {
            "id": str(rate.product_id),
            "code": rate.product.code,
            "name": rate.product.name,
        },
        "rate_per_hour": fixed(rate.rate_per_hour),
        "uom": {"id": str(rate.uom_id), "code": rate.uom.code},
        "effective_from": rate.effective_from.isoformat(),
        "effective_to": rate.effective_to.isoformat() if rate.effective_to else None,
        "reason": rate.reason,
        "created_by": user_ref(rate.created_by),
        "created_at": rate.created_at.isoformat(),
    }


def snapshot_data(snap: OeeSnapshot, *, detail: bool = False) -> dict[str, Any]:
    data = {
        "id": str(snap.pk),
        "plant": str(snap.plant_id),
        "line": {"id": str(snap.line_id), "code": snap.line.code} if snap.line_id else None,
        "scope": snap.scope,
        "granularity": snap.granularity,
        "period_key": snap.period_key,
        "period_start": snap.period_start.isoformat(),
        "period_end": snap.period_end.isoformat(),
        "formula_version": snap.formula_version,
        "calendar_version": snap.calendar_version,
        "planned_seconds": snap.planned_seconds,
        "run_seconds": snap.run_seconds,
        "unplanned_seconds": snap.unplanned_seconds,
        "planned_stop_seconds": snap.planned_stop_seconds,
        "ideal_seconds": fixed(snap.ideal_seconds, 3),
        "total_qty": fixed(snap.total_qty),
        "good_qty": fixed(snap.good_qty),
        "availability": fixed(snap.availability),
        "performance": fixed(snap.performance),
        "quality": fixed(snap.quality),
        "oee": fixed(snap.oee),
        "provisional": snap.provisional,
        "inputs_hash": snap.inputs_hash,
        "supersedes": str(snap.supersedes_id) if snap.supersedes_id else None,
        "superseded": hasattr(snap, "superseded_by"),
        "reason": snap.reason,
        "created_by": user_ref(snap.created_by),
        "created_at": snap.created_at.isoformat(),
    }
    if detail:
        data["inputs"] = snap.inputs
    return data


class OeeViewSet(DowntimeViewSet):
    entity = "oee"
    gate = "view_oee"
    denied_action = AuditEvent.Action.OEE_DENIED
    action_params = {"report": frozenset({"scope", "from", "to", "granularity"})}

    def scope(self, raw: str, perms_: tuple[str, ...]) -> tuple[Plant, ProductionLine | None]:
        kind, _, value = raw.partition(":")
        if kind not in ("line", "plant") or not value:
            raise ValidationError({"scope": ["Usa line:<id> o plant:<id>."]})
        pk = parse_uuid("scope", value)
        if kind == "line":
            line = self.find(self.visible_lines(perms_), str(pk))
            return Plant.objects.get(pk=line.plant_id), line
        return self.find(self.visible_plants(perms_), str(pk)), None

    def report(self, request: Request) -> Response:
        params = request.query_params
        plant, line = self.scope(params.get("scope", ""), perms.OEE_READERS)
        granularity = self.choice_param("granularity", Granularity.values) or Granularity.DAY
        start = parse_moment("from", params.get("from", ""))
        end = parse_moment("to", params.get("to", ""))
        data = services.report(plant, line, start, end, granularity)
        data["capabilities"] = self.access.capabilities(plant)
        return Response(data)

    def recalculate(self, request: Request) -> Response:
        data = self.parse(RecalculateSerializer)
        plant, line = self.scope(data["scope"], perms.OEE_READERS)

        def perform() -> Response:
            saved = services.recalculate(
                request._request,
                self.access,
                plant=plant,
                line=line,
                start=data["from"],
                end=data["to"],
                granularity=data["granularity"],
                reason=data["reason"],
            )
            return Response(
                {
                    "results": [
                        {
                            "after": snapshot_data(snap),
                            "before": snapshot_data(previous) if previous else None,
                            "changed": previous is None or previous.inputs_hash != snap.inputs_hash,
                        }
                        for snap, previous in saved
                    ]
                },
                status.HTTP_201_CREATED,
            )

        return self.mutate("oee_recalculate", str(line.pk if line else plant.pk), perform)


class SnapshotViewSet(DowntimeViewSet):
    entity = "oee_snapshot"
    gate = "view_oee"
    denied_action = AuditEvent.Action.OEE_DENIED
    list_params = PAGE | {"plant", "line", "scope", "granularity", "period_key", "current"}

    def base_queryset(self) -> Any:
        return OeeSnapshot.objects.filter(
            self.access.visible_q(perms=perms.OEE_READERS)
        ).select_related("line", "created_by", "superseded_by")

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        scope = self.choice_param("scope", ["line", "plant"])
        if scope:
            queryset = queryset.filter(scope=scope)
        granularity = self.choice_param("granularity", Granularity.values)
        if granularity:
            queryset = queryset.filter(granularity=granularity)
        key = request.query_params.get("period_key", "").strip()[:40]
        if key:
            queryset = queryset.filter(period_key=key)
        if self.bool_param("current"):
            queryset = queryset.filter(superseded_by__isnull=True)
        return self.page(queryset.order_by("-period_start", "-created_at"), snapshot_data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        snap = self.find(self.base_queryset(), pk or "")
        data = snapshot_data(snap, detail=True)
        data["before"] = (
            snapshot_data(OeeSnapshot.objects.select_related("line").get(pk=snap.supersedes_id))
            if snap.supersedes_id
            else None
        )
        return Response(data)


class RateViewSet(DowntimeViewSet):
    entity = "ideal_rate"
    gate = "view_oee"
    denied_action = AuditEvent.Action.OEE_DENIED
    list_params = PAGE | {"plant", "line", "product", "current"}

    def allowed(self, caps: dict[str, bool]) -> bool:
        return caps["view_oee"] or caps["manage_ideal_rates"]

    def base_queryset(self) -> Any:
        return IdealRate.objects.filter(
            self.access.visible_q(perms=perms.RATE_READERS)
        ).select_related("line", "product", "uom", "created_by")

    def list(self, request: Request) -> Response:
        queryset = self.base_queryset()
        for name in ("plant", "line", "product"):
            value = self.uuid_param(name)
            if value is not None:
                queryset = queryset.filter(**{f"{name}_id": value})
        if self.bool_param("current"):
            queryset = queryset.filter(effective_to__isnull=True)
        return self.page(
            queryset.order_by("line__code", "product__code", "-effective_from"), rate_data
        )

    def create(self, request: Request) -> Response:
        data = self.parse(RateSerializer)
        line = self.ref(
            ProductionLine, data["line"], "line", pk__in=self.visible_lines(perms.RATE_READERS)
        )
        plant = Plant.objects.get(pk=line.plant_id)  # type: ignore[union-attr]
        product = self.ref(Product, data["product"], "product", company_id=plant.company_id)
        uom = self.ref(UnitOfMeasure, data["uom"], "uom", is_active=True)

        def perform() -> Response:
            rate = services.set_rate(
                request._request,
                self.access,
                line=line,  # type: ignore[arg-type]
                product=product,  # type: ignore[arg-type]
                rate_per_hour=data["rate_per_hour"],
                uom=uom,  # type: ignore[arg-type]
                effective_from=data.get("effective_from"),
                reason=data.get("reason", ""),
            )
            return Response(
                rate_data(self.base_queryset().get(pk=rate.pk)), status.HTTP_201_CREATED
            )

        return self.mutate("rate", str(line.pk), perform)  # type: ignore[union-attr]
