"""Servicios de escritura de órdenes: autorización, reglas, transacción, historial y auditoría.

Cada escritura bloquea primero la fila de la orden y comprueba el estado dentro de la misma
transacción. PostgreSQL repite las reglas críticas (transiciones, inmutabilidad, liberación con
receta aprobada, línea de la planta); una violación se traduce a 409 con un código estable.
"""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Model
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from apps.assets.configuration import decimal_text
from apps.audit.models import AuditEvent
from apps.catalog.models import Material, Product, UnitOfMeasure
from apps.common.correlation import get_correlation_id
from apps.common.errors import MESSAGES, Conflict
from apps.organization.models import Plant, ProductionLine
from apps.recipes.models import RecipeComponent, RecipeVersion, VersionStatus
from apps.recipes.scaling import ScaleError, q, scale, to_unit

from . import access as perms
from . import numbering
from .access import OrdersAccess
from .audit import audit, snapshot
from .models import (
    CONTRACT_VERSION,
    EDITABLE,
    ERP_ORIGINS,
    MAX_REQUIREMENTS,
    MAX_SPLIT_CHILDREN,
    ConstraintKind,
    DeviationStatus,
    ExecutionOutbox,
    ExecutionRoute,
    OrderNumberSequence,
    OrderRequirement,
    OrderSplit,
    OrderStatus,
    OrderStatusHistory,
    Origin,
    OutboxStatus,
    PlanningConstraint,
    ProductionOrder,
    RequirementSource,
    SequenceReset,
    SequenceScope,
    SequenceStatus,
)

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "ord_order_no_uniq": (
        "duplicate_order_no",
        "Ya existe una orden con ese número en la planta.",
    ),
    "ord_external_uniq": (
        "duplicate_external_order",
        "Ya existe una orden con ese número externo para el sistema de origen.",
    ),
    "ord_order_transition": ("invalid_transition", "La transición de estado no es válida."),
    "ord_order_immutable": (
        "order_immutable",
        "La orden ya no admite ese cambio en su estado actual.",
    ),
    "ord_order_identity": ("immutable_field", "La identidad de la orden no cambia."),
    "ord_order_recipe_not_releasable": (
        "recipe_not_releasable",
        "Solo se libera con una versión aprobada de la receta del producto.",
    ),
    "ord_line_in_plant": ("line_not_in_plant", "La línea no pertenece a la planta."),
    "ord_order_scheduled_has_dates": (
        "dates_required",
        "Una orden planeada o liberada necesita fechas de inicio y fin.",
    ),
    "ord_order_released_ready": (
        "order_not_releasable",
        "La orden necesita una versión de receta y ninguna desviación pendiente.",
    ),
    "ord_order_dates_range": ("invalid_dates", "El fin planeado debe ser posterior al inicio."),
    "ord_req_not_editable": (
        "order_immutable",
        "Los requerimientos solo cambian con la orden en borrador o planeada.",
    ),
    "ord_outbox_one_pending": (
        "outbox_pending_exists",
        "La orden ya tiene un mensaje pendiente de integración.",
    ),
    "ord_seq_one_active_plant": (
        "sequence_conflict",
        "La planta ya tiene otra secuencia activa. Reintenta.",
    ),
    "ord_seq_one_active_company": (
        "sequence_conflict",
        "La empresa ya tiene otra secuencia corporativa activa. Reintenta.",
    ),
    "ord_seq_immutable": (
        "sequence_immutable",
        "Una secuencia que ya emitió números no cambia; retírala y clónala.",
    ),
    "ord_seq_transition": ("invalid_transition", "La transición de la secuencia no es válida."),
    "ord_seq_prefix_valid": (
        "invalid_prefix",
        "El prefijo usa mayúsculas, dígitos, guion o guion bajo (hasta 20).",
    ),
    "ord_route_plant_uniq": ("duplicate_route", "La planta ya tiene un destino de ejecución."),
    "ord_route_line_uniq": ("duplicate_route", "La línea ya tiene un destino de ejecución."),
    "ord_order_sequence_plant": (
        "invalid_reference",
        "La secuencia de otra planta no numera esta orden.",
    ),
    # Sprint 07: disparador de la ejecución sobre los destinos.
    "exe_route_active_run": (
        "active_run",
        "La línea tiene una ejecución abierta; el destino de ejecución no cambia.",
    ),
}


class OrdersDenied(PermissionDenied):
    """403 con los datos que se auditan como ``orders.denied``."""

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


def _require(access: OrdersAccess, perm: str, obj: Any, op: str) -> None:
    if not access.can(perm, (obj.plant_id, obj.company_id)):
        raise OrdersDenied(getattr(obj, "entity_type", ""), op, obj)


def _locked[T: Model](obj: T) -> T:
    current = type(obj)._default_manager.select_for_update(of=("self",)).filter(pk=obj.pk).first()
    if current is None:
        raise NotFound()
    return current  # type: ignore[return-value]


def _state(order: ProductionOrder, allowed: tuple[str, ...], message: str) -> None:
    if order.status not in allowed:
        raise Conflict(message, code="invalid_transition")


def _history(
    request: HttpRequest | None,
    order: ProductionOrder,
    action: str,
    from_status: str,
    reason: str = "",
    **details: Any,
) -> None:
    OrderStatusHistory.objects.create(
        company_id=order.company_id,
        order=order,
        action=action,
        from_status=from_status,
        to_status=order.status,
        actor=getattr(request, "user", None) if request else None,
        reason=reason,
        details=json.loads(json.dumps(details, default=str)),
        correlation_id=get_correlation_id(request) if request else "",
    )


