"""Servicios de inventario: configuración, movimientos, consumos, conciliación y trazabilidad.

Cada operación bloquea en el mismo orden (ejecución → ubicaciones por id → lote) y comprueba
dentro de la transacción. El saldo lo aplica PostgreSQL al insertar el movimiento; una regla
violada en la base se traduce a 409 con un código estable.

Ningún servicio lee ni escribe PLC, OPC UA, Modbus o SCADA. ``record_consumption`` es el mismo
para todos los orígenes: la terminal lo usa con ``manual`` y las integraciones de los Sprints 11
(HMI Lite) y 15 (SCADA) lo usarán con su origen.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Model, Q, Sum
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product, ThirdParty, UnitOfMeasure
from apps.catalog.validators import clean_reason
from apps.common.errors import MESSAGES, Conflict
from apps.execution.models import OPEN_RUN, Batch, LineMode, OwnerMode, ProductionRun
from apps.execution.services import owner_mode
from apps.execution.shifts import local_now
from apps.orders.models import ProductionOrder
from apps.organization.models import Plant
from apps.recipes.scaling import q, to_unit

from . import access as perms
from .access import InventoryAccess
from .audit import audit
from .models import (
    ConsumptionValidation,
    GenealogyLink,
    InventoryBalance,
    InventoryLot,
    InventoryMovement,
    InventoryPolicy,
    LocationKind,
    LotStatus,
    MaterialConsumption,
    MovementType,
    Source,
    StationType,
    StorageLocation,
    TransferRoute,
)

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."
ZERO = Decimal(0)
HUNDRED = Decimal(100)
TRACE_DEPTH = 12
TRACE_NODES = 500

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "inv_negative_balance": ("insufficient_balance", "El movimiento deja un saldo negativo."),
    "inv_loc_material": (
        "location_material_mismatch",
        "La ubicación solo recibe su material asignado.",
    ),
    "inv_loc_inactive": ("location_inactive", "La ubicación de destino está inactiva."),
    "inv_loc_code_uniq": ("duplicate_code", "Ya existe una ubicación con ese código en la planta."),
    "inv_loc_code": (
        "invalid_code",
        "El código usa letras, dígitos, punto, guion o guion bajo (hasta 40).",
    ),
    "inv_loc_line": ("invalid_reference", "La línea no es de la planta de la ubicación."),
    "inv_loc_vessel": (
        "invalid_reference",
        "El equipo no es un recipiente con capacidad de almacenamiento.",
    ),
    "storagelocation_equipment_id_key": (
        "equipment_in_use",
        "El recipiente ya es otra ubicación.",
    ),
    "inv_route_uniq": ("duplicate_route", "Ya existe una ruta entre esas ubicaciones."),
    "inv_station_code_uniq": ("duplicate_code", "Ya existe un tipo de estación con ese código."),
    "inv_lot_material_code_uniq": ("duplicate_lot", "Ya existe ese lote para el material."),
    "inv_lot_product_code_uniq": ("duplicate_lot", "Ya existe ese lote para el producto."),
    "inv_lot_code": (
        "invalid_lot_code",
        "El lote usa letras, dígitos, punto, guion, barra o guion bajo (hasta 60).",
    ),
    "inventorymovement_reverses_id_key": ("already_reversed", "El movimiento ya fue revertido."),
    "materialconsumption_reverses_id_key": ("already_reversed", "El consumo ya fue corregido."),
    "consumptionvalidation_consumption_id_key": (
        "already_validated",
        "El consumo ya fue validado.",
    ),
    "inv_lot_not_usable": (
        "lot_not_usable",
        "El lote está bloqueado, en cuarentena o vencido y no hay excepción autorizada.",
    ),
    "inv_cons_run_closed": ("run_closed", "La ejecución no está abierta."),
    "inv_cons_cycle_range": ("invalid_cycle", "El bache no corresponde a la ejecución."),
}


class InventoryDenied(PermissionDenied):
    """403 con los datos que se auditan como ``inventory.denied``."""

    def __init__(
        self,
        entity_type: str,
        operation: str,
        obj: Model | None = None,
        *,
        company_id: UUID | None = None,
        plant_id: UUID | None = None,
    ) -> None:
        super().__init__(MESSAGES["permission_denied"], code="permission_denied")
        self.entity_type = entity_type
        self.operation = operation
        self.company_id = getattr(obj, "company_id", None) or company_id
        self.plant_id = getattr(obj, "plant_id", None) or plant_id
        self.entity_id = str(getattr(obj, "pk", "") or "")


def _constraint(error: IntegrityError) -> str:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", "") or ""


def integrity(error: IntegrityError) -> Conflict:
    code, message = CONSTRAINTS.get(
        _constraint(error), ("integrity_error", "Los datos no cumplen las reglas de integridad.")
    )
    return Conflict(message, code=code)


def _save(obj: Model, **kwargs: Any) -> None:
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as error:
        raise integrity(error) from None


def _create[T: Model](model: type[T], **values: Any) -> T:
    obj = model(**values)
    _save(obj)
    return obj


def fixed(value: Decimal | int | None) -> str | None:
    return None if value is None else f"{q(Decimal(value)):f}"


def clean_reason_text(value: str) -> str:
    try:
        return clean_reason(value)
    except DjangoValidationError as error:
        raise ValidationError({"reason": list(error.messages)}) from None


def _neutral(field_name: str) -> ValidationError:
    return ValidationError({field_name: [NOT_VISIBLE]})


def _require(
    access: InventoryAccess, perm: str, plant: Any, entity: str, op: str, obj: Any = None
) -> None:
    if not access.can(perm, plant):
        plant_id, company_id = (
            (plant.pk, plant.company_id) if isinstance(plant, Plant) else (plant[0], plant[1])
        )
        raise InventoryDenied(entity, op, obj, company_id=company_id, plant_id=plant_id)


def _plant_ref(obj: Any) -> tuple[UUID, UUID]:
    return (obj.plant_id, obj.company_id)


def policy_for(plant: Plant) -> InventoryPolicy:
    found = InventoryPolicy.objects.filter(plant_id=plant.pk).first()
    return found if found is not None else InventoryPolicy(plant=plant, company_id=plant.company_id)


def today(plant: Plant) -> date:
    return local_now(plant, timezone.now()).date()


def item_of(lot: InventoryLot) -> Material | Product:
    return lot.material if lot.material_id else lot.product  # type: ignore[return-value]


def to_base(quantity: Decimal, uom: UnitOfMeasure, base: UnitOfMeasure, name: str) -> Decimal:
    if not uom.is_active or uom.dimension_id != base.dimension_id:
        raise ValidationError({name: [f"La unidad {uom.code} no es convertible a {base.code}."]})
    value = q(to_unit(quantity, uom, base))
    if value <= 0:
        raise ValidationError({name: ["La cantidad debe ser mayor que cero."]})
    return value


def lot_problems(lot: InventoryLot, plant: Plant) -> list[str]:
    """Motivos por los que un lote no se consume sin excepción."""
    problems = []
    if lot.status != LotStatus.AVAILABLE:
        problems.append("lot_status")
    if lot.expiry_date is not None and lot.expiry_date < today(plant):
        problems.append("lot_expired")
    return problems


def _lock_locations(*locations: StorageLocation | None) -> dict[UUID, StorageLocation]:
    ids = sorted({loc.pk for loc in locations if loc is not None})
    found = StorageLocation.objects.select_for_update(of=("self",)).select_related(
        "equipment__storage_capacity_uom"
    )
    return {loc.pk: loc for loc in found.filter(pk__in=ids).order_by("pk")}


def _check_capacity(location: StorageLocation, lot: InventoryLot, quantity: Decimal) -> None:
    """La capacidad del recipiente limita el saldo de la ubicación (con la ubicación bloqueada).
    Si la unidad de la capacidad no es convertible a la del material no se compara."""
    equipment = location.equipment
    if location.kind != LocationKind.PROCESS or equipment is None:
        return
    unit = equipment.storage_capacity_uom
    base = item_of(lot).base_uom
    if equipment.storage_capacity is None or unit is None or unit.dimension_id != base.dimension_id:
        return
    capacity = q(to_unit(equipment.storage_capacity, unit, base))
    current = InventoryBalance.objects.filter(location=location).aggregate(t=Sum("quantity"))["t"]
    if (current or ZERO) + quantity > capacity:
        raise Conflict(
            "La ubicación supera la capacidad de su recipiente.",
            code="location_over_capacity",
            fields={"quantity": [f"Capacidad: {fixed(capacity)} {base.code}."]},
        )


# --- Configuración -----------------------------------------------------------------------------------


POLICY_FIELDS = (
    "allow_negative_line",
    "require_routes",
    "validate_automatic",
    "require_component_location",
    "consumption_tolerance",
)


def save_policy(
    request: HttpRequest, access: InventoryAccess, plant: Plant, changes: dict[str, Any]
) -> InventoryPolicy:
    _require(access, perms.MANAGE_POLICY, plant, "inventory_policy", "update")

    def snapshot(item: InventoryPolicy) -> dict[str, Any]:
        return {name: str(getattr(item, name)) for name in POLICY_FIELDS}

    with transaction.atomic():
        Plant.objects.select_for_update().get(pk=plant.pk)
        policy = InventoryPolicy.objects.select_for_update().filter(plant_id=plant.pk).first()
        policy = policy or InventoryPolicy(plant=plant, company_id=plant.company_id)
        before = {} if policy._state.adding else snapshot(policy)
        for name in POLICY_FIELDS:
            if name in changes:
                setattr(policy, name, changes[name])
        policy.updated_by = request.user  # type: ignore[assignment]
        _save(policy)
        StorageLocation.objects.filter(plant=plant, kind=LocationKind.LINE).exclude(
            allow_negative=policy.allow_negative_line
        ).update(allow_negative=policy.allow_negative_line, updated_at=timezone.now())
        audit(
            request,
            Action.INVENTORY_CONFIG_CHANGED,
            policy,
            changes={"before": before, "after": snapshot(policy)},
        )
    return policy


def save_station_type(
    request: HttpRequest, access: InventoryAccess, obj: StationType, changes: dict[str, Any]
) -> StationType:
    if not access.can_company(perms.MANAGE_STATION_TYPES, obj.company_id):
        raise InventoryDenied("station_type", "save", obj, company_id=obj.company_id)
    with transaction.atomic():
        creating = obj._state.adding
        for name, value in changes.items():
            setattr(obj, name, value)
        obj.updated_by = request.user  # type: ignore[assignment]
        _save(obj)
        audit(
            request,
            Action.INVENTORY_CONFIG_CHANGED,
            obj,
            changes=changes | ({"created": True} if creating else {}),
        )
    return obj


LOCATION_FIELDS = (
    "code",
    "name",
    "kind",
    "line",
    "equipment",
    "assigned_material",
    "exclusive_material",
    "is_active",
)


def save_location(
    request: HttpRequest,
    access: InventoryAccess,
    location: StorageLocation,
    changes: dict[str, Any],
) -> StorageLocation:
    plant = location.plant
    _require(access, perms.MANAGE_LOCATIONS, plant, "storage_location", "save", location)
    with transaction.atomic():
        creating = location._state.adding
        if not creating:
            location = StorageLocation.objects.select_for_update().get(pk=location.pk)
        for name in LOCATION_FIELDS:
            if name in changes:
                setattr(location, name, changes[name])
        line = location.line
        if line is not None and (line.plant_id != plant.pk or not line.is_active):
            raise _neutral("line")
        equipment = location.equipment
        if equipment is not None:
            if location.kind != LocationKind.PROCESS:
                raise ValidationError(
                    {"equipment": ["Solo una ubicación de proceso tiene recipiente."]}
                )
            if equipment.plant_id != plant.pk:
                raise _neutral("equipment")
            if equipment.storage_capacity is None:
                raise ValidationError(
                    {"equipment": ["El equipo no tiene capacidad de almacenamiento (recipiente)."]}
                )
        material = location.assigned_material
        if material is not None and (material.company_id != plant.company_id):
            raise _neutral("assigned_material")
        if location.kind == LocationKind.LINE and line is None:
            raise ValidationError({"line": ["Una ubicación de línea indica su línea."]})
        if location.exclusive_material and material is None:
            raise ValidationError(
                {"assigned_material": ["Una ubicación exclusiva indica su material."]}
            )
        if not creating:
            stocked = InventoryBalance.objects.filter(location=location).exclude(quantity=0)
            if not location.is_active and stocked.exists():
                raise Conflict(
                    "La ubicación tiene saldo; vacíala antes de desactivarla.",
                    code="location_not_empty",
                )
            if (
                location.exclusive_material
                and stocked.exclude(lot__material_id=location.assigned_material_id).exists()
            ):
                raise Conflict(
                    "La ubicación tiene saldo de otro material.",
                    code="location_has_other_material",
                )
        location.allow_negative = (
            location.kind == LocationKind.LINE and policy_for(plant).allow_negative_line
        )
        location.updated_by = request.user  # type: ignore[assignment]
        if creating:
            location.created_by = request.user  # type: ignore[assignment]
        _save(location)
        audit(
            request,
            Action.INVENTORY_CONFIG_CHANGED,
            location,
            changes={k: v for k, v in changes.items()} | ({"created": True} if creating else {}),
        )
    return location


def save_route(
    request: HttpRequest, access: InventoryAccess, route: TransferRoute, changes: dict[str, Any]
) -> TransferRoute:
    plant = route.plant
    _require(access, perms.MANAGE_LOCATIONS, plant, "transfer_route", "save", route)
    with transaction.atomic():
        creating = route._state.adding
        for name in ("source", "target", "is_enabled"):
            if name in changes:
                setattr(route, name, changes[name])
        for name in ("source", "target"):
            if getattr(route, name).plant_id != plant.pk:
                raise _neutral(name)
        if route.source_id == route.target_id:
            raise ValidationError({"target": ["El destino debe ser distinto del origen."]})
        route.updated_by = request.user  # type: ignore[assignment]
        _save(route)
        audit(
            request,
            Action.INVENTORY_CONFIG_CHANGED,
            route,
            code=f"{route.source.code}→{route.target.code}",
            changes={"is_enabled": route.is_enabled} | ({"created": True} if creating else {}),
        )
    return route


# --- Lotes -------------------------------------------------------------------------------------------


@dataclass
class LotSpec:
    """Lote existente (``lot``) o los datos para buscarlo o crearlo al recibir."""

    lot: InventoryLot | None = None
    material: Material | None = None
    product: Product | None = None
    lot_code: str = ""
    owner: ThirdParty | None = None
    expiry_date: date | None = None
    source_batch: Batch | None = None


def resolve_lot(
    request: HttpRequest, company_id: UUID, spec: LotSpec, *, create: bool
) -> InventoryLot:
    if spec.lot is not None:
        if spec.lot.company_id != company_id:
            raise _neutral("lot")
        return InventoryLot.objects.select_for_update().get(pk=spec.lot.pk)
    item = spec.material or spec.product
    if item is None or not spec.lot_code:
        raise ValidationError({"lot": ["Indica el lote o el material y su código de lote."]})
    if item.company_id != company_id:
        raise _neutral("material" if spec.material else "product")
    if spec.owner is not None and spec.owner.company_id != company_id:
        raise _neutral("owner")
    if spec.source_batch is not None and spec.source_batch.company_id != company_id:
        raise _neutral("source_batch")
    found = (
        InventoryLot.objects.select_for_update()
        .filter(
            company_id=company_id,
            material=spec.material,
            product=spec.product,
            lot_code__iexact=spec.lot_code,
        )
        .first()
    )
    if found is not None:
        if spec.owner is not None and found.owner_id != spec.owner.pk:
            raise Conflict("El lote ya existe con otro propietario.", code="lot_owner_mismatch")
        return found
    if not create:
        raise _neutral("lot")
    if not item.is_active:
        raise ValidationError({"material" if spec.material else "product": ["Está inactivo."]})
    if spec.owner is not None and not spec.owner.is_active:
        raise ValidationError({"owner": ["El tercero está inactivo."]})
    if item.expiry_control and spec.expiry_date is None:
        raise ValidationError({"expiry_date": ["El material controla vencimiento: indícalo."]})
    lot = _create(
        InventoryLot,
        company_id=company_id,
        material=spec.material,
        product=spec.product,
        lot_code=spec.lot_code,
        owner=spec.owner,
        expiry_date=spec.expiry_date,
        source_batch=spec.source_batch,
        status=_initial_status(spec.source_batch),
        created_by=request.user,
        updated_by=request.user,
    )
    audit(request, Action.LOT_CREATED, lot, code=lot.lot_code, status=lot.status)
    return lot


def _initial_status(batch: Batch | None) -> str:
    """Un lote producido nace con el estado que dicta su decisión de calidad (Sprint 09)."""
    if batch is None:
        return LotStatus.AVAILABLE
    from apps.quality.services import lot_status_for_batch

    return lot_status_for_batch(batch)


def set_lot_status(
    request: HttpRequest, access: InventoryAccess, lot: InventoryLot, status: str, reason: str
) -> InventoryLot:
    """Bloquear, poner en cuarentena o liberar un lote: ``adjust`` en una planta de su empresa."""
    allowed = Plant.objects.filter(company_id=lot.company_id).filter(
        access.plants_q((perms.ADJUST,))
    )
    if not allowed.exists():
        raise InventoryDenied("inventory_lot", "status", lot, company_id=lot.company_id)
    with transaction.atomic():
        lot = InventoryLot.objects.select_for_update().get(pk=lot.pk)
        if lot.source_batch_id is not None:
            raise Conflict(
                "El estado de un lote producido lo decide calidad.", code="quality_controlled"
            )
        if lot.status == status:
            raise Conflict("El lote ya tiene ese estado.", code="same_status")
        before = lot.status
        lot.status = status
        lot.updated_by = request.user  # type: ignore[assignment]
        _save(lot)
        audit(
            request,
            Action.LOT_STATUS_CHANGED,
            lot,
            code=lot.lot_code,
            changes={"status": {"before": before, "after": status}},
            reason=reason,
        )
    return lot


def scan(access: InventoryAccess, code: str, plant: Plant) -> list[InventoryLot]:
    """Lotes de la empresa de la planta con ese código (etiqueta escaneada). Desconocido: 400."""
    text = code.strip()
    if not text or len(text) > 60:
        raise ValidationError({"code": [NOT_VISIBLE]})
    lots = list(
        InventoryLot.objects.select_related("material", "product", "owner")
        .filter(company_id=plant.company_id, lot_code__iexact=text)
        .order_by("pk")[:10]
    )
    if not lots:
        raise ValidationError({"code": [NOT_VISIBLE]})
    return lots


# --- Movimientos -------------------------------------------------------------------------------------


@dataclass
class MoveInput:
    quantity: Decimal
    uom: UnitOfMeasure
    lot: LotSpec = field(default_factory=LotSpec)
    from_location: StorageLocation | None = None
    to_location: StorageLocation | None = None
    reason: str = ""
    reference: str = ""


def _location_in(location: StorageLocation | None, plant: Plant, name: str) -> None:
    if location is not None and location.plant_id != plant.pk:
        raise _neutral(name)


def _insert_movement(
    request: HttpRequest,
    plant: Plant,
    movement_type: str,
    lot: InventoryLot,
    quantity: Decimal,
    data: MoveInput,
    **extra: Any,
) -> InventoryMovement:
    return _create(
        InventoryMovement,
        company_id=plant.company_id,
        plant=plant,
        movement_type=movement_type,
        lot=lot,
        from_location=data.from_location,
        to_location=data.to_location,
        quantity=quantity,
        entered_quantity=data.quantity,
        entered_uom=data.uom,
        reason=data.reason,
        reference=data.reference,
        actor=request.user,
        **extra,
    )


def receive(
    request: HttpRequest, access: InventoryAccess, plant: Plant, data: MoveInput
) -> InventoryMovement:
    """Recepción de un lote (o entrada de producción si el lote viene de un lote producido)."""
    _require(access, perms.MOVE, plant, "inventory_movement", "receive")
    _location_in(data.to_location, plant, "location")
    with transaction.atomic():
        locations = _lock_locations(data.to_location)
        destination = locations[data.to_location.pk]  # type: ignore[union-attr]
        lot = resolve_lot(request, plant.company_id, data.lot, create=True)
        quantity = to_base(data.quantity, data.uom, item_of(lot).base_uom, "quantity")
        _check_capacity(destination, lot, quantity)
        kind = MovementType.PRODUCTION if lot.source_batch_id else MovementType.RECEIPT
        movement = _insert_movement(request, plant, kind, lot, quantity, data)
        audit(request, Action.MOVEMENT_RECORDED, movement, code=lot.lot_code, type=kind)
    return movement


MOVE_RULES = {
    MovementType.ISSUE: (
        (LocationKind.WAREHOUSE,),
        (LocationKind.LINE, LocationKind.PROCESS),
        "Una entrega va de una bodega a una ubicación de línea o de proceso.",
    ),
    MovementType.RETURN: (
        (LocationKind.LINE, LocationKind.PROCESS),
        (LocationKind.WAREHOUSE,),
        "Una devolución va de una ubicación de línea o de proceso a una bodega.",
    ),
    MovementType.TRANSFER: (tuple(LocationKind), tuple(LocationKind), ""),
}


def move(
    request: HttpRequest,
    access: InventoryAccess,
    plant: Plant,
    kind: str,
    data: MoveInput,
) -> InventoryMovement:
    """Entrega a línea, traslado o devolución entre dos ubicaciones de la planta."""
    _require(access, perms.MOVE, plant, "inventory_movement", kind)
    _location_in(data.from_location, plant, "from_location")
    _location_in(data.to_location, plant, "to_location")
    if data.from_location is None or data.to_location is None:
        raise ValidationError({"to_location": ["Indica origen y destino."]})
    if data.from_location.pk == data.to_location.pk:
        raise ValidationError({"to_location": ["El destino debe ser distinto del origen."]})
    sources, targets, message = MOVE_RULES[kind]  # type: ignore[index]
    if data.from_location.kind not in sources or data.to_location.kind not in targets:
        raise ValidationError({"to_location": [message]})
    with transaction.atomic():
        _lock_locations(data.from_location, data.to_location)
        destination = StorageLocation.objects.select_related("equipment__storage_capacity_uom").get(
            pk=data.to_location.pk
        )
        if not destination.is_active:
            raise Conflict("La ubicación de destino está inactiva.", code="location_inactive")
        if kind in (MovementType.ISSUE, MovementType.TRANSFER) and policy_for(plant).require_routes:
            enabled = TransferRoute.objects.filter(
                source=data.from_location, target=data.to_location, is_enabled=True
            ).exists()
            if not enabled:
                raise Conflict(
                    "No hay una ruta habilitada entre esas ubicaciones.", code="route_disabled"
                )
        lot = resolve_lot(request, plant.company_id, data.lot, create=False)
        quantity = to_base(data.quantity, data.uom, item_of(lot).base_uom, "quantity")
        _check_capacity(destination, lot, quantity)
        movement = _insert_movement(request, plant, kind, lot, quantity, data)
        audit(request, Action.MOVEMENT_RECORDED, movement, code=lot.lot_code, type=kind)
    return movement


def adjust(
    request: HttpRequest,
    access: InventoryAccess,
    plant: Plant,
    direction: str,
    data: MoveInput,
) -> InventoryMovement:
    """Ajuste supervisado con motivo (incluye vaciado forzado y cortes). No limita la capacidad."""
    _require(access, perms.ADJUST, plant, "inventory_movement", "adjust")
    location = data.to_location if direction == "in" else data.from_location
    _location_in(location, plant, "location")
    if location is None:
        raise ValidationError({"location": ["Indica la ubicación."]})
    with transaction.atomic():
        _lock_locations(location)
        lot = resolve_lot(request, plant.company_id, data.lot, create=direction == "in")
        quantity = to_base(data.quantity, data.uom, item_of(lot).base_uom, "quantity")
        kind = MovementType.ADJUST_IN if direction == "in" else MovementType.ADJUST_OUT
        movement = _insert_movement(
            request, plant, kind, lot, quantity, data, approved_by=request.user
        )
        audit(
            request,
            Action.ADJUSTMENT_RECORDED,
            movement,
            code=lot.lot_code,
            type=kind,
            reason=data.reason,
        )
    return movement


def reverse_movement(
    request: HttpRequest, access: InventoryAccess, movement: InventoryMovement, reason: str
) -> InventoryMovement:
    """Contramovimiento de una recepción, entrega, traslado, devolución o ajuste."""
    plant = movement.plant
    _require(access, perms.ADJUST, plant, "inventory_movement", "reverse", movement)
    if movement.movement_type == MovementType.REVERSAL:
        raise Conflict("Un contramovimiento no se revierte.", code="invalid_reversal")
    if movement.movement_type == MovementType.CONSUMPTION:
        raise Conflict(
            "Un consumo se corrige desde la ejecución.", code="consumption_reversal_required"
        )
    with transaction.atomic():
        _lock_locations(movement.from_location, movement.to_location)
        InventoryLot.objects.select_for_update().get(pk=movement.lot_id)
        if InventoryMovement.objects.filter(reverses=movement).exists():
            raise Conflict("El movimiento ya fue revertido.", code="already_reversed")
        reversal = _create(
            InventoryMovement,
            company_id=movement.company_id,
            plant=plant,
            movement_type=MovementType.REVERSAL,
            lot_id=movement.lot_id,
            from_location=movement.to_location,
            to_location=movement.from_location,
            quantity=movement.quantity,
            entered_quantity=movement.entered_quantity,
            entered_uom=movement.entered_uom,
            run_id=movement.run_id,
            reverses=movement,
            reason=reason,
            actor=request.user,
            approved_by=request.user,
        )
        audit(
            request,
            Action.MOVEMENT_REVERSED,
            reversal,
            code=movement.lot.lot_code,
            reverses=str(movement.pk),
            reason=reason,
        )
    return reversal


# --- Consumos ----------------------------------------------------------------------------------------


@dataclass
class ConsumptionInput:
    quantity: Decimal
    uom: UnitOfMeasure
    lot: InventoryLot | None = None
    lot_code: str = ""
    material: Material | None = None
    requirement_line_no: int | None = None
    location: StorageLocation | None = None
    cycle_no: int | None = None
    station_type: StationType | None = None
    exception_reason: str = ""


def _requirement(run: ProductionRun, data: ConsumptionInput) -> dict[str, Any] | None:
    rows = run.snapshot.get("requirements") or []
    if data.requirement_line_no is not None:
        for row in rows:
            if row["line_no"] == data.requirement_line_no:
                return row
        raise ValidationError({"requirement_line_no": ["La línea no existe en la ejecución."]})
    if data.material is not None:
        for row in rows:
            if row["material"]["id"] == str(data.material.pk):
                return row
    return None


def _default_location(run: ProductionRun, material_id: UUID, row: dict[str, Any] | None) -> Any:
    if row and row.get("location"):
        found = StorageLocation.objects.filter(pk=row["location"]["id"], is_active=True).first()
        if found is not None:
            return found
    process = StorageLocation.objects.filter(
        plant_id=run.plant_id,
        line_id=run.line_id,
        kind=LocationKind.PROCESS,
        assigned_material_id=material_id,
        is_active=True,
    ).order_by("code")
    found = process.first()
    if found is not None:
        return found
    return (
        StorageLocation.objects.filter(
            plant_id=run.plant_id, line_id=run.line_id, kind=LocationKind.LINE, is_active=True
        )
        .order_by("code")
        .first()
    )


def _owners_in_run(run: ProductionRun) -> set[UUID | None]:
    """Propietarios de los lotes con consumo neto positivo en la ejecución."""
    net: dict[UUID, Decimal] = defaultdict(Decimal)
    owners: dict[UUID, UUID | None] = {}
    for item in MaterialConsumption.objects.filter(run=run).select_related("lot"):
        sign = -1 if item.reverses_id else 1
        net[item.lot_id] += sign * item.quantity
        owners[item.lot_id] = item.lot.owner_id
    return {owners[lot_id] for lot_id, value in net.items() if value > 0}


def record_consumption(
    request: HttpRequest,
    access: InventoryAccess,
    run: ProductionRun,
    data: ConsumptionInput,
    *,
    source: str = Source.MANUAL,
) -> MaterialConsumption:
    plant = run.plant
    _require(access, perms.RECORD, plant, "material_consumption", "record", run)
    with transaction.atomic():
        run = ProductionRun.objects.select_for_update().select_related("plant").get(pk=run.pk)
        if source == Source.MANUAL:
            if owner_mode(run.line) != OwnerMode.MANUAL_TERMINAL:
                raise Conflict(
                    "La línea tiene control externo: sus consumos llegan del PLC o del SCADA.",
                    code="execution_owned_externally",
                )
            if run.status not in OPEN_RUN:
                raise Conflict("La ejecución no está abierta.", code="run_closed")
        row = _requirement(run, data)
        material: Material | None = data.material
        if row is not None:
            material = Material.objects.select_related("base_uom").get(pk=row["material"]["id"])
            if data.material is not None and data.material.pk != material.pk:
                raise ValidationError(
                    {"material": ["No corresponde a la línea del requerimiento."]}
                )
        if material is None:
            raise ValidationError(
                {"material": ["Indica el material o la línea del requerimiento."]}
            )
        if material.company_id != run.company_id:
            raise _neutral("material")
        if data.lot is not None:
            lot = data.lot
        elif data.lot_code:
            lot = InventoryLot.objects.filter(
                company_id=run.company_id, material=material, lot_code__iexact=data.lot_code
            ).first()  # type: ignore[assignment]
            if lot is None:
                raise _neutral("lot_code")
        else:
            raise ValidationError({"lot": ["Indica el lote (o escanea su etiqueta)."]})
        if lot.company_id != run.company_id or lot.material_id != material.pk:
            raise _neutral("lot")
        location = data.location or _default_location(run, material.pk, row)
        if location is None:
            raise ValidationError({"location": ["Indica la ubicación de donde se consume."]})
        _location_in(location, plant, "location")
        if data.station_type is not None and data.station_type.company_id != run.company_id:
            raise _neutral("station_type")
        if run.line_mode == LineMode.CONTINUOUS and data.cycle_no is not None:
            raise ValidationError({"cycle_no": ["La ejecución es continua: no tiene baches."]})
        if data.cycle_no is not None and run.planned_cycles and data.cycle_no > run.planned_cycles:
            raise ValidationError(
                {"cycle_no": [f"La ejecución tiene {run.planned_cycles} baches planeados."]}
            )
        _lock_locations(location)
        lot = InventoryLot.objects.select_for_update().get(pk=lot.pk)
        quantity = to_base(data.quantity, data.uom, material.base_uom, "quantity")
        exceptions = lot_problems(lot, plant)
        owners = _owners_in_run(run)
        if owners and owners != {lot.owner_id}:
            exceptions.append("mixed_owner")
        approved_by = None
        if exceptions:
            reason = data.exception_reason.strip()
            if len(reason) < 10:
                raise Conflict(
                    "El consumo necesita una excepción autorizada con motivo.",
                    code="exception_required",
                    fields={"exceptions": exceptions},
                )
            _require(access, perms.APPROVE, plant, "material_consumption", "exception", run)
            approved_by = request.user
        movement = _create(
            InventoryMovement,
            company_id=run.company_id,
            plant=plant,
            movement_type=MovementType.CONSUMPTION,
            lot=lot,
            from_location=location,
            quantity=quantity,
            entered_quantity=data.quantity,
            entered_uom=data.uom,
            run=run,
            source=source,
            actor=request.user,
            approved_by=approved_by,
        )
        now = timezone.now()
        consumption = _create(
            MaterialConsumption,
            company_id=run.company_id,
            plant=plant,
            run=run,
            batch_id=run.batch_id,
            requirement_line_no=row["line_no"] if row else None,
            material=material,
            lot=lot,
            location=location,
            quantity=quantity,
            entered_quantity=data.quantity,
            entered_uom=data.uom,
            cycle_no=data.cycle_no,
            station_type=data.station_type,
            source=source,
            requires_validation=source != Source.MANUAL and policy_for(plant).validate_automatic,
            movement=movement,
            exceptions=exceptions,
            exception_reason=data.exception_reason.strip() if exceptions else "",
            approved_by=approved_by,
            recorded_by=request.user,
            recorded_at=now,
        )
        _create(
            GenealogyLink,
            company_id=run.company_id,
            source_lot=lot,
            target_batch_id=run.batch_id,
            quantity=quantity,
            consumption=consumption,
            created_at=now,
        )
        audit(
            request,
            Action.CONSUMPTION_RECORDED,
            consumption,
            code=lot.lot_code,
            run=str(run.pk),
            source=source,
            exceptions=exceptions,
            reason=consumption.exception_reason,
        )
    return consumption


def reverse_consumption(
    request: HttpRequest,
    access: InventoryAccess,
    consumption: MaterialConsumption,
    reason: str,
) -> MaterialConsumption:
    """Corrección supervisada por contramovimiento: el lote vuelve a su ubicación."""
    plant = consumption.plant
    _require(access, perms.APPROVE, plant, "material_consumption", "reverse", consumption)
    if consumption.reverses_id is not None:
        raise Conflict("Una corrección no se corrige.", code="invalid_reversal")
    with transaction.atomic():
        ProductionRun.objects.select_for_update().get(pk=consumption.run_id)
        _lock_locations(consumption.location)
        InventoryLot.objects.select_for_update().get(pk=consumption.lot_id)
        if MaterialConsumption.objects.filter(reverses=consumption).exists():
            raise Conflict("El consumo ya fue corregido.", code="already_reversed")
        original = consumption.movement
        movement = _create(
            InventoryMovement,
            company_id=consumption.company_id,
            plant=plant,
            movement_type=MovementType.REVERSAL,
            lot_id=consumption.lot_id,
            to_location=original.from_location,
            quantity=original.quantity,
            entered_quantity=original.entered_quantity,
            entered_uom=original.entered_uom,
            run_id=original.run_id,
            reverses=original,
            reason=reason,
            actor=request.user,
            approved_by=request.user,
        )
        now = timezone.now()
        reversal = _create(
            MaterialConsumption,
            company_id=consumption.company_id,
            plant=plant,
            run_id=consumption.run_id,
            batch_id=consumption.batch_id,
            requirement_line_no=consumption.requirement_line_no,
            material_id=consumption.material_id,
            lot_id=consumption.lot_id,
            location_id=consumption.location_id,
            quantity=consumption.quantity,
            entered_quantity=consumption.entered_quantity,
            entered_uom_id=consumption.entered_uom_id,
            cycle_no=consumption.cycle_no,
            station_type_id=consumption.station_type_id,
            source=Source.MANUAL,
            movement=movement,
            reverses=consumption,
            reason=reason,
            approved_by=request.user,
            recorded_by=request.user,
            recorded_at=now,
        )
        _create(
            GenealogyLink,
            company_id=consumption.company_id,
            source_lot_id=consumption.lot_id,
            target_batch_id=consumption.batch_id,
            quantity=-consumption.quantity,
            consumption=reversal,
            created_at=now,
        )
        audit(
            request,
            Action.CONSUMPTION_REVERSED,
            reversal,
            code=consumption.lot.lot_code,
            reverses=str(consumption.pk),
            reason=reason,
        )
    return reversal


def validate_consumption(
    request: HttpRequest,
    access: InventoryAccess,
    consumption: MaterialConsumption,
    comment: str,
) -> ConsumptionValidation:
    plant = consumption.plant
    _require(access, perms.APPROVE, plant, "material_consumption", "validate", consumption)
    if not consumption.requires_validation or consumption.reverses_id is not None:
        raise Conflict("El consumo no espera validación.", code="not_pending")
    with transaction.atomic():
        MaterialConsumption.objects.select_for_update().get(pk=consumption.pk)
        if ConsumptionValidation.objects.filter(consumption=consumption).exists():
            raise Conflict("El consumo ya fue validado.", code="already_validated")
        validation = _create(
            ConsumptionValidation,
            company_id=consumption.company_id,
            consumption=consumption,
            comment=comment,
            validated_by=request.user,
            validated_at=timezone.now(),
        )
        audit(request, Action.CONSUMPTION_VALIDATED, consumption, code=consumption.lot.lot_code)
    return validation


# --- Conciliación teórico-real -------------------------------------------------------------------


def _status(theoretical: Decimal, actual: Decimal, tolerance: Decimal) -> str:
    if theoretical == 0:
        return "unplanned" if actual else "ok"
    deviation = (actual - theoretical) / theoretical * HUNDRED
    if abs(deviation) <= tolerance:
        return "ok"
    return "over" if deviation > 0 else "under"


def reconciliation(run: ProductionRun) -> dict[str, Any]:
    """Teórico (requerimientos de la orden escalados a lo producido) frente a lo consumido, por
    línea del requerimiento, por bache, por tipo de estación y por lote."""
    snapshot = run.snapshot
    order_planned = Decimal(snapshot["order"]["planned_quantity"])
    produced = run.good_quantity + run.rejected_quantity + run.rework_quantity
    factor = produced / order_planned if order_planned else ZERO
    assigned_factor = run.assigned_quantity / order_planned if order_planned else ZERO
    tolerance = policy_for(run.plant).consumption_tolerance
    consumptions = list(
        MaterialConsumption.objects.filter(run=run).select_related(
            "lot", "material__base_uom", "station_type"
        )
    )
    units = {u.code: u for u in UnitOfMeasure.objects.all()}
    materials = {
        m.pk: m
        for m in Material.objects.select_related("base_uom").filter(
            pk__in={row["material"]["id"] for row in snapshot.get("requirements") or []}
            | {c.material_id for c in consumptions}
        )
    }
    actual_by_line: dict[int | None, Decimal] = defaultdict(Decimal)
    unplanned: dict[UUID, Decimal] = defaultdict(Decimal)
    by_cycle: dict[tuple[int, UUID], Decimal] = defaultdict(Decimal)
    by_station: dict[tuple[str, UUID], Decimal] = defaultdict(Decimal)
    lots_by_line: dict[int | None, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    pending = 0
    validated = {
        v.consumption_id
        for v in ConsumptionValidation.objects.filter(consumption__run=run).only("consumption_id")
    }
    for item in consumptions:
        value = -item.quantity if item.reverses_id else item.quantity
        if item.requirement_line_no is None:
            unplanned[item.material_id] += value
        else:
            actual_by_line[item.requirement_line_no] += value
        lots_by_line[item.requirement_line_no][item.lot.lot_code] += value
        if item.cycle_no is not None:
            by_cycle[(item.cycle_no, item.material_id)] += value
        station = item.station_type.code if item.station_type else ""
        by_station[(station, item.material_id)] += value
        if item.requires_validation and item.reverses_id is None and item.pk not in validated:
            pending += 1
    lines = []
    for row in snapshot.get("requirements") or []:
        material = materials[UUID(row["material"]["id"])]
        base = material.base_uom
        unit = units.get(row["uom"], base)
        full = q(to_unit(Decimal(row["quantity"]), unit, base))
        theoretical = q(full * factor)
        actual = q(actual_by_line.get(row["line_no"], ZERO))
        used = {code: fixed(v) for code, v in lots_by_line[row["line_no"]].items() if v}
        lines.append(
            {
                "line_no": row["line_no"],
                "material": {"id": str(material.pk), "code": material.code, "name": material.name},
                "uom": base.code,
                "theoretical_assigned": fixed(q(full * assigned_factor)),
                "theoretical": fixed(theoretical),
                "actual": fixed(actual),
                "difference": fixed(actual - theoretical),
                "status": _status(theoretical, actual, tolerance),
                "planned_lot": row.get("planned_lot"),
                "phase": row.get("phase"),
                "lots": used,
                "lot_differs": bool(row.get("planned_lot"))
                and any(code.lower() != row["planned_lot"].lower() for code in used),
            }
        )
    extra = [
        {
            "material": {
                "id": str(material_id),
                "code": materials[material_id].code,
                "name": materials[material_id].name,
            },
            "uom": materials[material_id].base_uom.code,
            "actual": fixed(value),
            "status": "unplanned",
        }
        for material_id, value in unplanned.items()
        if value
    ]

    def material_ref(material_id: UUID) -> dict[str, str]:
        return {"id": str(material_id), "code": materials[material_id].code}

    cycles = []
    if run.line_mode == LineMode.CYCLES and run.planned_cycles:
        per_cycle = {
            line["material"]["id"]: Decimal(line["theoretical_assigned"]) / run.planned_cycles
            for line in lines
        }
        for (cycle_no, material_id), value in sorted(
            by_cycle.items(), key=lambda kv: (kv[0][0], materials[kv[0][1]].code)
        ):
            theoretical = q(per_cycle.get(str(material_id), ZERO))
            cycles.append(
                {
                    "cycle_no": cycle_no,
                    "material": material_ref(material_id),
                    "theoretical": fixed(theoretical),
                    "actual": fixed(value),
                    "status": _status(theoretical, q(value), tolerance),
                }
            )
    stations = [
        {"station_type": code or None, "material": material_ref(material_id), "actual": fixed(v)}
        for (code, material_id), v in sorted(
            by_station.items(), key=lambda kv: (kv[0][0], materials[kv[0][1]].code)
        )
        if v
    ]
    return {
        "run": str(run.pk),
        "batch": {"id": str(run.batch_id), "code": run.batch.code},
        "produced": fixed(produced),
        "assigned": fixed(run.assigned_quantity),
        "order_planned": fixed(order_planned),
        "uom": snapshot["quantity"]["uom"],
        "tolerance": fixed(tolerance),
        "pending_validation": pending,
        "lines": lines,
        "unplanned": extra,
        "cycles": cycles,
        "stations": stations,
    }


# --- Trazabilidad ------------------------------------------------------------------------------------


def _net_links(query: Q) -> dict[tuple[UUID, UUID], Decimal]:
    rows = GenealogyLink.objects.filter(query).values("source_lot_id", "target_batch_id")
    totals = rows.annotate(total=Sum("quantity"))
    return {(r["source_lot_id"], r["target_batch_id"]): r["total"] for r in totals if r["total"]}


def _batch_node(batch: Batch) -> dict[str, Any]:
    return {
        "type": "batch",
        "id": str(batch.pk),
        "code": batch.code,
        "plant": str(batch.plant_id),
        "product": {"id": str(batch.product_id), "code": batch.product.code},
        "quality_status": batch.quality_status,
        "manufacturing_date": batch.manufacturing_date.isoformat(),
    }


def _lot_node(lot: InventoryLot) -> dict[str, Any]:
    item = item_of(lot)
    return {
        "type": "lot",
        "id": str(lot.pk),
        "code": lot.lot_code,
        "item": {"id": str(item.pk), "code": item.code, "name": item.name},
        "owner": {"id": str(lot.owner_id), "code": lot.owner.code} if lot.owner_id else None,
        "status": lot.status,
        "expiry_date": lot.expiry_date.isoformat() if lot.expiry_date else None,
        "source_batch": str(lot.source_batch_id) if lot.source_batch_id else None,
    }


def backward(batch: Batch, visible: Q) -> dict[str, Any]:
    """Del lote producido hacia los lotes consumidos y, a través de lotes fabricados en planta,
    hacia sus propios insumos. ``visible`` filtra los consumos por planta visible."""
    nodes: dict[str, dict[str, Any]] = {f"batch:{batch.pk}": _batch_node(batch)}
    edges: list[dict[str, Any]] = []
    frontier = [batch.pk]
    seen_batches = {batch.pk}
    hidden = 0
    for depth in range(1, TRACE_DEPTH + 1):
        if not frontier or len(nodes) >= TRACE_NODES:
            break
        visible_ids = set(
            MaterialConsumption.objects.filter(batch_id__in=frontier)
            .filter(visible)
            .values_list("batch_id", flat=True)
        )
        hidden += len(set(frontier) - visible_ids - {batch.pk})
        links = _net_links(
            Q(target_batch_id__in=visible_ids | {batch.pk})
            & Q(consumption__in=MaterialConsumption.objects.filter(visible))
        )
        lots = InventoryLot.objects.select_related("material", "product", "owner").in_bulk(
            {lot_id for lot_id, _ in links}
        )
        next_frontier = []
        for (lot_id, batch_id), quantity in links.items():
            if quantity <= 0:
                continue
            lot = lots[lot_id]
            nodes.setdefault(f"lot:{lot_id}", _lot_node(lot))
            edges.append(
                {
                    "from": f"lot:{lot_id}",
                    "to": f"batch:{batch_id}",
                    "quantity": fixed(quantity),
                    "uom": item_of(lot).base_uom.code,
                    "depth": depth,
                }
            )
            source = lot.source_batch_id
            if source is not None and source not in seen_batches:
                seen_batches.add(source)
                producer = Batch.objects.select_related("product").get(pk=source)
                nodes[f"batch:{source}"] = _batch_node(producer)
                edges.append({"from": f"batch:{source}", "to": f"lot:{lot_id}", "depth": depth})
                next_frontier.append(source)
        frontier = next_frontier
    return {
        "root": f"batch:{batch.pk}",
        "nodes": list(nodes.values()),
        "edges": edges,
        "hidden": hidden,
        "truncated": bool(frontier),
    }


def forward(lot: InventoryLot, visible: Q) -> dict[str, Any]:
    """Del lote consumido hacia los lotes producidos que lo usaron y, a través de los lotes que
    se fabricaron con ellos, hacia los siguientes productos."""
    nodes: dict[str, dict[str, Any]] = {f"lot:{lot.pk}": _lot_node(lot)}
    edges: list[dict[str, Any]] = []
    frontier = {lot.pk}
    seen_lots = {lot.pk}
    for depth in range(1, TRACE_DEPTH + 1):
        if not frontier or len(nodes) >= TRACE_NODES:
            break
        links = _net_links(
            Q(source_lot_id__in=frontier)
            & Q(consumption__in=MaterialConsumption.objects.filter(visible))
        )
        batches = Batch.objects.select_related("product").in_bulk({b for _, b in links})
        next_frontier: set[UUID] = set()
        for (lot_id, batch_id), quantity in links.items():
            if quantity <= 0:
                continue
            nodes.setdefault(f"batch:{batch_id}", _batch_node(batches[batch_id]))
            source = InventoryLot.objects.select_related("material", "product").get(pk=lot_id)
            edges.append(
                {
                    "from": f"lot:{lot_id}",
                    "to": f"batch:{batch_id}",
                    "quantity": fixed(quantity),
                    "uom": item_of(source).base_uom.code,
                    "depth": depth,
                }
            )
            for produced in InventoryLot.objects.select_related(
                "material", "product", "owner"
            ).filter(source_batch_id=batch_id):
                if produced.pk in seen_lots:
                    continue
                seen_lots.add(produced.pk)
                nodes[f"lot:{produced.pk}"] = _lot_node(produced)
                edges.append(
                    {"from": f"batch:{batch_id}", "to": f"lot:{produced.pk}", "depth": depth}
                )
                next_frontier.add(produced.pk)
        frontier = next_frontier
    return {
        "root": f"lot:{lot.pk}",
        "nodes": list(nodes.values()),
        "edges": edges,
        "hidden": 0,
        "truncated": bool(frontier),
    }


# --- Liberación de órdenes (aviso de componentes sin ubicación) -------------------------------------


def component_location_issues(order: ProductionOrder) -> tuple[list[dict[str, Any]], bool]:
    """Componentes sin ubicación de proceso en la línea de la orden.

    Solo aplica si la línea dosifica desde ubicaciones (tiene al menos una ubicación de proceso
    activa). Devuelve (avisos, bloquea) según la política de la planta.
    """
    if order.line_id is None:
        return [], False
    process = StorageLocation.objects.filter(
        line_id=order.line_id, kind=LocationKind.PROCESS, is_active=True
    )
    if not process.exists():
        return [], False
    covered = set(
        process.exclude(assigned_material__isnull=True).values_list(
            "assigned_material_id", flat=True
        )
    )
    warnings = []
    seen: set[UUID] = set()
    for item in order.requirements.select_related("material").order_by("line_no"):
        if item.location_id or item.material_id in covered or item.material_id in seen:
            continue
        seen.add(item.material_id)
        warnings.append(
            {
                "kind": "component_without_location",
                "material": str(item.material_id),
                "material_code": item.material.code,
                "message": f"El material {item.material.code} no tiene ubicación de proceso en "
                "la línea.",
            }
        )
    blocks = bool(warnings) and policy_for(order.plant).require_component_location
    return warnings, blocks
