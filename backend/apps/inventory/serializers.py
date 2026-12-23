"""Entradas validadas y representaciones de la API de inventario.

Las entradas rechazan campos desconocidos. Las cantidades llegan como ``Decimal`` y se devuelven
como texto con 6 decimales en la unidad base del material o producto.
"""

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.assets.serializers import LineField, StrictBoolean, StrictMixin
from apps.catalog.validators import clean_reason
from apps.execution.serializers import UnitField, qty
from apps.security.serializers import user_ref

from .models import (
    CODE_MAX,
    LOT_CODE_MAX,
    NAME_MAX,
    PCT_DIGITS,
    PCT_PLACES,
    REFERENCE_MAX,
    InventoryBalance,
    InventoryLot,
    InventoryMovement,
    InventoryPolicy,
    LocationKind,
    LotStatus,
    MaterialConsumption,
    StationType,
    StorageLocation,
    TransferRoute,
)
from .services import fixed, item_of


def _reason_text(value: str) -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise serializers.ValidationError(list(error.messages)) from None


class Strict(StrictMixin, serializers.Serializer[None]):
    pass


class ReasonSerializer(Strict):
    reason = serializers.CharField(max_length=500)

    def validate_reason(self, value: str) -> str:
        return _reason_text(value)


class CommentSerializer(Strict):
    comment = LineField(500, required=False)


class PolicySerializer(Strict):
    allow_negative_line = StrictBoolean(required=False)
    require_routes = StrictBoolean(required=False)
    validate_automatic = StrictBoolean(required=False)
    require_component_location = StrictBoolean(required=False)
    consumption_tolerance = serializers.DecimalField(
        max_digits=PCT_DIGITS,
        decimal_places=PCT_PLACES,
        min_value=0,
        max_value=100,
        required=False,
    )


class StationTypeSerializer(Strict):
    company = serializers.UUIDField(required=False)
    code = serializers.CharField(max_length=CODE_MAX, required=False)
    name = LineField(NAME_MAX, required=False)
    is_active = StrictBoolean(required=False)


class LocationSerializer(Strict):
    plant = serializers.UUIDField(required=False)
    code = serializers.CharField(max_length=CODE_MAX, required=False)
    name = LineField(NAME_MAX, required=False)
    kind = serializers.ChoiceField(choices=LocationKind.choices, required=False)
    line = serializers.UUIDField(required=False, allow_null=True)
    equipment = serializers.UUIDField(required=False, allow_null=True)
    assigned_material = serializers.UUIDField(required=False, allow_null=True)
    exclusive_material = StrictBoolean(required=False)
    is_active = StrictBoolean(required=False)


class RouteSerializer(Strict):
    plant = serializers.UUIDField(required=False)
    source = serializers.UUIDField(required=False)
    target = serializers.UUIDField(required=False)
    is_enabled = StrictBoolean(required=False)


class LotStatusSerializer(Strict):
    status = serializers.ChoiceField(choices=LotStatus.choices)
    reason = serializers.CharField(max_length=500)

    def validate_reason(self, value: str) -> str:
        return _reason_text(value)


class MoveSerializer(Strict):
    """Recepción, entrega, traslado, devolución o ajuste. El lote se indica por id o, en una
    recepción o ajuste positivo, por material o producto y código."""

    plant = serializers.UUIDField()
    lot = serializers.UUIDField(required=False, allow_null=True)
    material = serializers.UUIDField(required=False, allow_null=True)
    product = serializers.UUIDField(required=False, allow_null=True)
    lot_code = serializers.CharField(max_length=LOT_CODE_MAX, required=False, allow_blank=True)
    owner = serializers.UUIDField(required=False, allow_null=True)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    source_batch = serializers.UUIDField(required=False, allow_null=True)
    from_location = serializers.UUIDField(required=False, allow_null=True)
    to_location = serializers.UUIDField(required=False, allow_null=True)
    location = serializers.UUIDField(required=False, allow_null=True)
    quantity = qty(min_value=0)
    uom = UnitField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True)
    reference = LineField(REFERENCE_MAX, required=False)


class ConsumeSerializer(Strict):
    requirement_line_no = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    material = serializers.UUIDField(required=False, allow_null=True)
    lot = serializers.UUIDField(required=False, allow_null=True)
    lot_code = serializers.CharField(max_length=LOT_CODE_MAX, required=False, allow_blank=True)
    location = serializers.UUIDField(required=False, allow_null=True)
    quantity = qty(min_value=0)
    uom = UnitField()
    cycle_no = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    station_type = serializers.UUIDField(required=False, allow_null=True)
    exception_reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


# --- Representaciones ------------------------------------------------------------------------------


def _ref(obj: Any, *fields: str) -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), **{name: getattr(obj, name) for name in fields}}