def fixed(value: Decimal | None) -> str | None:
    return None if value is None else f"{q(value):f}"


# --- Reglas comunes -----------------------------------------------------------------------------


def check_uom(unit: UnitOfMeasure, base: UnitOfMeasure, field: str = "uom") -> None:
    if not unit.is_active or unit.dimension_id != base.dimension_id:
        raise Conflict(
            "La unidad no es compatible con la unidad base del producto.",
            code="uom_not_convertible",
            fields={field: ["La unidad no es convertible a la unidad base."]},
        )


def check_line(line: ProductionLine | None, plant: Plant) -> None:
    if line is not None and (line.plant_id != plant.pk or not line.is_active):
        raise Conflict(
            "La línea no pertenece a la planta o está inactiva.",
            code="line_not_in_plant",
            fields={"line": ["La línea no pertenece a la planta o está inactiva."]},
        )


def recipe_effective_on(version: RecipeVersion, day: date) -> bool:
    return version.effective_from <= day and (
        version.effective_to is None or day <= version.effective_to
    )


def check_recipe(order: ProductionOrder, version: RecipeVersion, *, release: bool = False) -> None:
    if version.company_id != order.company_id or version.recipe.product_id != order.product_id:
        raise Conflict(
            "La versión de receta no es del producto de la orden.",
            code="recipe_product_mismatch",
            fields={"recipe_version": ["La versión no es de la receta del producto."]},
        )
    if version.status != VersionStatus.APPROVED or not version.recipe.is_active:
        raise Conflict(
            "Solo se enlaza una versión aprobada de una receta activa.",
            code="recipe_not_approved",
            fields={"recipe_version": ["La versión no está aprobada."]},
        )
    if release:
        day = (order.planned_start or timezone.now()).date()
        if not recipe_effective_on(version, day):
            raise Conflict(
                "La versión de receta no está vigente en la fecha de inicio planeada.",
                code="recipe_not_effective",
                fields={"recipe_version": ["Fuera de vigencia en el inicio planeado."]},
            )


# --- Requerimientos y desviación ------------------------------------------------------------------


@dataclass
class RequirementRow:
    material: Material
    quantity: Decimal
    uom: UnitOfMeasure
    position: str = ""
    external_code: str = ""
    external_description: str = ""
    source_row: int | None = None
    planned_lot: str = ""
    phase: str = ""
    location_id: UUID | None = None


def scaled_rows(order: ProductionOrder, version: RecipeVersion) -> list[RequirementRow]:
    components = list(
        RecipeComponent.objects.filter(version=version)
        .select_related("material", "uom")
        .order_by("line_no")
    )
    try:
        result = scale(version, components, order.planned_quantity, order.uom)
    except ScaleError as error:
        raise Conflict(error.message, code=error.code) from None
    return [
        RequirementRow(line.component.material, line.quantity, line.component.uom)
        for line in result.lines
        if line.quantity > 0
    ]


def replace_requirements(order: ProductionOrder, rows: list[RequirementRow], source: str) -> None:
    if len(rows) > MAX_REQUIREMENTS:
        raise Conflict(
            f"Una orden admite hasta {MAX_REQUIREMENTS} requerimientos.", code="too_many"
        )
    OrderRequirement.objects.filter(order=order).delete()
    OrderRequirement.objects.bulk_create(
        OrderRequirement(
            company_id=order.company_id,
            order=order,
            line_no=index,
            position=row.position,
            material=row.material,
            external_code=row.external_code[:100],
            external_description=row.external_description[:200],
            quantity=q(row.quantity),
            uom=row.uom,
            source=source,
            source_row=row.source_row,
            planned_lot=row.planned_lot[:60],
            phase=row.phase[:40],
            location_id=row.location_id,
        )
        for index, row in enumerate(rows, start=1)
    )


def _per_material(rows: list[tuple[Material, Decimal, UnitOfMeasure]]) -> dict[UUID, Decimal]:
    totals: dict[UUID, Decimal] = {}
    for material, quantity, unit in rows:
        base = to_unit(quantity, unit, material.base_uom)
        totals[material.pk] = q(totals.get(material.pk, Decimal(0)) + base)
    return totals


def compute_deviation(order: ProductionOrder) -> list[dict[str, Any]]:
    """Diferencias por material (en su unidad base) entre lo importado y la receta escalada."""
    if order.recipe_version_id is None:
        return []
    received = [
        (r.material, r.quantity, r.uom)
        for r in order.requirements.select_related("material__base_uom", "uom")
    ]
    expected_rows = scaled_rows(order, order.recipe_version)
    expected = _per_material([(r.material, r.quantity, r.uom) for r in expected_rows])
    got = _per_material(received)
    materials = {m.pk: m for m, _, _ in received} | {
        r.material.pk: r.material for r in expected_rows
    }
    summary = []
    for material_id in sorted(materials, key=lambda pk: materials[pk].code):
        want = expected.get(material_id, Decimal(0))
        have = got.get(material_id, Decimal(0))
        if want != have:
            material = materials[material_id]
            summary.append(
                {
                    "material": str(material_id),
                    "material_code": material.code,
                    "expected": decimal_text(want),
                    "received": decimal_text(have),
                    "difference": decimal_text(have - want),
                    "uom": material.base_uom.code,
                }
            )
    return summary


