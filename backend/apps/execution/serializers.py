"""Entradas validadas y representaciones de la API de ejecución.

Las entradas rechazan campos desconocidos. Las cantidades llegan como ``Decimal`` (nunca
``float``) y se devuelven como texto con 6 decimales. Los usuarios se identifican por
``public_id``.
"""

from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.assets.serializers import LineField, StrictMixin
from apps.catalog.models import UnitOfMeasure
from apps.catalog.serializers import unit_ref
from apps.catalog.validators import clean_reason
from apps.security.serializers import user_ref

from .models import (
    QTY_DIGITS,
    QTY_PLACES,
    Batch,
    ExecutionEvent,
    ExecutionPolicy,
    ExecutionReason,
    LineExecutionConfig,
    LineMode,
    ProductionDeclaration,
    ProductionRun,
    ReasonCategory,
    RunPause,
)
from .services import fixed, summary


def _reason_text(value: str) -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise serializers.ValidationError(list(error.messages)) from None


def qty(**kwargs: Any) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, coerce_to_string=True, **kwargs
    )


class Strict(StrictMixin, serializers.Serializer[None]):
    pass


class UnitField(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
    """Unidad por UUID, como en la API de órdenes."""

    default_error_messages = {
        "does_not_exist": "No existe o no tienes acceso.",
        "incorrect_type": "Identificador no válido.",
    }

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(
            queryset=UnitOfMeasure.objects.select_related("dimension"),
            pk_field=serializers.UUIDField(),
            **kwargs,
        )


class StartSerializer(Strict):
    line = serializers.UUIDField()
    quantity = qty(required=False, allow_null=True)
    uom = UnitField(required=False, allow_null=True)
    shift = serializers.UUIDField(required=False, allow_null=True)
    shift_reason = LineField(500, required=False)
    batch_code = serializers.CharField(max_length=60, required=False, allow_blank=True)
    operators = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=20)
    device_time = serializers.DateTimeField(required=False, allow_null=True)


class PauseSerializer(Strict):
    reason = serializers.UUIDField()
    comment = LineField(500, required=False)
    device_time = serializers.DateTimeField(required=False, allow_null=True)


class ResumeSerializer(Strict):
    device_time = serializers.DateTimeField(required=False, allow_null=True)


class DeclareSerializer(Strict):
    """Declaración normal (cantidades ≥ 0) o corrección (``corrects``; cantidades con signo)."""

    corrects = serializers.UUIDField(required=False, allow_null=True)
    good_qty = qty(required=False, default=Decimal(0))
    rejected_qty = qty(required=False, default=Decimal(0))
    rework_qty = qty(required=False, default=Decimal(0))
    uom = UnitField(required=False, allow_null=True)
    cycle_no = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    reject_reason = serializers.UUIDField(required=False, allow_null=True)
    rework_reason = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.UUIDField(required=False, allow_null=True)
    comment = LineField(500, required=False)
    device_time = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        values = [
            attrs.get(name, Decimal(0)) for name in ("good_qty", "rejected_qty", "rework_qty")
        ]
        if attrs.get("corrects"):
            if attrs.get("cycle_no") is not None:
                raise serializers.ValidationError(
                    {"cycle_no": ["La corrección conserva el bache de la declaración original."]}
                )
            if not attrs.get("reason"):
                raise serializers.ValidationError({"reason": ["Indica la causa de la corrección."]})
            if all(v == 0 for v in values):
                raise serializers.ValidationError(
                    {"non_field_errors": ["La corrección debe cambiar alguna cantidad."]}
                )
            return attrs
        if attrs.get("reason"):
            raise serializers.ValidationError({"reason": ["Solo una corrección lleva causa."]})
        if any(v < 0 for v in values) or not any(v > 0 for v in values):
            raise serializers.ValidationError(
                {"non_field_errors": ["Declara cantidades ≥ 0 con al menos una positiva."]}
            )
        return attrs


