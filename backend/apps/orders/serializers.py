"""Serializadores de órdenes: formato de entrada y salida (reglas en ``services``).

- Un campo no reconocido o de solo lectura en el cuerpo responde 400: nunca se ignora.
- Una referencia ajena o inexistente en el cuerpo (planta, producto, línea, versión) responde 400
  con el mismo mensaje neutral, también cuando es de otra empresa o de otra planta.
- Las cantidades llegan como texto o entero decimal (nunca ``float``) con 6 decimales como máximo.
"""

from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from rest_framework import serializers

from apps.assets.configuration import decimal_text
from apps.assets.serializers import LineField, ParagraphField, StrictBoolean, StrictMixin
from apps.catalog.models import Product, UnitOfMeasure
from apps.catalog.serializers import company_ref, unit_ref, user_name
from apps.catalog.validators import clean_reason
from apps.organization.models import Plant, ProductionLine
from apps.recipes.models import RecipeVersion, VersionStatus

from . import access as perms
from .access import get_access
from .models import (
    PADDING_MAX,
    PRIORITY_MAX,
    PRIORITY_MIN,
    QTY_DIGITS,
    QTY_PLACES,
    TEXT_MAX,
    ConstraintKind,
    ExecutionOutbox,
    ExecutionRoute,
    ExecutionTarget,
    OrderNumberSequence,
    OrderStatus,
    PlanningConstraint,
    ProductionOrder,
    SequenceReset,
)

NOT_VISIBLE = "No existe o no tienes acceso."


class QuantityField(serializers.DecimalField):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(max_digits=QTY_DIGITS, decimal_places=QTY_PLACES, **kwargs)

    def to_internal_value(self, data: Any) -> Decimal:
        if isinstance(data, bool | float):
            raise serializers.ValidationError("Escribe el número como texto o entero.")
        return super().to_internal_value(data)  # type: ignore[no-any-return]

    def to_representation(self, value: Any) -> Any:
        return decimal_text(Decimal(value)) if value is not None else None


class StrictInteger(serializers.IntegerField):
    def to_internal_value(self, data: Any) -> int:
        if isinstance(data, bool) or not isinstance(data, int):
            raise serializers.ValidationError("Escribe un número entero.")
        return super().to_internal_value(data)  # type: ignore[no-any-return]


class Visible(serializers.PrimaryKeyRelatedField):  # type: ignore[type-arg]
    """Referencia por UUID limitada a lo que el usuario ve; lo demás responde el mismo 400."""

    default_error_messages = {
        "does_not_exist": NOT_VISIBLE,
        "incorrect_type": "Identificador no válido.",
        "required": "Este campo es obligatorio.",
    }

    def __init__(self, model: type[Model], **kwargs: Any) -> None:
        self.model = model
        kwargs.setdefault("queryset", model._default_manager.none())
        kwargs.setdefault("pk_field", serializers.UUIDField())
        super().__init__(**kwargs)

    def get_queryset(self) -> Any:
        request = self.context.get("request")
        if request is None:
            return self.model._default_manager.none()
        access = get_access(request)
        manager = self.model._default_manager
        if self.model is UnitOfMeasure:
            return manager.all() if access.can_view_any() else manager.none()
        if self.model is Plant:
            return manager.select_related("company").filter(access.plants_q())
        visible_plants = Plant.objects.filter(access.plants_q())
        if self.model is ProductionLine:
            return manager.filter(plant__in=visible_plants)
        companies = visible_plants.values("company_id")
        if self.model is Product:
            return manager.select_related("base_uom").filter(company_id__in=companies)
        if self.model is RecipeVersion:
            return manager.select_related("recipe").filter(
                company_id__in=companies, status=VersionStatus.APPROVED
            )
        return manager.filter(company_id__in=companies)


def _reason(value: str) -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise serializers.ValidationError(list(error.messages)) from None


class ReasonSerializer(StrictMixin, serializers.Serializer[None]):
    reason = serializers.CharField()

    def validate_reason(self, value: str) -> str:
        return _reason(value)


def _same(field: str, value: Any, expected: Any) -> None:
    if value is not None and value != expected:
        raise serializers.ValidationError({field: [NOT_VISIBLE]})