def refresh_content(order: ProductionOrder) -> None:
    """Recalcula requerimientos (manual) o la desviación (importada) tras enlazar la receta."""
    if order.origin == Origin.MANUAL and order.parent_id is None:
        if order.recipe_version_id is None:
            replace_requirements(order, [], RequirementSource.RECIPE)
        else:
            replace_requirements(
                order, scaled_rows(order, order.recipe_version), RequirementSource.RECIPE
            )
        order.deviation_status = DeviationStatus.NONE
        order.deviation_summary = []
        return
    if order.origin in ERP_ORIGINS and order.parent_id is None:
        summary = compute_deviation(order)
        order.deviation_summary = summary
        order.deviation_status = DeviationStatus.PENDING if summary else DeviationStatus.NONE
        order.deviation_reason = ""
        order.deviation_accepted_by = None
        order.deviation_accepted_at = None


# --- Creación y edición ------------------------------------------------------------------------------


@dataclass
class OrderInput:
    plant: Plant
    product: Product
    planned_quantity: Decimal
    uom: UnitOfMeasure
    recipe_version: RecipeVersion | None = None
    line: ProductionLine | None = None
    priority: int = 5
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    notes: str = ""


def _check_product(product: Product, plant: Plant) -> None:
    if product.company_id != plant.company_id or not product.is_active:
        raise Conflict(
            "El producto no está activo en la empresa de la planta.",
            code="inactive_product",
            fields={"product": ["Producto inactivo."]},
        )


def create_manual(request: HttpRequest, access: OrdersAccess, data: OrderInput) -> ProductionOrder:
    plant = data.plant
    if not access.can(perms.CREATE, plant):
        raise OrdersDenied(
            "production_order", "create", company_id=plant.company_id, plant_id=plant.pk
        )
    if not plant.is_active:
        raise Conflict("La planta está inactiva.", code="inactive_plant")
    _check_product(data.product, plant)
    check_uom(data.uom, data.product.base_uom)
    check_line(data.line, plant)
    with transaction.atomic():
        order_no, sequence = numbering.issue_number(plant)
        order = ProductionOrder(
            company_id=plant.company_id,
            plant=plant,
            order_no=order_no,
            origin=Origin.MANUAL,
            sequence=sequence,
            product=data.product,
            planned_quantity=data.planned_quantity,
            uom=data.uom,
            line=data.line,
            priority=data.priority,
            planned_start=data.planned_start,
            planned_end=data.planned_end,
            notes=data.notes,
            created_by=request.user,
            updated_by=request.user,
        )
        if data.recipe_version is not None:
            check_recipe(order, data.recipe_version)
            order.recipe_version = data.recipe_version
        _save(order)
        refresh_content(order)
        _save(order)
        _history(request, order, "created", "", sequence=sequence.prefix)
        audit(request, Action.ORDER_CREATED, order, before={})
    return order


MANUAL_FIELDS = (
    "product",
    "recipe_version",
    "planned_quantity",
    "uom",
    "line",
    "priority",
    "planned_start",
    "planned_end",
    "notes",
)
# Una orden importada conserva producto, cantidad y unidad del ERP.
IMPORTED_FIELDS = ("recipe_version", "line", "priority", "planned_start", "planned_end", "notes")
CONTENT_FIELDS = {"product", "recipe_version", "planned_quantity", "uom"}


def update_order(
    request: HttpRequest, access: OrdersAccess, order: ProductionOrder, changes: dict[str, Any]
) -> ProductionOrder:
    _require(access, perms.EDIT, order, "update")
    with transaction.atomic():
        order = _locked(order)
        _state(order, EDITABLE, "Solo se edita una orden en borrador o planeada.")
        allowed = MANUAL_FIELDS if order.origin == Origin.MANUAL else IMPORTED_FIELDS
        locked = sorted(set(changes) - set(allowed))
        if locked:
            raise Conflict(
                "Una orden importada conserva producto, cantidad y unidad del ERP.",
                code="immutable_field",
                fields={name: ["No se modifica en esta orden."] for name in locked},
            )
        if order.parent_id is not None and set(changes) & CONTENT_FIELDS:
            raise Conflict(
                "Una orden hija de una división conserva producto, receta y cantidad.",
                code="immutable_field",
            )
        before = snapshot(order)
        for name, value in changes.items():
            setattr(order, name, value)
        plant = order.plant
        _check_product(order.product, plant)
        check_uom(order.uom, order.product.base_uom)
        check_line(order.line, plant)
        if order.recipe_version_id is not None and {"recipe_version", "product"} & set(changes):
            check_recipe(order, order.recipe_version)  # type: ignore[arg-type]
        if order.status == OrderStatus.PLANNED and (
            order.planned_start is None or order.planned_end is None
        ):
            raise Conflict(
                "Una orden planeada conserva sus fechas.",
                code="dates_required",
                fields={"planned_start": ["Obligatorio en una orden planeada."]},
            )
        order.updated_by = request.user  # type: ignore[assignment]
        if set(changes) & CONTENT_FIELDS:
            refresh_content(order)
        _save(order)
        event = audit(request, Action.ORDER_UPDATED, order, before=before)
        if event is not None:
            _history(request, order, "updated", order.status, fields=sorted(changes))
    return order


# --- Transiciones ---------------------------------------------------------------------------------