class CompleteSerializer(Strict):
    confirm_summary = serializers.BooleanField(required=False, default=False)
    short_close = serializers.BooleanField(required=False, default=False)
    reason = LineField(500, required=False)
    manufacturing_date = serializers.DateField(required=False, allow_null=True)
    manufacturing_date_reason = LineField(500, required=False)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    device_time = serializers.DateTimeField(required=False, allow_null=True)


class AbortSerializer(Strict):
    reason = serializers.UUIDField()
    comment = LineField(500, required=False)
    device_time = serializers.DateTimeField(required=False, allow_null=True)


class OperatorsSerializer(Strict):
    add = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=20)
    remove = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=20)
    reason = serializers.CharField()

    def validate_reason(self, value: str) -> str:
        return _reason_text(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs.get("add") and not attrs.get("remove"):
            raise serializers.ValidationError(
                {"non_field_errors": ["Indica operadores para agregar o retirar."]}
            )
        return attrs


class HandoverSerializer(Strict):
    operators = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=20)
    shift = serializers.UUIDField(required=False, allow_null=True)
    shift_reason = LineField(500, required=False)
    reason = LineField(500, required=False)


class ReasonCreateSerializer(Strict):
    company = serializers.UUIDField()
    category = serializers.ChoiceField(choices=ReasonCategory.choices)
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
    name = LineField(150)
    requires_comment = serializers.BooleanField(required=False, default=False)


class ReasonUpdateSerializer(Strict):
    name = LineField(150, required=False)
    requires_comment = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class PolicySerializer(Strict):
    short_close_tolerance = serializers.DecimalField(
        max_digits=7, decimal_places=4, min_value=Decimal(0), max_value=Decimal(100), required=False
    )
    overproduction_tolerance = serializers.DecimalField(
        max_digits=7, decimal_places=4, min_value=Decimal(0), max_value=Decimal(100), required=False
    )
    allow_external_batch_code = serializers.BooleanField(required=False)


class LineConfigSerializer(Strict):
    mode = serializers.ChoiceField(choices=LineMode.choices)
    cycle_equipment = serializers.UUIDField(required=False, allow_null=True)


# --- Representaciones ---------------------------------------------------------------------------


def _ref(obj: Any, *names: str) -> dict[str, Any] | None:
    if obj is None:
        return None
    data = {"id": str(obj.pk)}
    for name in names:
        data[name] = getattr(obj, name)
    return data


def reason_data(item: ExecutionReason) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "company": str(item.company_id),
        "category": item.category,
        "code": item.code,
        "name": item.name,
        "requires_comment": item.requires_comment,
        "is_active": item.is_active,
    }


def policy_data(item: ExecutionPolicy) -> dict[str, Any]:
    return {
        "company": str(item.company_id),
        "short_close_tolerance": fixed(item.short_close_tolerance),
        "overproduction_tolerance": fixed(item.overproduction_tolerance),
        "allow_external_batch_code": item.allow_external_batch_code,
        "configured": item.pk is not None and not item._state.adding,
    }


def line_config_data(line: Any, item: LineExecutionConfig | None) -> dict[str, Any]:
    equipment = item.cycle_equipment if item is not None else None
    return {
        "line": str(line.pk),
        "mode": item.mode if item is not None else LineMode.CONTINUOUS,
        "cycle_equipment": _ref(equipment, "code", "name"),
        "cycle_capacity": fixed(equipment.cycle_capacity) if equipment else None,
        "cycle_capacity_uom": equipment.cycle_capacity_uom.code
        if equipment and equipment.cycle_capacity_uom
        else None,
    }


def batch_data(batch: Batch) -> dict[str, Any]:
    run = getattr(batch, "run", None)
    return {
        "id": str(batch.pk),
        "code": batch.code,
        "external_code": batch.external_code,
        "plant": str(batch.plant_id),
        "product": _ref(batch.product, "code", "name"),
        "recipe_version": str(batch.recipe_version_id),
        "recipe_hash": batch.recipe_hash,
        "manufacturing_date": batch.manufacturing_date.isoformat(),
        "manufacturing_date_reason": batch.manufacturing_date_reason,
        "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
        "quality_status": batch.quality_status,
        "run": str(run.pk) if run else None,
        "order": {"id": str(run.order_id), "order_no": run.order.order_no} if run else None,
        "created_at": batch.created_at.isoformat(),
    }