def _dates(attrs: dict[str, Any], current: ProductionOrder | None = None) -> None:
    start = attrs.get("planned_start", getattr(current, "planned_start", None))
    end = attrs.get("planned_end", getattr(current, "planned_end", None))
    if start is not None and end is not None and end <= start:
        raise serializers.ValidationError(
            {"planned_end": ["El fin planeado debe ser posterior al inicio."]}
        )


class OrderCreateSerializer(StrictMixin, serializers.Serializer[None]):
    plant = Visible(Plant)
    product = Visible(Product)
    planned_quantity = QuantityField()
    uom = Visible(UnitOfMeasure)
    recipe_version = Visible(RecipeVersion, required=False, allow_null=True)
    line = Visible(ProductionLine, required=False, allow_null=True)
    priority = StrictInteger(required=False, min_value=PRIORITY_MIN, max_value=PRIORITY_MAX)
    planned_start = serializers.DateTimeField(required=False, allow_null=True)
    planned_end = serializers.DateTimeField(required=False, allow_null=True)
    notes = ParagraphField(2000, required=False)

    def validate_planned_quantity(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("La cantidad debe ser mayor que cero.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        plant = attrs["plant"]
        _same("product", attrs["product"].company_id, plant.company_id)
        if attrs.get("line") is not None:
            _same("line", attrs["line"].plant_id, plant.pk)
        if attrs.get("recipe_version") is not None:
            _same("recipe_version", attrs["recipe_version"].company_id, plant.company_id)
        _dates(attrs)
        return attrs


class OrderUpdateSerializer(StrictMixin, serializers.Serializer[None]):
    product = Visible(Product, required=False)
    planned_quantity = QuantityField(required=False)
    uom = Visible(UnitOfMeasure, required=False)
    recipe_version = Visible(RecipeVersion, required=False, allow_null=True)
    line = Visible(ProductionLine, required=False, allow_null=True)
    priority = StrictInteger(required=False, min_value=PRIORITY_MIN, max_value=PRIORITY_MAX)
    planned_start = serializers.DateTimeField(required=False, allow_null=True)
    planned_end = serializers.DateTimeField(required=False, allow_null=True)
    notes = ParagraphField(2000, required=False)

    def validate_planned_quantity(self, value: Decimal) -> Decimal:
        if value <= 0:
            raise serializers.ValidationError("La cantidad debe ser mayor que cero.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        order: ProductionOrder = self.context["order"]
        if not attrs:
            raise serializers.ValidationError({"non_field_errors": ["No hay cambios."]})
        if attrs.get("product") is not None:
            _same("product", attrs["product"].company_id, order.company_id)
        if attrs.get("line") is not None:
            _same("line", attrs["line"].plant_id, order.plant_id)
        if attrs.get("recipe_version") is not None:
            _same("recipe_version", attrs["recipe_version"].company_id, order.company_id)
        _dates(attrs, order)
        return attrs


class RescheduleSerializer(StrictMixin, serializers.Serializer[None]):
    planned_start = serializers.DateTimeField(required=False, allow_null=True)
    planned_end = serializers.DateTimeField(required=False, allow_null=True)
    line = Visible(ProductionLine, required=False, allow_null=True)
    priority = StrictInteger(required=False, min_value=PRIORITY_MIN, max_value=PRIORITY_MAX)
    reason = serializers.CharField()

    def validate_reason(self, value: str) -> str:
        return _reason(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        order: ProductionOrder = self.context["order"]
        if len(attrs) == 1:
            raise serializers.ValidationError({"non_field_errors": ["No hay cambios."]})
        if attrs.get("line") is not None:
            _same("line", attrs["line"].plant_id, order.plant_id)
        _dates(attrs, order)
        return attrs


class SplitPartSerializer(StrictMixin, serializers.Serializer[None]):
    quantity = QuantityField()
    planned_start = serializers.DateTimeField(required=False, allow_null=True)
    planned_end = serializers.DateTimeField(required=False, allow_null=True)
    line = Visible(ProductionLine, required=False, allow_null=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        _dates(attrs)
        return attrs


class SplitSerializer(StrictMixin, serializers.Serializer[None]):
    parts = SplitPartSerializer(many=True)
    reason = serializers.CharField()

    def validate_reason(self, value: str) -> str:
        return _reason(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        order: ProductionOrder = self.context["order"]
        for part in attrs["parts"]:
            if part.get("line") is not None:
                _same("parts", part["line"].plant_id, order.plant_id)
        return attrs


def plant_ref(plant: Plant) -> dict[str, Any]:
    return {"id": str(plant.pk), "code": plant.code, "name": plant.name}


def line_ref(line: ProductionLine | None) -> dict[str, Any] | None:
    if line is None:
        return None
    return {"id": str(line.pk), "code": line.code, "name": line.name}


def item_ref(item: Any) -> dict[str, Any]:
    return {"id": str(item.pk), "code": item.code, "name": item.name}


def version_ref(version: RecipeVersion | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "id": str(version.pk),
        "recipe_code": version.recipe.code,
        "version_no": version.version_no,
        "status": version.status,
        "effective_from": version.effective_from.isoformat(),
        "effective_to": version.effective_to.isoformat() if version.effective_to else None,
        "content_hash": version.content_hash,
    }


INTEGRATION_LABEL = "Pendiente de integración; no transmitida"


def integration_state(order: ProductionOrder) -> dict[str, Any] | None:
    message = next(iter(order.outbox.all()), None) if hasattr(order, "outbox") else None
    if message is None:
        return None
    return {
        "message_id": str(message.message_id),
        "status": message.status,
        "label": INTEGRATION_LABEL if message.status == "pending" else "Cancelada",
        "target": message.target,
        "created_at": message.created_at.isoformat(),
    }


def order_data(order: ProductionOrder, access: Any, *, detail: bool = False) -> dict[str, Any]:
    plant = (order.plant_id, order.company_id)
    status = order.status
    editable = status in (OrderStatus.DRAFT, OrderStatus.PLANNED)
    data: dict[str, Any] = {
        "id": str(order.pk),
        "company": company_ref(order.company),
        "plant": plant_ref(order.plant),
        "order_no": order.order_no,
        "origin": order.origin,
        "source_system": order.source_system,
        "external_no": order.external_no,
        "external_type": order.external_type,
        "product": item_ref(order.product),
        "recipe_version": version_ref(order.recipe_version),
        "planned_quantity": decimal_text(order.planned_quantity),
        "produced_quantity": decimal_text(order.produced_quantity),
        "uom": unit_ref(order.uom),
        "line": line_ref(order.line),
        "priority": order.priority,
        "planned_start": order.planned_start.isoformat() if order.planned_start else None,
        "planned_end": order.planned_end.isoformat() if order.planned_end else None,
        "status": status,
        "status_reason": order.status_reason,
        "deviation_status": order.deviation_status,
        "parent": str(order.parent_id) if order.parent_id else None,
        "integration": integration_state(order),
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "capabilities": {
            "edit": editable and access.can(perms.EDIT, plant),
            "validate": status == OrderStatus.DRAFT and access.can(perms.EDIT, plant),
            "release": status == OrderStatus.PLANNED and access.can(perms.RELEASE, plant),
            "accept_deviation": editable
            and order.deviation_status == "pending"
            and access.can(perms.RELEASE, plant),
            "hold": status in (OrderStatus.PLANNED, OrderStatus.RELEASED)
            and access.can(perms.HOLD, plant),
            "resume": status == OrderStatus.HELD and access.can(perms.HOLD, plant),
            "cancel": status
            in (OrderStatus.DRAFT, OrderStatus.PLANNED, OrderStatus.RELEASED, OrderStatus.HELD)
            and access.can(perms.CANCEL, plant),
            "reschedule": status in (OrderStatus.DRAFT, OrderStatus.PLANNED, OrderStatus.HELD)
            and access.can(perms.RESCHEDULE, plant),
            "split": editable and access.can(perms.SPLIT, plant),
        },
    }
    if detail:
        data.update(
            {
                "notes": order.notes,
                "content_hash": order.content_hash,
                "received_at": order.received_at.isoformat() if order.received_at else None,
                "imported_at": order.imported_at.isoformat() if order.imported_at else None,
                "import_batch": str(order.import_batch_id) if order.import_batch_id else None,
                "deviation": {
                    "status": order.deviation_status,
                    "differences": order.deviation_summary,
                    "reason": order.deviation_reason,
                    "accepted_by": user_name(order.deviation_accepted_by),
                    "accepted_at": order.deviation_accepted_at.isoformat()
                    if order.deviation_accepted_at
                    else None,
                },
                # Sprint 08: destinos opcionales del perfil de importación.
                "erp": {
                    "batch_code": order.erp_batch_code or None,
                    "planned_cycles": order.erp_planned_cycles,
                    "recipe_code": order.erp_recipe_code or None,
                    "destination_location": (
                        {
                            "id": str(order.destination_location_id),
                            "code": order.destination_location.code,
                        }
                        if order.destination_location_id
                        else None
                    ),
                },
                "inventory_warnings": component_warnings(order),
                "released_by": user_name(order.released_by),
                "released_at": order.released_at.isoformat() if order.released_at else None,
                "children": [
                    {"id": str(c.pk), "order_no": c.order_no, "status": c.status}
                    for c in order.children.all().order_by("created_at")
                ],
                "created_by": user_name(order.created_by),
                "updated_by": user_name(order.updated_by),
            }
        )
    return data


def requirement_data(item: Any) -> dict[str, Any]:
    return {
        "line_no": item.line_no,
        "position": item.position,
        "material": item_ref(item.material),
        "external_code": item.external_code,
        "external_description": item.external_description,
        "quantity": decimal_text(item.quantity),
        "uom": unit_ref(item.uom),
        "source": item.source,
        "source_row": item.source_row,
        "planned_lot": item.planned_lot or None,
        "phase": item.phase or None,
        "location": (
            {"id": str(item.location_id), "code": item.location.code} if item.location_id else None
        ),
    }


def component_warnings(order: ProductionOrder) -> list[dict[str, Any]]:
    """Componentes sin ubicación de proceso en la línea (Sprint 08). Solo antes de terminar."""
    if order.line_id is None or order.status not in (
        OrderStatus.DRAFT,
        OrderStatus.PLANNED,
        OrderStatus.RELEASED,
        OrderStatus.HELD,
    ):
        return []
    from apps.inventory.services import component_location_issues

    return component_location_issues(order)[0]


def history_data(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "action": item.action,
        "from_status": item.from_status,
        "to_status": item.to_status,
        "actor": user_name(item.actor),
        "reason": item.reason,
        "details": item.details,
        "correlation_id": item.correlation_id,
        "created_at": item.created_at.isoformat(),
    }


def outbox_data(message: ExecutionOutbox) -> dict[str, Any]:
    return {
        "message_id": str(message.message_id),
        "contract_version": message.contract_version,
        "target": message.target,
        "status": message.status,
        "status_label": INTEGRATION_LABEL if message.status == "pending" else "Cancelada",
        "transmitted": False,
        "payload": message.payload,
        "payload_sha256": message.payload_sha256,
        "created_at": message.created_at.isoformat(),
        "cancelled_at": message.cancelled_at.isoformat() if message.cancelled_at else None,
        "cancel_reason": message.cancel_reason,
    }


# --- Secuencias -----------------------------------------------------------------------------------


class PrefixField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        if not isinstance(data, str):
            raise serializers.ValidationError("Escribe un texto.")
        value = data.strip().upper()
        import re

        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,19}", value):
            raise serializers.ValidationError(
                "Usa de 1 a 20 mayúsculas, dígitos, guion o guion bajo."
            )
        return value


class SequenceWriteSerializer(StrictMixin, serializers.Serializer[None]):
    plant = Visible(Plant, required=False, allow_null=True)
    company = serializers.UUIDField(required=False)
    prefix = PrefixField()
    padding = StrictInteger(required=False, min_value=1, max_value=PADDING_MAX)
    next_value = StrictInteger(required=False, min_value=1, max_value=10**15)
    reset = serializers.ChoiceField(choices=SequenceReset.choices, required=False)


class SequenceUpdateSerializer(StrictMixin, serializers.Serializer[None]):
    prefix = PrefixField(required=False)
    padding = StrictInteger(required=False, min_value=1, max_value=PADDING_MAX)
    next_value = StrictInteger(required=False, min_value=1, max_value=10**15)
    reset = serializers.ChoiceField(choices=SequenceReset.choices, required=False)


class SequenceCloneSerializer(StrictMixin, serializers.Serializer[None]):
    plant = Visible(Plant, required=False, allow_null=True)
    prefix = PrefixField(required=False)
    padding = StrictInteger(required=False, min_value=1, max_value=PADDING_MAX)
    next_value = StrictInteger(required=False, min_value=1, max_value=10**15)
    reset = serializers.ChoiceField(choices=SequenceReset.choices, required=False)


def sequence_data(sequence: OrderNumberSequence, access: Any) -> dict[str, Any]:
    manage = access.can_company(perms.MANAGE_SEQUENCES, sequence.company_id)
    return {
        "id": str(sequence.pk),
        "company": company_ref(sequence.company),
        "scope": sequence.scope,
        "plant": plant_ref(sequence.plant) if sequence.plant else None,
        "prefix": sequence.prefix,
        "padding": sequence.padding,
        "next_value": sequence.next_value,
        "reset": sequence.reset,
        "period_year": sequence.period_year,
        "next_number": sequence.format(sequence.next_value),
        "status": sequence.status,
        "issued_count": sequence.issued_count,
        "cloned_from": str(sequence.cloned_from_id) if sequence.cloned_from_id else None,
        "activated_at": sequence.activated_at.isoformat() if sequence.activated_at else None,
        "retired_at": sequence.retired_at.isoformat() if sequence.retired_at else None,
        "retire_reason": sequence.retire_reason,
        "created_at": sequence.created_at.isoformat(),
        "capabilities": {
            "edit": manage and sequence.status == "draft",
            "activate": manage and sequence.status == "draft",
            "retire": manage and sequence.status == "active",
            "clone": manage,
        },
    }


# --- Planeación ------------------------------------------------------------------------------------


class RouteSerializer(StrictMixin, serializers.Serializer[None]):
    plant = Visible(Plant, required=False)
    line = Visible(ProductionLine, required=False, allow_null=True)
    target = serializers.ChoiceField(choices=ExecutionTarget.choices)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        plant = attrs.get("plant") or self.context.get("plant")
        if plant is None:
            raise serializers.ValidationError({"plant": ["Este campo es obligatorio."]})
        if attrs.get("line") is not None:
            _same("line", attrs["line"].plant_id, plant.pk)
        attrs["plant"] = plant
        return attrs


def route_data(route: ExecutionRoute) -> dict[str, Any]:
    return {
        "id": str(route.pk),
        "plant": plant_ref(route.plant),
        "line": line_ref(route.line),
        "target": route.target,
        "updated_at": route.updated_at.isoformat(),
    }


class ConstraintSerializer(StrictMixin, serializers.Serializer[None]):
    line = Visible(ProductionLine)
    kind = serializers.ChoiceField(choices=ConstraintKind.choices)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    capacity_per_hour = QuantityField(required=False, allow_null=True)
    capacity_uom = Visible(UnitOfMeasure, required=False, allow_null=True)
    blocks_release = StrictBoolean(required=False)
    description = LineField(TEXT_MAX, required=False)
    is_active = StrictBoolean(required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        start = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        end = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if start is not None and end is not None and end <= start:
            raise serializers.ValidationError({"ends_at": ["Debe ser posterior al inicio."]})
        value = attrs.get("capacity_per_hour")
        if value is not None and value <= 0:
            raise serializers.ValidationError({"capacity_per_hour": ["Debe ser mayor que cero."]})
        return attrs


def constraint_data(item: PlanningConstraint) -> dict[str, Any]:
    return {
        "id": str(item.pk),
        "plant": plant_ref(item.plant),
        "line": line_ref(item.line),
        "kind": item.kind,
        "starts_at": item.starts_at.isoformat(),
        "ends_at": item.ends_at.isoformat(),
        "capacity_per_hour": decimal_text(item.capacity_per_hour)
        if item.capacity_per_hour is not None
        else None,
        "capacity_uom": unit_ref(item.capacity_uom),
        "blocks_release": item.blocks_release,
        "description": item.description,
        "is_active": item.is_active,
    }