def readiness(order: ProductionOrder, *, release: bool) -> dict[str, list[str]]:
    """Qué le falta a la orden para planearse (o liberarse)."""
    missing: dict[str, list[str]] = {}
    if order.planned_start is None:
        missing["planned_start"] = ["Completa el inicio planeado."]
    if order.planned_end is None:
        missing["planned_end"] = ["Completa el fin planeado."]
    if not order.product.is_active:
        missing["product"] = ["El producto está inactivo."]
    if release:
        if order.line_id is None:
            missing["line"] = ["Asigna una línea antes de liberar."]
        if order.recipe_version_id is None:
            missing["recipe_version"] = ["Enlaza una versión aprobada y vigente de la receta."]
        if order.deviation_status == DeviationStatus.PENDING:
            missing["deviation"] = ["Resuelve la desviación contra la receta con un motivo."]
        if not order.requirements.exists():
            missing["requirements"] = ["La orden no tiene requerimientos de materiales."]
    return missing


def plan(request: HttpRequest, access: OrdersAccess, order: ProductionOrder) -> ProductionOrder:
    """Valida el borrador y lo pasa a planeada."""
    _require(access, perms.EDIT, order, "validate")
    with transaction.atomic():
        order = _locked(order)
        _state(order, (OrderStatus.DRAFT,), "Solo se valida una orden en borrador.")
        missing = readiness(order, release=False)
        if missing:
            raise Conflict(
                "La orden no está lista para planearse.", code="order_not_ready", fields=missing
            )
        before = snapshot(order)
        order.status = OrderStatus.PLANNED
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(request, order, "validated", OrderStatus.DRAFT)
        audit(request, Action.ORDER_PLANNED, order, before=before)
    return order


def accept_deviation(
    request: HttpRequest, access: OrdersAccess, order: ProductionOrder, reason: str
) -> ProductionOrder:
    _require(access, perms.RELEASE, order, "accept_deviation")
    with transaction.atomic():
        order = _locked(order)
        _state(order, EDITABLE, "La desviación se resuelve con la orden en borrador o planeada.")
        if order.deviation_status != DeviationStatus.PENDING:
            raise Conflict("La orden no tiene una desviación pendiente.", code="no_deviation")
        before = snapshot(order)
        order.deviation_status = DeviationStatus.ACCEPTED
        order.deviation_reason = reason
        order.deviation_accepted_by = request.user  # type: ignore[assignment]
        order.deviation_accepted_at = timezone.now()
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(request, order, "deviation_accepted", order.status, reason)
        audit(
            request,
            Action.ORDER_DEVIATION_ACCEPTED,
            order,
            before=before,
            reason=reason,
            differences=len(order.deviation_summary),
        )
    return order


def route_for(order: ProductionOrder) -> ExecutionRoute | None:
    if order.line_id is not None:
        found = ExecutionRoute.objects.filter(line_id=order.line_id).first()
        if found is not None:
            return found
    return ExecutionRoute.objects.filter(plant_id=order.plant_id, line__isnull=True).first()


def canonical_message(
    order: ProductionOrder, message_id: UUID, correlation_id: str
) -> dict[str, Any]:
    """Contrato canónico de ejecución v1.0 (no depende del formato del ERP)."""
    version = order.recipe_version
    assert version is not None
    requirements = order.requirements.select_related("material", "uom").order_by("line_no")
    return {
        "contract_version": CONTRACT_VERSION,
        "message_id": str(message_id),
        "correlation_id": correlation_id,
        "company": {"id": str(order.company_id), "code": order.company.code},
        "plant": {"id": str(order.plant_id), "code": order.plant.code},
        "line": {"id": str(order.line_id), "code": order.line.code} if order.line else None,
        "order": {
            "id": str(order.pk),
            "order_no": order.order_no,
            "external_no": order.external_no or None,
            "source_system": order.source_system or None,
            "priority": order.priority,
            "planned_start": order.planned_start.isoformat() if order.planned_start else None,
            "planned_end": order.planned_end.isoformat() if order.planned_end else None,
        },
        "product": {"id": str(order.product_id), "code": order.product.code},
        "quantity": {"value": fixed(order.planned_quantity), "uom": order.uom.code},
        "recipe": {
            "version_id": str(version.pk),
            "recipe_code": version.recipe.code,
            "version_no": version.version_no,
            "content_hash": version.content_hash,
        },
        "components": [
            {
                "line_no": r.line_no,
                "position": r.position or None,
                "material": {"id": str(r.material_id), "code": r.material.code},
                "quantity": {"value": fixed(r.quantity), "uom": r.uom.code},
            }
            for r in requirements
        ],
    }


def payload_hash(payload: dict[str, Any]) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def release(request: HttpRequest, access: OrdersAccess, order: ProductionOrder) -> ProductionOrder:
    _require(access, perms.RELEASE, order, "release")
    with transaction.atomic():
        order = _locked(order)
        _state(order, (OrderStatus.PLANNED,), "Solo se libera una orden planeada.")
        missing = readiness(order, release=True)
        if missing:
            raise Conflict(
                "La orden no está lista para liberarse.", code="order_not_ready", fields=missing
            )
        version = RecipeVersion.objects.select_related("recipe").get(pk=order.recipe_version_id)
        check_recipe(order, version, release=True)
        blocking = [c for c in order_conflicts(order) if c["blocking"]]
        if blocking:
            raise Conflict(
                "La orden incumple una restricción de planeación que bloquea la liberación.",
                code="planning_conflict",
                fields={"planning": [c["message"] for c in blocking]},
            )
        from apps.inventory.services import component_location_issues

        warnings, blocks = component_location_issues(order)
        if warnings and blocks:
            raise Conflict(
                "Hay componentes sin ubicación de proceso en la línea y la planta lo exige.",
                code="component_without_location",
                fields={"inventory": [w["message"] for w in warnings]},
            )
        before = snapshot(order)
        order.status = OrderStatus.RELEASED
        order.released_by = request.user  # type: ignore[assignment]
        order.released_at = timezone.now()
        order.status_reason = ""
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        route = route_for(order)
        message: ExecutionOutbox | None = None
        if route is not None:
            message_id = uuid.uuid4()
            correlation = get_correlation_id(request)
            payload = canonical_message(order, message_id, correlation)
            message = ExecutionOutbox(
                company_id=order.company_id,
                plant_id=order.plant_id,
                order=order,
                message_id=message_id,
                contract_version=CONTRACT_VERSION,
                target=route.target,
                payload=payload,
                payload_sha256=payload_hash(payload),
                correlation_id=correlation,
                created_by=request.user,
            )
            _save(message)
        _history(
            request,
            order,
            "released",
            OrderStatus.PLANNED,
            message_id=str(message.message_id) if message else None,
            target=route.target if route else None,
        )
        audit(
            request,
            Action.ORDER_RELEASED,
            order,
            before=before,
            message_id=str(message.message_id) if message else "",
            target=route.target if route else "",
            inventory_warnings=[w["material_code"] for w in warnings],
        )
    return order