def pause_data(item: RunPause | None) -> dict[str, Any] | None:
    if item is None:
        return None
    return {
        "id": str(item.pk),
        "reason": _ref(item.reason, "code", "name"),
        "comment": item.comment,
        "started_at": item.started_at.isoformat(),
        "ended_at": item.ended_at.isoformat() if item.ended_at else None,
        "handover_pending": item.handover_pending,
    }


def declaration_data(item: ProductionDeclaration) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "kind": item.kind,
        "corrects": str(item.corrects_id) if item.corrects_id else None,
        "cycle_no": item.cycle_no,
        "good_qty": fixed(item.good_qty),
        "rejected_qty": fixed(item.rejected_qty),
        "rework_qty": fixed(item.rework_qty),
        "uom": item.uom.code,
        "entered_uom": item.entered_uom.code,
        "reject_reason": _ref(item.reject_reason, "code", "name"),
        "rework_reason": _ref(item.rework_reason, "code", "name"),
        "correction_reason": _ref(item.correction_reason, "code", "name"),
        "comment": item.comment,
        "shift": item.shift.code,
        "actor": user_ref(item.actor),
        "created_at": item.created_at.isoformat(),
    }


def event_data(item: ExecutionEvent) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "seq": item.seq,
        "type": item.event_type,
        "label": item.get_event_type_display(),
        "occurred_at": item.occurred_at.isoformat(),
        "device_time": item.device_time.isoformat() if item.device_time else None,
        "actor": user_ref(item.actor),
        "source": item.source,
        "schema_version": item.schema_version,
        "payload": item.payload,
        "correlation_id": item.correlation_id,
    }


def run_data(run: ProductionRun, *, handover_required: bool, detail: bool = True) -> dict[str, Any]:
    operators = [
        {
            "user": user_ref(item.user),
            "assigned_from": item.assigned_from.isoformat(),
            "assigned_to": item.assigned_to.isoformat() if item.assigned_to else None,
        }
        for item in run.operators.select_related("user").order_by("assigned_from")
        if detail or item.assigned_to is None
    ]
    open_pause = run.pauses.select_related("reason").filter(ended_at__isnull=True).first()
    data = {
        "id": str(run.pk),
        "run_no": run.run_no,
        "status": run.status,
        "owner_mode": run.owner_mode,
        "line_mode": run.line_mode,
        "planned_cycles": run.planned_cycles,
        # Sprint 08: baches que mandó el ERP; si difieren de los calculados, la terminal avisa.
        "erp_planned_cycles": (run.snapshot.get("order") or {}).get("erp_planned_cycles"),
        "order": {
            "id": str(run.order_id),
            "order_no": run.order.order_no,
            "status": run.order.status,
        },
        "batch": {
            "id": str(run.batch_id),
            "code": run.batch.code,
            "quality_status": run.batch.quality_status,
        },
        "line": {"id": str(run.line_id), "code": run.line.code, "name": run.line.name},
        "plant": str(run.plant_id),
        "product": _ref(run.product, "code", "name"),
        "assigned_quantity": fixed(run.assigned_quantity),
        "uom": unit_ref(run.uom),
        "shift": {
            "code": run.shift.code,
            "name": run.shift.name,
            "date": run.shift_date.isoformat(),
        },
        "current_shift": {
            "code": run.current_shift.code,
            "name": run.current_shift.name,
            "date": run.current_shift_date.isoformat(),
        },
        "handover_required": handover_required,
        "started_at": run.started_at.isoformat(),
        "started_by": user_ref(run.started_by),
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
        "short_closed": run.short_closed,
        "deviation": run.deviation,
        "end_reason": _ref(run.end_reason, "code", "name"),
        "end_comment": run.end_comment,
        "open_pause": pause_data(open_pause),
        "operators": operators,
        "summary": summary(run),
    }
    if detail:
        data["snapshot"] = run.snapshot
    return data