def policy_data(policy: InventoryPolicy) -> dict[str, Any]:
    return {
        "plant": str(policy.plant_id),
        "allow_negative_line": policy.allow_negative_line,
        "require_routes": policy.require_routes,
        "validate_automatic": policy.validate_automatic,
        "require_component_location": policy.require_component_location,
        "consumption_tolerance": f"{policy.consumption_tolerance:f}",
        "configured": bool(policy.pk) and not policy._state.adding,
    }


def station_type_data(item: StationType) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "company": str(item.company_id),
        "code": item.code,
        "name": item.name,
        "is_active": item.is_active,
    }


def location_data(item: StorageLocation, *, level: Any = None) -> dict[str, Any]:
    equipment = item.equipment
    data = {
        "id": str(item.pk),
        "company": str(item.company_id),
        "plant": _ref(item.plant, "code", "name"),
        "code": item.code,
        "name": item.name,
        "kind": item.kind,
        "line": _ref(item.line, "code", "name"),
        "equipment": None,
        "assigned_material": _ref(item.assigned_material, "code", "name"),
        "exclusive_material": item.exclusive_material,
        "allow_negative": item.allow_negative,
        "is_active": item.is_active,
    }
    if equipment is not None:
        data["equipment"] = {
            "id": str(equipment.pk),
            "code": equipment.code,
            "name": equipment.name,
            "storage_capacity": fixed(equipment.storage_capacity),
            "storage_capacity_uom": equipment.storage_capacity_uom.code
            if equipment.storage_capacity_uom
            else None,
        }
    if level is not None:
        data["level"] = level
    return data


def route_data(item: TransferRoute) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "plant": str(item.plant_id),
        "source": _ref(item.source, "code", "name"),
        "target": _ref(item.target, "code", "name"),
        "is_enabled": item.is_enabled,
    }


def lot_data(lot: InventoryLot) -> dict[str, Any]:
    item = item_of(lot)
    return {
        "id": str(lot.pk),
        "company": str(lot.company_id),
        "lot_code": lot.lot_code,
        "material": _ref(lot.material, "code", "name"),
        "product": _ref(lot.product, "code", "name"),
        "uom": item.base_uom.code,
        "owner": _ref(lot.owner, "code", "name"),
        "expiry_date": lot.expiry_date.isoformat() if lot.expiry_date else None,
        "status": lot.status,
        "source_batch": _ref(lot.source_batch, "code"),
        "created_at": lot.created_at.isoformat(),
    }


def balance_data(item: InventoryBalance) -> dict[str, Any]:
    return {
        "location": _ref(item.location, "code", "name", "kind"),
        "lot": lot_data(item.lot),
        "quantity": fixed(item.quantity),
        "updated_at": item.updated_at.isoformat(),
    }


def movement_data(item: InventoryMovement) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "plant": str(item.plant_id),
        "movement_type": item.movement_type,
        "lot": {"id": str(item.lot_id), "lot_code": item.lot.lot_code},
        "item": _ref(item_of(item.lot), "code", "name"),
        "from_location": _ref(item.from_location, "code"),
        "to_location": _ref(item.to_location, "code"),
        "quantity": fixed(item.quantity),
        "uom": item_of(item.lot).base_uom.code,
        "entered_quantity": fixed(item.entered_quantity),
        "entered_uom": item.entered_uom.code,
        "run": str(item.run_id) if item.run_id else None,
        "reverses": str(item.reverses_id) if item.reverses_id else None,
        "reversed": hasattr(item, "reversed_by"),
        "reason": item.reason,
        "reference": item.reference,
        "source": item.source,
        "actor": user_ref(item.actor) if item.actor else None,
        "approved_by": user_ref(item.approved_by) if item.approved_by else None,
        "created_at": item.created_at.isoformat(),
    }


def consumption_data(item: MaterialConsumption) -> dict[str, Any]:
    validation = getattr(item, "validation", None)
    return {
        "id": str(item.pk),
        "run": str(item.run_id),
        "batch": str(item.batch_id),
        "requirement_line_no": item.requirement_line_no,
        "material": _ref(item.material, "code", "name"),
        "lot": {"id": str(item.lot_id), "lot_code": item.lot.lot_code},
        "location": _ref(item.location, "code"),
        "quantity": fixed(item.quantity),
        "uom": item.material.base_uom.code,
        "entered_quantity": fixed(item.entered_quantity),
        "entered_uom": item.entered_uom.code,
        "cycle_no": item.cycle_no,
        "station_type": _ref(item.station_type, "code"),
        "source": item.source,
        "requires_validation": item.requires_validation,
        "validated": validation is not None,
        "validated_by": user_ref(validation.validated_by) if validation else None,
        "reverses": str(item.reverses_id) if item.reverses_id else None,
        "reversed": hasattr(item, "reversed_by"),
        "exceptions": item.exceptions,
        "exception_reason": item.exception_reason,
        "approved_by": user_ref(item.approved_by) if item.approved_by else None,
        "reason": item.reason,
        "recorded_by": user_ref(item.recorded_by) if item.recorded_by else None,
        "recorded_at": item.recorded_at.isoformat(),
    }