def _cancel_outbox(request: HttpRequest, order: ProductionOrder, reason: str) -> int:
    pending = list(
        ExecutionOutbox.objects.select_for_update(of=("self",)).filter(
            order=order, status=OutboxStatus.PENDING
        )
    )
    for message in pending:
        message.status = OutboxStatus.CANCELLED
        message.cancelled_at = timezone.now()
        message.cancelled_by = request.user  # type: ignore[assignment]
        message.cancel_reason = reason
        _save(message)
    return len(pending)


def hold(
    request: HttpRequest, access: OrdersAccess, order: ProductionOrder, reason: str
) -> ProductionOrder:
    """Retiene una orden planeada o liberada. Si estaba liberada, su mensaje no transmitido se
    cancela: al reanudar vuelve a planeada y una nueva liberación crea otro mensaje."""
    _require(access, perms.HOLD, order, "hold")
    with transaction.atomic():
        order = _locked(order)
        _state(
            order,
            (OrderStatus.PLANNED, OrderStatus.RELEASED),
            "Solo se retiene una orden planeada o liberada.",
        )
        before = snapshot(order)
        previous = order.status
        cancelled = _cancel_outbox(request, order, reason)
        order.status = OrderStatus.HELD
        order.status_reason = reason
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(request, order, "held", previous, reason, outbox_cancelled=cancelled)
        audit(request, Action.ORDER_HELD, order, before=before, reason=reason)
    return order


def resume(
    request: HttpRequest, access: OrdersAccess, order: ProductionOrder, reason: str
) -> ProductionOrder:
    _require(access, perms.HOLD, order, "resume")
    with transaction.atomic():
        order = _locked(order)
        _state(order, (OrderStatus.HELD,), "Solo se reanuda una orden retenida.")
        before = snapshot(order)
        order.status = OrderStatus.PLANNED
        order.status_reason = ""
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(request, order, "resumed", OrderStatus.HELD, reason)
        audit(request, Action.ORDER_RESUMED, order, before=before, reason=reason)
    return order


def cancel(
    request: HttpRequest, access: OrdersAccess, order: ProductionOrder, reason: str
) -> ProductionOrder:
    _require(access, perms.CANCEL, order, "cancel")
    with transaction.atomic():
        order = _locked(order)
        _state(
            order,
            (OrderStatus.DRAFT, OrderStatus.PLANNED, OrderStatus.RELEASED, OrderStatus.HELD),
            "Una orden en proceso, terminada o cancelada no se cancela.",
        )
        before = snapshot(order)
        previous = order.status
        cancelled = _cancel_outbox(request, order, reason)
        order.status = OrderStatus.CANCELLED
        order.status_reason = reason
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(request, order, "cancelled", previous, reason, outbox_cancelled=cancelled)
        audit(request, Action.ORDER_CANCELLED, order, before=before, reason=reason)
    return order


SCHEDULE_FIELDS = ("planned_start", "planned_end", "line", "priority")


def reschedule(
    request: HttpRequest,
    access: OrdersAccess,
    order: ProductionOrder,
    changes: dict[str, Any],
    reason: str,
) -> ProductionOrder:
    _require(access, perms.RESCHEDULE, order, "reschedule")
    with transaction.atomic():
        order = _locked(order)
        _state(
            order,
            (OrderStatus.DRAFT, OrderStatus.PLANNED, OrderStatus.HELD),
            "Para reprogramar una orden liberada, primero retenla.",
        )
        before = snapshot(order)
        for name, value in changes.items():
            setattr(order, name, value)
        check_line(order.line, order.plant)
        if order.status != OrderStatus.DRAFT and (
            order.planned_start is None or order.planned_end is None
        ):
            raise Conflict(
                "Una orden planeada conserva sus fechas.",
                code="dates_required",
                fields={"planned_start": ["Obligatorio."]},
            )
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        event = audit(request, Action.ORDER_RESCHEDULED, order, before=before, reason=reason)
        if event is not None:
            _history(
                request,
                order,
                "rescheduled",
                order.status,
                reason,
                changes=event.changes,
            )
    return order


# --- División -----------------------------------------------------------------------------------


@dataclass
class SplitPart:
    quantity: Decimal
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    line: ProductionLine | None = None


def split(
    request: HttpRequest,
    access: OrdersAccess,
    order: ProductionOrder,
    parts: list[SplitPart],
    reason: str,
) -> list[ProductionOrder]:
    """Pasa cantidad de la orden a órdenes hijas. La orden de origen conserva el resto (> 0).

    Cada requerimiento se reparte en proporción con 6 decimales; el resto queda en la orden de
    origen, de modo que la suma de origen e hijas es exactamente la original (por material).
    """
    _require(access, perms.SPLIT, order, "split")
    if not parts or len(parts) > MAX_SPLIT_CHILDREN:
        raise Conflict(f"Indica de 1 a {MAX_SPLIT_CHILDREN} órdenes hijas.", code="invalid_split")
    with transaction.atomic():
        order = _locked(order)
        _state(order, EDITABLE, "Solo se divide una orden en borrador o planeada.")
        pending = order.planned_quantity - order.produced_quantity
        total = sum((p.quantity for p in parts), Decimal(0))
        if any(p.quantity <= 0 for p in parts) or total >= pending:
            raise Conflict(
                "La suma de las hijas debe ser menor que la cantidad pendiente de la orden.",
                code="split_exceeds_pending",
                fields={"parts": [f"Pendiente: {fixed(pending)}; pedido: {fixed(total)}."]},
            )
        for part in parts:
            check_line(part.line, order.plant)
        before = snapshot(order)
        original = order.planned_quantity
        requirements = list(order.requirements.select_related("material", "uom"))
        children: list[ProductionOrder] = []
        taken: dict[int, Decimal] = {r.line_no: Decimal(0) for r in requirements}
        for part in parts:
            order_no, sequence = numbering.issue_number(order.plant)
            child = ProductionOrder(
                company_id=order.company_id,
                plant_id=order.plant_id,
                order_no=order_no,
                origin=order.origin,
                sequence=sequence,
                external_type=order.external_type,
                product_id=order.product_id,
                recipe_version_id=order.recipe_version_id,
                planned_quantity=part.quantity,
                uom_id=order.uom_id,
                line=part.line or order.line,
                priority=order.priority,
                planned_start=part.planned_start or order.planned_start,
                planned_end=part.planned_end or order.planned_end,
                parent=order,
                deviation_status=order.deviation_status,
                deviation_summary=order.deviation_summary,
                deviation_reason=order.deviation_reason,
                deviation_accepted_by_id=order.deviation_accepted_by_id,
                deviation_accepted_at=order.deviation_accepted_at,
                notes=f"División de {order.order_no}",
                created_by=request.user,
                updated_by=request.user,
            )
            _save(child)
            rows = []
            for req in requirements:
                share = q(req.quantity * part.quantity / original)
                taken[req.line_no] += share
                if share > 0:
                    rows.append(
                        RequirementRow(
                            req.material,
                            share,
                            req.uom,
                            req.position,
                            req.external_code,
                            req.external_description,
                            req.source_row,
                        )
                    )
            replace_requirements(child, rows, RequirementSource.SPLIT)
            OrderSplit.objects.create(
                company_id=order.company_id,
                parent=order,
                child=child,
                quantity=part.quantity,
                reason=reason,
                created_by=request.user,
            )
            _history(request, child, "created_by_split", "", reason, parent=order.order_no)
            audit(request, Action.ORDER_CREATED, child, before={}, parent=order.order_no)
            children.append(child)
        for req in requirements:
            remaining = req.quantity - taken[req.line_no]
            if remaining <= 0:
                raise Conflict(
                    "Un requerimiento de la orden quedaría en cero; ajusta las cantidades.",
                    code="split_rounding",
                )
            req.quantity = remaining
            req.save(update_fields=["quantity"])
        order.planned_quantity = original - total
        order.updated_by = request.user  # type: ignore[assignment]
        _save(order)
        _history(
            request,
            order,
            "split",
            order.status,
            reason,
            children=[c.order_no for c in children],
            original=fixed(original),
        )
        audit(
            request,
            Action.ORDER_SPLIT,
            order,
            before=before,
            reason=reason,
            children=[c.order_no for c in children],
        )
    return children


# --- Conflictos de planeación -------------------------------------------------------------------


def _overlap(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


SCHEDULED = (OrderStatus.PLANNED, OrderStatus.RELEASED, OrderStatus.IN_PROGRESS)


def order_conflicts(order: ProductionOrder) -> list[dict[str, Any]]:
    """Conflictos de una orden con su línea: solapes con otras órdenes y restricciones."""
    if order.line_id is None or order.planned_start is None or order.planned_end is None:
        return []
    found: list[dict[str, Any]] = []
    others = ProductionOrder.objects.filter(
        line_id=order.line_id,
        status__in=SCHEDULED,
        planned_start__lt=order.planned_end,
        planned_end__gt=order.planned_start,
    ).exclude(pk=order.pk)
    for other in others.order_by("planned_start")[:20]:
        found.append(
            {
                "kind": "overlap",
                "order": str(order.pk),
                "order_no": order.order_no,
                "other_order": str(other.pk),
                "other_order_no": other.order_no,
                "line": str(order.line_id),
                "blocking": False,
                "message": f"Se solapa con {other.order_no} en la misma línea.",
            }
        )
    constraints = PlanningConstraint.objects.filter(
        line_id=order.line_id,
        is_active=True,
        starts_at__lt=order.planned_end,
        ends_at__gt=order.planned_start,
    ).select_related("capacity_uom")
    hours = Decimal((order.planned_end - order.planned_start).total_seconds()) / Decimal(3600)
    for item in constraints:
        if item.kind == ConstraintKind.UNAVAILABLE:
            found.append(
                {
                    "kind": "unavailable",
                    "order": str(order.pk),
                    "order_no": order.order_no,
                    "constraint": str(item.pk),
                    "line": str(order.line_id),
                    "blocking": item.blocks_release,
                    "message": f"La línea no está disponible ({item.description or 'ventana'}).",
                }
            )
            continue
        unit = item.capacity_uom
        if unit is None or unit.dimension_id != order.uom.dimension_id or hours <= 0:
            continue
        rate = to_unit(order.planned_quantity, order.uom, unit) / hours
        if item.capacity_per_hour is not None and rate > item.capacity_per_hour:
            found.append(
                {
                    "kind": "capacity",
                    "order": str(order.pk),
                    "order_no": order.order_no,
                    "constraint": str(item.pk),
                    "line": str(order.line_id),
                    "blocking": item.blocks_release,
                    "message": (
                        f"Requiere {fixed(rate)} {unit.code}/h y la capacidad es "
                        f"{fixed(item.capacity_per_hour)} {unit.code}/h."
                    ),
                }
            )
    return found


# --- Secuencias ---------------------------------------------------------------------------------


def _require_sequences(access: OrdersAccess, company_id: UUID, op: str, obj: Any = None) -> None:
    if not access.can_company(perms.MANAGE_SEQUENCES, company_id):
        raise OrdersDenied("order_sequence", op, obj, company_id=company_id)


SEQUENCE_FIELDS = ("prefix", "padding", "next_value", "reset")


def create_sequence(
    request: HttpRequest,
    access: OrdersAccess,
    *,
    company_id: UUID,
    plant: Plant | None,
    data: dict[str, Any],
    cloned_from: OrderNumberSequence | None = None,
) -> OrderNumberSequence:
    _require_sequences(access, company_id, "create")
    sequence = OrderNumberSequence(
        company_id=company_id,
        plant=plant,
        scope=SequenceScope.PLANT if plant is not None else SequenceScope.COMPANY,
        prefix=data["prefix"],
        padding=data.get("padding", 5),
        next_value=data.get("next_value", 1),
        reset=data.get("reset", SequenceReset.NEVER),
        cloned_from=cloned_from,
        created_by=request.user,
        updated_by=request.user,
    )
    if sequence.reset == SequenceReset.YEARLY:
        sequence.period_year = numbering.current_year()
    with transaction.atomic():
        _save(sequence)
        audit(request, Action.SEQUENCE_CREATED, sequence, before={})
    return sequence


def update_sequence(
    request: HttpRequest,
    access: OrdersAccess,
    sequence: OrderNumberSequence,
    changes: dict[str, Any],
) -> OrderNumberSequence:
    """Solo un borrador se edita. Una activa o retirada se clona."""
    _require_sequences(access, sequence.company_id, "update", sequence)
    with transaction.atomic():
        sequence = _locked(sequence)
        if sequence.status != SequenceStatus.DRAFT:
            raise Conflict(
                "Solo se edita una secuencia en borrador. Retírala y clónala para cambiarla.",
                code="sequence_immutable",
            )
        before = snapshot(sequence)
        for name, value in changes.items():
            setattr(sequence, name, value)
        if sequence.reset == SequenceReset.YEARLY and sequence.period_year is None:
            sequence.period_year = numbering.current_year()
        if sequence.reset == SequenceReset.NEVER:
            sequence.period_year = None
        sequence.updated_by = request.user  # type: ignore[assignment]
        _save(sequence)
        audit(request, Action.SEQUENCE_UPDATED, sequence, before=before)
    return sequence


def _retire(
    request: HttpRequest, sequence: OrderNumberSequence, reason: str, replaced_by: Any = None
) -> None:
    before = snapshot(sequence)
    sequence.status = SequenceStatus.RETIRED
    sequence.retired_at = timezone.now()
    sequence.retired_by = request.user  # type: ignore[assignment]
    sequence.retire_reason = reason
    sequence.updated_by = request.user  # type: ignore[assignment]
    _save(sequence)
    audit(
        request,
        Action.SEQUENCE_RETIRED,
        sequence,
        before=before,
        reason=reason,
        replaced_by=str(replaced_by.pk) if replaced_by else "",
    )


def activate_sequence(
    request: HttpRequest, access: OrdersAccess, sequence: OrderNumberSequence, reason: str
) -> OrderNumberSequence:
    """Activa una secuencia en borrador y retira la que reemplaza, sin colisiones."""
    _require_sequences(access, sequence.company_id, "activate", sequence)
    with transaction.atomic():
        numbering.lock_company(sequence.company_id)
        list(
            OrderNumberSequence.objects.select_for_update(of=("self",))
            .filter(company_id=sequence.company_id, status=SequenceStatus.ACTIVE)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        sequence = _locked(sequence)
        if sequence.status != SequenceStatus.DRAFT:
            raise Conflict("Solo se activa una secuencia en borrador.", code="invalid_transition")
        if sequence.plant_id is not None and not sequence.plant.is_active:
            raise Conflict("La planta está inactiva.", code="inactive_plant")
        replaced = OrderNumberSequence.objects.filter(
            company_id=sequence.company_id,
            scope=sequence.scope,
            plant_id=sequence.plant_id,
            status=SequenceStatus.ACTIVE,
        ).first()
        # Plantas que pasan a usar esta secuencia (con la que reemplaza ya retirada).
        if sequence.scope == SequenceScope.PLANT:
            affected = [sequence.plant_id]
        else:
            affected = numbering.plants_using(sequence)
        numbering.ensure_no_collision(sequence, affected)
        if replaced is not None:
            _retire(request, replaced, reason, replaced_by=sequence)
        before = snapshot(sequence)
        sequence.status = SequenceStatus.ACTIVE
        sequence.activated_at = timezone.now()
        sequence.activated_by = request.user  # type: ignore[assignment]
        sequence.updated_by = request.user  # type: ignore[assignment]
        _save(sequence)
        audit(
            request,
            Action.SEQUENCE_ACTIVATED,
            sequence,
            before=before,
            reason=reason,
            replaces=str(replaced.pk) if replaced else "",
            plants=[str(p) for p in affected],
        )
    return sequence


def retire_sequence(
    request: HttpRequest, access: OrdersAccess, sequence: OrderNumberSequence, reason: str
) -> OrderNumberSequence:
    """Retira una secuencia activa. Si es de planta y la empresa tiene una corporativa activa,
    la planta pasa a usarla: se valida antes que no colisione."""
    _require_sequences(access, sequence.company_id, "retire", sequence)
    with transaction.atomic():
        numbering.lock_company(sequence.company_id)
        list(
            OrderNumberSequence.objects.select_for_update(of=("self",))
            .filter(company_id=sequence.company_id, status=SequenceStatus.ACTIVE)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        sequence = _locked(sequence)
        if sequence.status != SequenceStatus.ACTIVE:
            raise Conflict("Solo se retira una secuencia activa.", code="invalid_transition")
        if sequence.scope == SequenceScope.PLANT:
            fallback = OrderNumberSequence.objects.filter(
                company_id=sequence.company_id,
                scope=SequenceScope.COMPANY,
                status=SequenceStatus.ACTIVE,
            ).first()
            if fallback is not None:
                numbering.ensure_no_collision(fallback, [sequence.plant_id])
        _retire(request, sequence, reason)
    return sequence


def clone_sequence(
    request: HttpRequest,
    access: OrdersAccess,
    source: OrderNumberSequence,
    data: dict[str, Any],
    plant: Plant | None,
    scope_given: bool,
) -> OrderNumberSequence:
    """Nueva secuencia en borrador a partir de otra (por defecto con el mismo alcance)."""
    values = {name: getattr(source, name) for name in SEQUENCE_FIELDS}
    values.update(data)
    target_plant = plant if scope_given else source.plant
    return create_sequence(
        request,
        access,
        company_id=source.company_id,
        plant=target_plant,
        data=values,
        cloned_from=source,
    )


# --- Destinos de ejecución y restricciones de planeación -----------------------------------------


def _require_planning(access: OrdersAccess, plant: Plant, op: str, obj: Any = None) -> None:
    if not access.can(perms.MANAGE_PLANNING, plant):
        raise OrdersDenied(
            getattr(obj, "entity_type", "planning"),
            op,
            obj,
            company_id=plant.company_id,
            plant_id=plant.pk,
        )


def _check_active_runs(route: ExecutionRoute, old_line: UUID | None, *, adding: bool) -> None:
    """Sprint 07: con una ejecución abierta en la línea afectada, el destino no cambia
    (también lo impide PostgreSQL)."""
    from apps.execution.services import check_route_change

    lines = [route.line_id] if adding else [old_line, route.line_id]
    check_route_change(route.plant_id, *dict.fromkeys(lines))


def save_route(
    request: HttpRequest,
    access: OrdersAccess,
    route: ExecutionRoute,
    changes: dict[str, Any],
) -> ExecutionRoute:
    _require_planning(access, route.plant, "save", route)
    with transaction.atomic():
        before = snapshot(route) if route.pk and not route._state.adding else {}
        old_line = route.line_id if not route._state.adding else None
        for name, value in changes.items():
            setattr(route, name, value)
        check_line(route.line, route.plant)
        _check_active_runs(route, old_line, adding=route._state.adding)
        route.updated_by = request.user  # type: ignore[assignment]
        if route._state.adding:
            route.created_by = request.user  # type: ignore[assignment]
        _save(route)
        audit(request, Action.PLANNING_CHANGED, route, before=before)
    return route


def delete_route(request: HttpRequest, access: OrdersAccess, route: ExecutionRoute) -> None:
    _require_planning(access, route.plant, "delete", route)
    with transaction.atomic():
        _check_active_runs(route, route.line_id, adding=False)
        audit(request, Action.PLANNING_CHANGED, route, changes={"deleted": True})
        route.delete()


def save_constraint(
    request: HttpRequest,
    access: OrdersAccess,
    item: PlanningConstraint,
    changes: dict[str, Any],
) -> PlanningConstraint:
    _require_planning(access, item.plant, "save", item)
    with transaction.atomic():
        before = snapshot(item) if not item._state.adding else {}
        for name, value in changes.items():
            setattr(item, name, value)
        check_line(item.line, item.plant)
        if item.kind == ConstraintKind.UNAVAILABLE:
            item.capacity_per_hour = None
            item.capacity_uom = None
        elif item.capacity_per_hour is None or item.capacity_uom is None:
            raise Conflict(
                "Una restricción de capacidad necesita capacidad por hora y unidad.",
                code="capacity_required",
                fields={"capacity_per_hour": ["Obligatorio."]},
            )
        item.updated_by = request.user  # type: ignore[assignment]
        if item._state.adding:
            item.created_by = request.user  # type: ignore[assignment]
        _save(item)
        audit(request, Action.PLANNING_CHANGED, item, before=before)
    return item


# Para la importación (misma transacción y mismo formato de historial).
record_history = _history
