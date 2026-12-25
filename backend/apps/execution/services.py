"""Servicios de ejecución: autorización, reglas, bloqueo, eventos, historial y auditoría.

Cada acción bloquea primero la ejecución (y la orden cuando cambia su estado o su producido) y
comprueba el estado dentro de la misma transacción. PostgreSQL repite las reglas críticas; una
violación se traduce a 409 con un código estable.

Solo existe el modo ``manual_terminal``. Ninguna acción escribe en un PLC ni cambia la bandeja de
salida del Sprint 06.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Max, Model
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.audit.models import AuditEvent
from apps.catalog.models import UnitOfMeasure
from apps.common.errors import MESSAGES, Conflict
from apps.orders.models import (
    ExecutionRoute,
    OrderStatus,
    ProductionOrder,
)
from apps.organization.models import Plant, ProductionLine, Shift
from apps.recipes.scaling import q, to_unit
from apps.security.authz import Authorization

from . import access as perms
from .access import ExecutionAccess
from .audit import audit
from .events import emit
from .models import (
    OPEN_RUN,
    Batch,
    BatchNumberSequence,
    DeclarationKind,
    EventType,
    ExecutionPolicy,
    ExecutionReason,
    LineExecutionConfig,
    LineMode,
    OwnerMode,
    ProductionDeclaration,
    ProductionRun,
    ReasonCategory,
    RunOperatorAssignment,
    RunPause,
    RunStatus,
    SequenceReset,
)
from .shifts import ShiftSlot, current_slot, local_now, slot_for

Action = AuditEvent.Action
NOT_VISIBLE = "No existe o no tienes acceso."
ZERO = Decimal(0)
HUNDRED = Decimal(100)

CONSTRAINTS: dict[str, tuple[str, str]] = {
    "exe_run_one_open_line": ("line_busy", "La línea ya tiene una ejecución abierta."),
    "exe_run_one_open_order": ("order_run_open", "La orden ya tiene una ejecución abierta."),
    "exe_run_no_uniq": ("conflict", "Otra ejecución se creó al mismo tiempo. Reintenta."),
    "exe_run_transition": ("invalid_transition", "La transición de la ejecución no es válida."),
    "exe_run_immutable": ("run_closed", "La ejecución terminada o abortada no cambia."),
    "exe_run_snapshot": ("immutable_field", "El snapshot de inicio de la ejecución no cambia."),
    "exe_run_not_open": ("run_closed", "La ejecución no está abierta."),
    "exe_run_order_state": ("invalid_transition", "La orden no está en proceso."),
    "exe_run_line_mismatch": ("order_not_on_line", "La orden no es de esta línea."),
    "exe_pause_one_open": ("pause_open", "La ejecución ya tiene una pausa abierta."),
    "exe_batch_code_uniq": (
        "duplicate_batch_code",
        "Ya existe un lote con ese código en la planta.",
    ),
    "exe_batch_code_valid": (
        "invalid_batch_code",
        "El código de lote usa letras, dígitos, punto, guion o barra (hasta 60).",
    ),
    "exe_decl_cycle_range": ("invalid_cycle", "El bache está fuera de los baches planeados."),
    "exe_decl_correction": (
        "invalid_reference",
        "La corrección referencia una declaración de la misma ejecución.",
    ),
    "exe_run_totals_nonneg": (
        "negative_total",
        "La corrección dejaría negativo un acumulado de la ejecución.",
    ),
    "exe_op_one_active": ("operator_assigned", "El operador ya está asignado."),
    "exe_reason_code_uniq": ("duplicate_code", "Ya existe una causa con ese código."),
    "exe_reason_code_valid": (
        "invalid_code",
        "El código usa letras, dígitos, punto, guion o guion bajo (hasta 40).",
    ),
    "exe_route_active_run": ("active_run", "La línea tiene una ejecución abierta."),
    "exe_linecfg_equipment": (
        "invalid_reference",
        "El equipo principal debe ser de la misma línea.",
    ),
    "exe_seq_prefix_valid": (
        "invalid_prefix",
        "El prefijo usa mayúsculas, dígitos, guion o guion bajo (hasta 20).",
    ),
}


class ExecutionDenied(PermissionDenied):
    """403 con los datos que se auditan como ``execution.denied``."""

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


def _neutral(field_name: str) -> ValidationError:
    return ValidationError({field_name: [NOT_VISIBLE]})


# --- Configuración efectiva ------------------------------------------------------------------------


def owner_mode(line: ProductionLine) -> str:
    """Propietario de ejecución efectivo: el destino de la línea, si no el de su planta; sin
    destino activo, ``manual_terminal``."""
    route = ExecutionRoute.objects.filter(line_id=line.pk).first()
    if route is None:
        route = ExecutionRoute.objects.filter(plant_id=line.plant_id, line__isnull=True).first()
    return route.target if route is not None else OwnerMode.MANUAL_TERMINAL


def line_config(line: ProductionLine) -> LineExecutionConfig | None:
    return (
        LineExecutionConfig.objects.select_related("cycle_equipment__cycle_capacity_uom")
        .filter(line_id=line.pk)
        .first()
    )


def policy_for(company_id: UUID) -> ExecutionPolicy:
    found = ExecutionPolicy.objects.filter(company_id=company_id).first()
    return found if found is not None else ExecutionPolicy(company_id=company_id)


def open_run_in_route_scope(plant_id: UUID, line_id: UUID | None) -> bool:
    """¿Hay una ejecución abierta afectada por el destino de esta planta o línea?"""
    runs = ProductionRun.objects.filter(status__in=OPEN_RUN)
    if line_id is not None:
        return runs.filter(line_id=line_id).exists()
    own = ExecutionRoute.objects.filter(line__isnull=False).values("line_id")
    return runs.filter(plant_id=plant_id).exclude(line_id__in=own).exists()


def check_route_change(plant_id: UUID, *line_ids: UUID | None) -> None:
    """Bloqueo de la administración de destinos (Sprint 06) con una ejecución abierta."""
    for line_id in line_ids:
        if open_run_in_route_scope(plant_id, line_id):
            raise Conflict(
                "La línea tiene una ejecución abierta; el destino de ejecución no cambia.",
                code="active_run",
            )


# --- Punto de extensión al iniciar --------------------------------------------------------------


@dataclass(frozen=True)
class StartContext:
    order: ProductionOrder
    line: ProductionLine
    quantity: Decimal
    slot: ShiftSlot
    at: datetime


StartRestriction = Callable[[StartContext], dict[str, Any] | None]
START_RESTRICTIONS: list[StartRestriction] = []


def register_start_restriction(check: StartRestriction) -> None:
    """Agrega una restricción de inicio. Se evalúa dentro de la transacción de ``start-run`` y
    rechaza levantando ``Conflict``. Si devuelve un diccionario, se guarda en
    ``snapshot["start_checks"]`` y en el evento de inicio. El Sprint 09 registra aquí las reglas
    de secuencia."""
    if check not in START_RESTRICTIONS:
        START_RESTRICTIONS.append(check)


def unregister_start_restriction(check: StartRestriction) -> None:
    if check in START_RESTRICTIONS:
        START_RESTRICTIONS.remove(check)


# --- Apoyo ---------------------------------------------------------------------------------------


def _locked_run(run: ProductionRun) -> ProductionRun:
    current = (
        ProductionRun.objects.select_for_update(of=("self",))
        .select_related("plant", "line", "uom", "batch", "current_shift")
        .filter(pk=run.pk)
        .first()
    )
    if current is None:
        raise NotFound()
    return current


def _locked_order(order_id: UUID) -> ProductionOrder:
    order = ProductionOrder.objects.select_for_update(of=("self",)).filter(pk=order_id).first()
    if order is None:
        raise NotFound()
    return order


def _require(access: ExecutionAccess, perm: str, run: ProductionRun, op: str) -> None:
    if not access.can(perm, (run.plant_id, run.company_id)):
        raise ExecutionDenied(run.entity_type, op, run)


def _is_assigned(run: ProductionRun, user: Any) -> bool:
    return RunOperatorAssignment.objects.filter(
        run=run, user=user, assigned_to__isnull=True
    ).exists()


def _require_operator(access: ExecutionAccess, run: ProductionRun, user: Any, op: str) -> None:
    """Supervisor de la planta u operador con ``operate_line`` asignado a la ejecución."""
    plant = (run.plant_id, run.company_id)
    if access.can(perms.SUPERVISE, plant):
        return
    if access.can(perms.OPERATE, plant) and _is_assigned(run, user):
        return
    raise ExecutionDenied(run.entity_type, op, run)


def _require_open(run: ProductionRun) -> None:
    if run.status not in OPEN_RUN:
        raise Conflict("La ejecución ya terminó o fue abortada.", code="run_closed")


def _require_manual(run: ProductionRun) -> None:
    if owner_mode(run.line) != OwnerMode.MANUAL_TERMINAL:
        raise Conflict(
            "La línea tiene control externo; solo consulta.", code="execution_owned_externally"
        )


def _require_no_handover(run: ProductionRun) -> None:
    if run.handover_pending:
        raise Conflict(
            "Hay un cambio de turno pendiente: confirma el relevo antes de continuar.",
            code="handover_required",
        )


def detect_shift_change(request: HttpRequest | None, run: ProductionRun) -> None:
    """Sin worker, el cambio de turno se detecta en la siguiente acción sobre la ejecución
    (bloqueada): registra el evento y deja el relevo pendiente. Un hueco sin turno no es cambio."""
    if run.handover_pending or run.status not in OPEN_RUN:
        return
    slot = current_slot(run.plant, timezone.now())
    if slot is None or slot.key == (str(run.current_shift_id), run.current_shift_date.isoformat()):
        return
    run.handover_pending = True
    ProductionRun.objects.filter(pk=run.pk).update(handover_pending=True)
    emit(
        request,
        run,
        EventType.SHIFT_CHANGED,
        from_shift=run.current_shift.code,
        from_date=run.current_shift_date,
        to_shift=slot.shift.code,
        to_date=slot.day,
    )


def handover_due(run: ProductionRun) -> bool:
    """Para consultas: relevo pendiente guardado o un turno vigente distinto (sin escribir)."""
    if run.handover_pending:
        return True
    if run.status not in OPEN_RUN:
        return False
    slot = current_slot(run.plant, timezone.now())
    return slot is not None and slot.key != (
        str(run.current_shift_id),
        run.current_shift_date.isoformat(),
    )


def _reason(company_id: UUID, reason: Any, category: str, field_name: str) -> ExecutionReason:
    if not isinstance(reason, ExecutionReason):
        found = ExecutionReason.objects.filter(pk=reason).first() if reason else None
    else:
        found = reason
    if (
        found is None
        or found.company_id != company_id
        or found.category != category
        or not found.is_active
    ):
        raise _neutral(field_name)
    return found


def _comment_for(reason: ExecutionReason, comment: str, field_name: str = "comment") -> str:
    comment = (comment or "").strip()
    if reason.requires_comment and not comment:
        raise ValidationError({field_name: ["La causa exige un comentario."]})
    return comment


def _to_order_unit(value: Decimal, unit: UnitOfMeasure, order_unit: UnitOfMeasure) -> Decimal:
    if not unit.is_active or unit.dimension_id != order_unit.dimension_id:
        raise Conflict(
            "La unidad no es compatible con la unidad de la orden.",
            code="uom_not_convertible",
            fields={"uom": ["No se convierte entre dimensiones."]},
        )
    return q(to_unit(value, unit, order_unit))


def _order_history(
    request: HttpRequest,
    order: ProductionOrder,
    action: str,
    from_status: str,
    reason: str = "",
    **details: Any,
) -> None:
    from apps.orders.services import record_history

    record_history(request, order, action, from_status, reason, **details)


def _over_limit(run: ProductionRun, company_id: UUID) -> Decimal:
    tolerance = Decimal(policy_for(company_id).overproduction_tolerance)
    return Decimal(run.assigned_quantity) * (HUNDRED + tolerance) / HUNDRED


def _close_operators(request: HttpRequest, run: ProductionRun, at: datetime, reason: str) -> None:
    RunOperatorAssignment.objects.filter(run=run, assigned_to__isnull=True).update(
        assigned_to=at, released_by=request.user, reason=reason
    )


def _check_operator_user(user: Any, run_or_plant: Any) -> None:
    plant = (
        (run_or_plant.plant_id, run_or_plant.company_id)
        if isinstance(run_or_plant, ProductionRun)
        else run_or_plant
    )
    if not getattr(user, "is_active", False):
        raise _neutral("operators")
    authz = Authorization.for_user(user)
    if not (
        authz.has_perm(perms.OPERATE, plant=plant) or authz.has_perm(perms.SUPERVISE, plant=plant)
    ):
        raise _neutral("operators")


def users_by_id(ids: list[UUID]) -> list[Any]:
    model = get_user_model()
    found = {str(u.public_id): u for u in model.objects.filter(public_id__in=ids)}
    missing = [str(pk) for pk in ids if str(pk) not in found]
    if missing:
        raise _neutral("operators")
    return [found[str(pk)] for pk in ids]


# --- Numeración de lotes ----------------------------------------------------------------------------


def issue_batch_code(plant: Plant, day: date) -> str:
    """Siguiente código de lote de la planta, bajo bloqueo de su secuencia (la crea con
    ``LOT-`` y relleno 5 la primera vez)."""
    sequence = BatchNumberSequence.objects.select_for_update().filter(plant=plant).first()
    if sequence is None:
        try:
            with transaction.atomic():
                BatchNumberSequence.objects.create(company_id=plant.company_id, plant=plant)
        except IntegrityError:
            pass
        sequence = BatchNumberSequence.objects.select_for_update().get(plant=plant)
    if sequence.reset == SequenceReset.YEARLY and sequence.period_year != day.year:
        sequence.period_year = day.year
        sequence.next_value = 1
    value = sequence.next_value
    code = sequence.format(value, day.year)
    sequence.next_value = value + 1
    sequence.issued_count += 1
    sequence.save(update_fields=["period_year", "next_value", "issued_count", "updated_at"])
    return code


# --- Inicio ------------------------------------------------------------------------------------


@dataclass
class StartInput:
    quantity: Decimal | None = None
    uom: UnitOfMeasure | None = None
    shift: Shift | None = None
    shift_reason: str = ""
    batch_code: str = ""
    device_time: datetime | None = None
    operators: list[Any] = field(default_factory=list)


def _start_slot(
    access: ExecutionAccess, plant: Plant, data: StartInput, now: datetime
) -> ShiftSlot:
    if data.shift is not None:
        if not access.can(perms.SUPERVISE, plant):
            raise ExecutionDenied(
                "production_run", "select_shift", plant_id=plant.pk, company_id=plant.company_id
            )
        if data.shift.plant_id != plant.pk or not data.shift.is_active:
            raise _neutral("shift")
        if not data.shift_reason.strip():
            raise ValidationError({"shift_reason": ["Indica el motivo del turno elegido."]})
        return slot_for(plant, data.shift, now)
    slot = current_slot(plant, now)
    if slot is None:
        raise Conflict(
            "No hay un turno vigente en la planta. Un supervisor puede elegir uno con motivo.",
            code="no_active_shift",
        )
    return slot


def expected_cycles(line: ProductionLine, quantity: Decimal, uom: Any) -> int | None:
    """Baches que calcularía InduGestor para ``quantity`` en ``line`` (``None`` si la línea es
    continua o no hay capacidad convertible). Lo usa la vista previa de importación (Sprint 08)."""
    config = line_config(line)
    if config is None or config.mode == LineMode.CONTINUOUS:
        return None
    equipment = config.cycle_equipment
    if (
        equipment is None
        or equipment.cycle_capacity is None
        or equipment.cycle_capacity_uom is None
    ):
        return None
    unit = equipment.cycle_capacity_uom
    if unit.dimension_id != uom.dimension_id:
        return None
    capacity = q(to_unit(equipment.cycle_capacity, unit, uom))
    return math.ceil(quantity / capacity) if capacity > 0 else None


def _cycles(
    line: ProductionLine, order: ProductionOrder, quantity: Decimal
) -> tuple[str, Decimal | None, int | None, dict[str, Any]]:
    config = line_config(line)
    if config is None or config.mode == LineMode.CONTINUOUS:
        return LineMode.CONTINUOUS, None, None, {"mode": LineMode.CONTINUOUS}
    equipment = config.cycle_equipment
    if (
        equipment is None
        or equipment.cycle_capacity is None
        or equipment.cycle_capacity_uom is None
    ):
        raise Conflict(
            "El equipo principal de la línea no tiene capacidad por ciclo.",
            code="cycle_capacity_missing",
        )
    unit = equipment.cycle_capacity_uom
    if unit.dimension_id != order.uom.dimension_id:
        raise Conflict(
            "La capacidad por ciclo no se convierte a la unidad de la orden.",
            code="cycle_capacity_incompatible_uom",
        )
    capacity = q(to_unit(equipment.cycle_capacity, unit, order.uom))
    if capacity <= 0:
        raise Conflict(
            "El equipo principal de la línea no tiene capacidad por ciclo.",
            code="cycle_capacity_missing",
        )
    planned = math.ceil(quantity / capacity)
    detail = {
        "mode": LineMode.CYCLES,
        "equipment": {"id": str(equipment.pk), "code": equipment.code},
        "capacity": {"value": fixed(equipment.cycle_capacity), "uom": unit.code},
        "capacity_in_order_uom": fixed(capacity),
        "planned_cycles": planned,
    }
    return LineMode.CYCLES, capacity, planned, detail


def _snapshot(
    order: ProductionOrder,
    line: ProductionLine,
    slot: ShiftSlot,
    quantity: Decimal,
    cycles: dict[str, Any],
    operators: list[Any],
) -> dict[str, Any]:
    version = order.recipe_version
    assert version is not None
    plant = order.plant
    return {
        "schema_version": 1,
        "company": {"id": str(order.company_id), "code": order.company.code},
        "plant": {"id": str(plant.pk), "code": plant.code, "timezone": plant.timezone},
        "area": {"id": str(line.area_id), "code": line.area.code},
        "line": {"id": str(line.pk), "code": line.code, "name": line.name},
        "order": {
            "id": str(order.pk),
            "order_no": order.order_no,
            "external_no": order.external_no or None,
            "source_system": order.source_system or None,
            "planned_quantity": fixed(order.planned_quantity),
            "erp_planned_cycles": order.erp_planned_cycles,
        },
        "product": {
            "id": str(order.product_id),
            "code": order.product.code,
            "name": order.product.name,
        },
        "quantity": {"value": fixed(quantity), "uom": order.uom.code},
        "recipe": {
            "version_id": str(version.pk),
            "recipe_code": version.recipe.code,
            "version_no": version.version_no,
            "content_hash": version.content_hash,
        },
        "requirements": [
            {
                "line_no": r.line_no,
                "material": {
                    "id": str(r.material_id),
                    "code": r.material.code,
                    "name": r.material.name,
                },
                "quantity": fixed(r.quantity),
                "uom": r.uom.code,
                "position": r.position or None,
                "planned_lot": r.planned_lot or None,
                "phase": r.phase or None,
                "location": (
                    {"id": str(r.location_id), "code": r.location.code} if r.location_id else None
                ),
            }
            for r in order.requirements.select_related("material", "uom", "location").order_by(
                "line_no"
            )
        ],
        "shift": {
            "id": str(slot.shift.pk),
            "code": slot.shift.code,
            "name": slot.shift.name,
            "date": slot.day.isoformat(),
        },
        "owner_mode": OwnerMode.MANUAL_TERMINAL,
        "cycles": cycles,
        "operators": [{"id": str(u.public_id), "username": u.get_username()} for u in operators],
    }


def start_run(
    request: HttpRequest,
    access: ExecutionAccess,
    order: ProductionOrder,
    line: ProductionLine,
    data: StartInput,
) -> ProductionRun:
    plant = line.plant
    plant_ref = (plant.pk, plant.company_id)
    if not (access.can(perms.OPERATE, plant_ref) or access.can(perms.SUPERVISE, plant_ref)):
        raise ExecutionDenied(
            "production_run", "start", company_id=plant.company_id, plant_id=plant.pk
        )
    with transaction.atomic():
        ProductionLine.objects.select_for_update().filter(pk=line.pk).first()
        order = _locked_order(order.pk)
        order = ProductionOrder.objects.select_related(
            "company", "plant", "product", "uom__dimension", "recipe_version__recipe"
        ).get(pk=order.pk)
        if order.line_id != line.pk:
            raise Conflict("La orden no está programada en esta línea.", code="order_not_on_line")
        if owner_mode(line) != OwnerMode.MANUAL_TERMINAL:
            raise Conflict(
                "La línea tiene control externo; solo consulta.", code="execution_owned_externally"
            )
        open_runs = ProductionRun.objects.select_for_update().filter(status__in=OPEN_RUN)
        if open_runs.filter(line_id=line.pk).exists():
            raise Conflict("La línea ya tiene una ejecución abierta.", code="line_busy")
        if open_runs.filter(order_id=order.pk).exists():
            raise Conflict("La orden ya tiene una ejecución abierta.", code="order_run_open")
        if order.status not in (OrderStatus.RELEASED, OrderStatus.IN_PROGRESS):
            raise Conflict(
                "Solo se inicia una orden liberada o en proceso.", code="order_not_startable"
            )
        pending = order.planned_quantity - order.produced_quantity
        if pending <= 0:
            raise Conflict("La orden no tiene cantidad pendiente.", code="nothing_pending")
        quantity = pending
        if data.quantity is not None:
            quantity = _to_order_unit(data.quantity, data.uom or order.uom, order.uom)
            if quantity <= 0:
                raise ValidationError({"quantity": ["La cantidad debe ser positiva."]})
            if quantity > pending:
                raise Conflict(
                    "La cantidad supera el pendiente de la orden.",
                    code="quantity_exceeds_pending",
                    fields={"quantity": [f"Pendiente: {fixed(pending)} {order.uom.code}."]},
                )
        now = timezone.now()
        slot = _start_slot(access, plant, data, now)
        line_mode, capacity, planned_cycles, cycles = _cycles(line, order, quantity)
        context = StartContext(order=order, line=line, quantity=quantity, slot=slot, at=now)
        start_checks: dict[str, Any] = {}
        for check in START_RESTRICTIONS:
            start_checks.update(check(context) or {})
        operators = [request.user]
        for user in data.operators:
            _check_operator_user(user, plant_ref)
            if user.pk not in {u.pk for u in operators}:
                operators.append(user)
        policy = policy_for(order.company_id)
        local_day = local_now(plant, now).date()
        if data.batch_code:
            if not policy.allow_external_batch_code:
                raise Conflict(
                    "La política de la empresa no admite códigos de lote externos.",
                    code="external_batch_code_not_allowed",
                )
            code, external = data.batch_code, True
        elif order.erp_batch_code and not ProductionRun.objects.filter(order=order).exists():
            # Sprint 08: el lote que asignó el ERP identifica la primera ejecución de la orden.
            code, external = order.erp_batch_code, True
        else:
            code, external = issue_batch_code(plant, local_day), False
        version = order.recipe_version
        assert version is not None
        batch = _create(
            Batch,
            company_id=order.company_id,
            plant=plant,
            code=code,
            external_code=external,
            product_id=order.product_id,
            recipe_version=version,
            recipe_hash=version.content_hash,
            manufacturing_date=local_day,
            created_by=request.user,
        )
        previous = order.status
        if order.status == OrderStatus.RELEASED:
            order.status = OrderStatus.IN_PROGRESS
            order.status_reason = ""
            order.updated_by = request.user  # type: ignore[assignment]
            order.save(update_fields=["status", "status_reason", "updated_by", "updated_at"])
        run_no = (
            ProductionRun.objects.filter(order=order).aggregate(m=Max("run_no"))["m"] or 0
        ) + 1
        run = _create(
            ProductionRun,
            company_id=order.company_id,
            plant=plant,
            area_id=line.area_id,
            line=line,
            order=order,
            batch=batch,
            run_no=run_no,
            line_mode=line_mode,
            cycle_capacity=capacity,
            planned_cycles=planned_cycles,
            product_id=order.product_id,
            recipe_version=version,
            assigned_quantity=quantity,
            uom=order.uom,
            shift=slot.shift,
            shift_date=slot.day,
            shift_explicit_reason=data.shift_reason.strip() if data.shift else "",
            timezone=plant.timezone,
            snapshot=_snapshot(order, line, slot, quantity, cycles, operators)
            | ({"start_checks": start_checks} if start_checks else {}),
            current_shift=slot.shift,
            current_shift_date=slot.day,
            started_at=now,
            started_by=request.user,
        )
        for user in operators:
            RunOperatorAssignment.objects.create(
                company_id=run.company_id,
                run=run,
                user=user,
                assigned_from=now,
                assigned_by=request.user,
            )
        emit(
            request,
            run,
            EventType.RUN_STARTED,
            device_time=data.device_time,
            order_no=order.order_no,
            batch_code=batch.code,
            assigned_quantity=fixed(quantity),
            uom=order.uom.code,
            shift=slot.shift.code,
            shift_date=slot.day,
            shift_explicit=data.shift is not None,
            line_mode=line_mode,
            planned_cycles=planned_cycles,
            operators=[str(u.public_id) for u in operators],
            **({"start_checks": start_checks} if start_checks else {}),
        )
        _order_history(
            request,
            order,
            "run_started",
            previous,
            run=str(run.pk),
            batch=batch.code,
        )
        audit(
            request,
            Action.RUN_STARTED,
            run,
            code=batch.code,
            order=order.order_no,
            quantity=fixed(quantity),
            shift=slot.shift.code,
            reason=run.shift_explicit_reason,
        )
    return run


# --- Pausa y reanudación -------------------------------------------------------------------------


def pause(
    request: HttpRequest,
    access: ExecutionAccess,
    run: ProductionRun,
    reason: Any,
    comment: str = "",
    device_time: datetime | None = None,
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        _require_open(run)
        _require_operator(access, run, request.user, "pause")
        _require_manual(run)
        detect_shift_change(request, run)
        if run.status != RunStatus.RUNNING:
            raise Conflict("La ejecución ya está en pausa.", code="pause_open")
        cause = _reason(run.company_id, reason, ReasonCategory.PAUSE, "reason")
        comment = _comment_for(cause, comment)
        now = timezone.now()
        _create(
            RunPause,
            company_id=run.company_id,
            run=run,
            reason=cause,
            comment=comment,
            started_at=now,
            started_by=request.user,
            handover_pending=run.handover_pending,
        )
        emit(
            request,
            run,
            EventType.RUN_PAUSED,
            device_time=device_time,
            reason=cause.code,
            comment=comment,
            handover_pending=run.handover_pending,
        )
        run.status = RunStatus.PAUSED
        _save(run)
        audit(
            request,
            Action.RUN_PAUSED,
            run,
            code=run.batch.code,
            cause=cause.code,
            handover_pending=run.handover_pending,
        )
    return run


def resume(
    request: HttpRequest,
    access: ExecutionAccess,
    run: ProductionRun,
    device_time: datetime | None = None,
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        _require_open(run)
        _require_operator(access, run, request.user, "resume")
        _require_manual(run)
        detect_shift_change(request, run)
        if run.status != RunStatus.PAUSED:
            raise Conflict("La ejecución no está en pausa.", code="invalid_transition")
        _require_no_handover(run)
        now = timezone.now()
        open_pause = RunPause.objects.select_for_update().get(run=run, ended_at__isnull=True)
        open_pause.ended_at = now
        open_pause.ended_by = request.user
        _save(open_pause)
        emit(
            request,
            run,
            EventType.RUN_RESUMED,
            device_time=device_time,
            pause_seconds=int((now - open_pause.started_at).total_seconds()),
        )
        run.status = RunStatus.RUNNING
        _save(run)
        audit(request, Action.RUN_RESUMED, run, code=run.batch.code)
    return run


# --- Declaraciones -------------------------------------------------------------------------------


@dataclass
class DeclarationInput:
    good: Decimal = ZERO
    rejected: Decimal = ZERO
    rework: Decimal = ZERO
    uom: UnitOfMeasure | None = None
    cycle_no: int | None = None
    comment: str = ""
    reject_reason: Any = None
    rework_reason: Any = None
    device_time: datetime | None = None


def _quantities(
    run: ProductionRun, data: DeclarationInput
) -> tuple[Decimal, Decimal, Decimal, UnitOfMeasure]:
    unit = data.uom or run.uom
    return (
        _to_order_unit(data.good, unit, run.uom),
        _to_order_unit(data.rejected, unit, run.uom),
        _to_order_unit(data.rework, unit, run.uom),
        unit,
    )


def _check_cycle(run: ProductionRun, cycle_no: int | None) -> None:
    if run.line_mode == LineMode.CYCLES:
        if cycle_no is None or not 1 <= cycle_no <= (run.planned_cycles or 0):
            raise ValidationError(
                {"cycle_no": [f"Indica un bache entre 1 y {run.planned_cycles}."]}
            )
    elif cycle_no is not None:
        raise ValidationError({"cycle_no": ["Una línea continua no declara baches."]})


def _apply_totals(
    request: HttpRequest, run: ProductionRun, good: Decimal, rejected: Decimal, rework: Decimal
) -> None:
    totals = (
        run.good_quantity + good,
        run.rejected_quantity + rejected,
        run.rework_quantity + rework,
    )
    if min(totals) < 0:
        raise Conflict(
            "La corrección dejaría negativo un acumulado de la ejecución.", code="negative_total"
        )
    if good > 0 and totals[0] > _over_limit(run, run.company_id):
        raise Conflict(
            "La cantidad buena supera lo asignado más la tolerancia de sobreproducción.",
            code="overproduction_exceeded",
        )
    run.good_quantity, run.rejected_quantity, run.rework_quantity = totals
    if good != 0:
        order = _locked_order(run.order_id)
        order.produced_quantity = order.produced_quantity + good
        order.updated_by = request.user  # type: ignore[assignment]
        order.save(update_fields=["produced_quantity", "updated_by", "updated_at"])


def declare(
    request: HttpRequest, access: ExecutionAccess, run: ProductionRun, data: DeclarationInput
) -> ProductionDeclaration:
    with transaction.atomic():
        run = _locked_run(run)
        _require_open(run)
        _require_operator(access, run, request.user, "declare")
        _require_manual(run)
        detect_shift_change(request, run)
        _require_no_handover(run)
        if run.status != RunStatus.RUNNING:
            raise Conflict("Reanuda la ejecución antes de declarar.", code="pause_open")
        good, rejected, rework, unit = _quantities(run, data)
        if min(good, rejected, rework) < 0 or max(good, rejected, rework) <= 0:
            raise ValidationError(
                {"non_field_errors": ["Declara cantidades ≥ 0 con al menos una positiva."]}
            )
        _check_cycle(run, data.cycle_no)
        reject_reason = (
            _reason(run.company_id, data.reject_reason, ReasonCategory.REJECT, "reject_reason")
            if data.reject_reason
            else None
        )
        rework_reason = (
            _reason(run.company_id, data.rework_reason, ReasonCategory.REWORK, "rework_reason")
            if data.rework_reason
            else None
        )
        _apply_totals(request, run, good, rejected, rework)
        declaration = _create(
            ProductionDeclaration,
            company_id=run.company_id,
            run=run,
            kind=DeclarationKind.NORMAL,
            cycle_no=data.cycle_no,
            good_qty=good,
            rejected_qty=rejected,
            rework_qty=rework,
            uom=run.uom,
            entered_uom=unit,
            reject_reason=reject_reason,
            rework_reason=rework_reason,
            comment=data.comment.strip(),
            shift=run.current_shift,
            actor=request.user,
            device_time=data.device_time,
        )
        emit(
            request,
            run,
            EventType.QUANTITY_DECLARED,
            device_time=data.device_time,
            declaration=str(declaration.pk),
            good=fixed(good),
            rejected=fixed(rejected),
            rework=fixed(rework),
            uom=run.uom.code,
            entered_uom=unit.code,
            cycle_no=data.cycle_no,
            comment=declaration.comment,
        )
        _save(run)
        audit(
            request,
            Action.RUN_DECLARED,
            run,
            code=run.batch.code,
            declaration=str(declaration.pk),
            good=fixed(good),
            rejected=fixed(rejected),
            rework=fixed(rework),
            cycle_no=data.cycle_no,
        )
    return declaration


@dataclass
class CorrectionInput:
    corrects: UUID
    good: Decimal = ZERO
    rejected: Decimal = ZERO
    rework: Decimal = ZERO
    uom: UnitOfMeasure | None = None
    reason: Any = None
    comment: str = ""
    device_time: datetime | None = None


def correct(
    request: HttpRequest, access: ExecutionAccess, run: ProductionRun, data: CorrectionInput
) -> ProductionDeclaration:
    with transaction.atomic():
        run = _locked_run(run)
        _require(access, perms.CORRECT, run, "correct")
        _require_open(run)
        _require_manual(run)
        detect_shift_change(request, run)
        _require_no_handover(run)
        original = ProductionDeclaration.objects.filter(
            pk=data.corrects, run=run, kind=DeclarationKind.NORMAL
        ).first()
        if original is None:
            raise _neutral("corrects")
        cause = _reason(run.company_id, data.reason, ReasonCategory.CORRECTION, "reason")
        comment = _comment_for(cause, data.comment)
        good, rejected, rework, unit = _quantities(
            run,
            DeclarationInput(
                good=data.good, rejected=data.rejected, rework=data.rework, uom=data.uom
            ),
        )
        if good == 0 and rejected == 0 and rework == 0:
            raise ValidationError(
                {"non_field_errors": ["La corrección debe cambiar alguna cantidad."]}
            )
        _apply_totals(request, run, good, rejected, rework)
        declaration = _create(
            ProductionDeclaration,
            company_id=run.company_id,
            run=run,
            kind=DeclarationKind.CORRECTION,
            corrects=original,
            cycle_no=original.cycle_no,
            good_qty=good,
            rejected_qty=rejected,
            rework_qty=rework,
            uom=run.uom,
            entered_uom=unit,
            correction_reason=cause,
            comment=comment,
            shift=run.current_shift,
            actor=request.user,
            device_time=data.device_time,
        )
        emit(
            request,
            run,
            EventType.DECLARATION_CORRECTED,
            device_time=data.device_time,
            declaration=str(declaration.pk),
            corrects=str(original.pk),
            good=fixed(good),
            rejected=fixed(rejected),
            rework=fixed(rework),
            uom=run.uom.code,
            entered_uom=unit.code,
            cycle_no=original.cycle_no,
            reason=cause.code,
            comment=comment,
        )
        _save(run)
        audit(
            request,
            Action.RUN_CORRECTED,
            run,
            code=run.batch.code,
            declaration=str(declaration.pk),
            corrects=str(original.pk),
            cause=cause.code,
            reason=comment,
        )
    return declaration


# --- Cierre y aborto ---------------------------------------------------------------------------


@dataclass
class CompleteInput:
    confirm_summary: bool = False
    short_close: bool = False
    reason: str = ""
    manufacturing_date: date | None = None
    manufacturing_date_reason: str = ""
    expiry_date: date | None = None
    device_time: datetime | None = None


def summary(run: ProductionRun) -> dict[str, Any]:
    """Resumen del lote antes del cierre: totales, pendiente, tolerancias y baches."""
    policy = policy_for(run.company_id)
    assigned = run.assigned_quantity
    shortfall = max(assigned - run.good_quantity, ZERO)
    shortfall_pct = q(shortfall * HUNDRED / assigned, 4) if assigned else ZERO
    cycles = None
    if run.line_mode == LineMode.CYCLES:
        declared = sorted(
            {
                n
                for n in run.declarations.filter(kind=DeclarationKind.NORMAL).values_list(
                    "cycle_no", flat=True
                )
                if n is not None
            }
        )
        cycles = {
            "planned": run.planned_cycles,
            "declared": len(declared),
            "declared_numbers": declared,
            "capacity": fixed(run.cycle_capacity),
        }
    return {
        "assigned": fixed(assigned),
        "good": fixed(run.good_quantity),
        "rejected": fixed(run.rejected_quantity),
        "rework": fixed(run.rework_quantity),
        "uom": run.uom.code,
        "shortfall": fixed(shortfall),
        "shortfall_percent": fixed(shortfall_pct),
        "short_close_tolerance": fixed(policy.short_close_tolerance),
        "overproduction_tolerance": fixed(policy.overproduction_tolerance),
        "max_good": fixed(_over_limit(run, run.company_id)),
        "within_short_close_tolerance": shortfall_pct <= policy.short_close_tolerance,
        "declarations": run.declarations.count(),
        "open_pause": run.pauses.filter(ended_at__isnull=True).exists(),
        "cycles": cycles,
    }


def complete(
    request: HttpRequest, access: ExecutionAccess, run: ProductionRun, data: CompleteInput
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        _require_open(run)
        _require_operator(access, run, request.user, "complete")
        _require_manual(run)
        detect_shift_change(request, run)
        _require_no_handover(run)
        if run.status != RunStatus.RUNNING:
            raise Conflict("Reanuda la ejecución antes de cerrarla.", code="pause_open")
        if not run.declarations.exists():
            raise Conflict("Declara la producción antes de cerrar.", code="no_declarations")
        if not data.confirm_summary:
            raise ValidationError({"confirm_summary": ["Confirma el resumen del lote."]})
        plant_ref = (run.plant_id, run.company_id)
        supervisor = access.can(perms.SUPERVISE, plant_ref)
        info = summary(run)
        short_closed = deviation = False
        reason = data.reason.strip()
        if run.good_quantity < run.assigned_quantity:
            if not supervisor:
                raise Conflict(
                    "La cantidad buena no alcanza lo asignado; el cierre corto es del supervisor.",
                    code="quantity_not_reached",
                )
            if not data.short_close:
                raise Conflict(
                    "La cantidad buena no alcanza lo asignado. Confirma un cierre corto.",
                    code="quantity_not_reached",
                )
            short_closed = True
            if not info["within_short_close_tolerance"]:
                if not reason:
                    raise ValidationError(
                        {"reason": ["Fuera de tolerancia: indica el motivo de la desviación."]}
                    )
                deviation = True
        batch = Batch.objects.select_for_update().get(pk=run.batch_id)
        if (
            data.manufacturing_date is not None
            and data.manufacturing_date != batch.manufacturing_date
        ):
            if not supervisor:
                raise ExecutionDenied(run.entity_type, "manufacturing_date", run)
            if not data.manufacturing_date_reason.strip():
                raise ValidationError(
                    {"manufacturing_date_reason": ["Indica el motivo de la corrección."]}
                )
            batch.manufacturing_date = data.manufacturing_date
            batch.manufacturing_date_reason = data.manufacturing_date_reason.strip()
        if data.expiry_date is not None:
            if data.expiry_date < batch.manufacturing_date:
                raise ValidationError(
                    {"expiry_date": ["El vencimiento no puede ser anterior a la fabricación."]}
                )
            batch.expiry_date = data.expiry_date
        _save(batch)
        now = timezone.now()
        _close_operators(request, run, now, "Ejecución terminada")
        order = _locked_order(run.order_id)
        order_status = order.status
        if (
            order.produced_quantity >= order.planned_quantity
            and order.status == OrderStatus.IN_PROGRESS
        ):
            order.status = OrderStatus.COMPLETED
            order.updated_by = request.user  # type: ignore[assignment]
            order.save(update_fields=["status", "updated_by", "updated_at"])
            _order_history(request, order, "completed", order_status, run=str(run.pk))
        emit(
            request,
            run,
            EventType.RUN_COMPLETED,
            device_time=data.device_time,
            good=fixed(run.good_quantity),
            rejected=fixed(run.rejected_quantity),
            rework=fixed(run.rework_quantity),
            uom=run.uom.code,
            short_closed=short_closed,
            deviation=deviation,
            reason=reason,
            cycles=info["cycles"],
        )
        run.status = RunStatus.COMPLETED
        run.ended_at = now
        run.ended_by = request.user
        run.short_closed = short_closed
        run.deviation = deviation
        run.end_comment = reason
        _save(run)
        audit(
            request,
            Action.RUN_COMPLETED,
            run,
            code=batch.code,
            good=fixed(run.good_quantity),
            short_closed=short_closed,
            deviation=deviation,
            order_status=order.status,
            reason=reason,
        )
    return run


def abort(
    request: HttpRequest,
    access: ExecutionAccess,
    run: ProductionRun,
    reason: Any,
    comment: str = "",
    device_time: datetime | None = None,
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        _require(access, perms.ABORT, run, "abort")
        _require_open(run)
        _require_manual(run)
        detect_shift_change(request, run)
        cause = _reason(run.company_id, reason, ReasonCategory.ABORT, "reason")
        comment = _comment_for(cause, comment)
        now = timezone.now()
        open_pause = (
            RunPause.objects.select_for_update().filter(run=run, ended_at__isnull=True).first()
        )
        if open_pause is not None:
            open_pause.ended_at = now
            open_pause.ended_by = request.user
            _save(open_pause)
        _close_operators(request, run, now, "Ejecución abortada")
        order = _locked_order(run.order_id)
        previous = order.status
        if order.status == OrderStatus.IN_PROGRESS:
            order.status = OrderStatus.HELD
            order.status_reason = f"Ejecución abortada: {cause.name}"[:500]
            order.updated_by = request.user  # type: ignore[assignment]
            order.save(update_fields=["status", "status_reason", "updated_by", "updated_at"])
            _order_history(
                request, order, "held_by_abort", previous, comment or cause.name, run=str(run.pk)
            )
        emit(
            request,
            run,
            EventType.RUN_ABORTED,
            device_time=device_time,
            reason=cause.code,
            comment=comment,
            handover_pending=run.handover_pending,
            order_status=order.status,
        )
        run.status = RunStatus.ABORTED
        run.ended_at = now
        run.ended_by = request.user
        run.end_reason = cause
        run.end_comment = comment
        _save(run)
        audit(
            request,
            Action.RUN_ABORTED,
            run,
            code=run.batch.code,
            cause=cause.code,
            handover_pending=run.handover_pending,
            order_status=order.status,
            reason=comment,
        )
    return run


# --- Operadores y relevo -------------------------------------------------------------------------


def _assign(
    request: HttpRequest, run: ProductionRun, user: Any, now: datetime, reason: str
) -> bool:
    if _is_assigned(run, user):
        return False
    _create(
        RunOperatorAssignment,
        company_id=run.company_id,
        run=run,
        user=user,
        assigned_from=now,
        assigned_by=request.user,
        reason=reason,
    )
    emit(request, run, EventType.OPERATOR_ASSIGNED, user=str(user.public_id), reason=reason)
    return True


def _release(
    request: HttpRequest, run: ProductionRun, user: Any, now: datetime, reason: str
) -> bool:
    updated = RunOperatorAssignment.objects.filter(
        run=run, user=user, assigned_to__isnull=True
    ).update(assigned_to=now, released_by=request.user, reason=reason)
    if updated:
        emit(request, run, EventType.OPERATOR_RELEASED, user=str(user.public_id), reason=reason)
    return bool(updated)


def change_operators(
    request: HttpRequest,
    access: ExecutionAccess,
    run: ProductionRun,
    add: list[Any],
    remove: list[Any],
    reason: str,
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        _require(access, perms.ASSIGN, run, "operators")
        _require_open(run)
        _require_manual(run)
        detect_shift_change(request, run)
        _require_no_handover(run)
        now = timezone.now()
        for user in add:
            _check_operator_user(user, run)
        added = [str(u.public_id) for u in add if _assign(request, run, u, now, reason)]
        removed = [str(u.public_id) for u in remove if _release(request, run, u, now, reason)]
        _save(run)
        audit(
            request,
            Action.RUN_OPERATORS_CHANGED,
            run,
            code=run.batch.code,
            added=added,
            removed=removed,
            reason=reason,
        )
    return run


def handover(
    request: HttpRequest,
    access: ExecutionAccess,
    run: ProductionRun,
    operators: list[Any],
    reason: str = "",
    shift: Shift | None = None,
    shift_reason: str = "",
) -> ProductionRun:
    with transaction.atomic():
        run = _locked_run(run)
        plant_ref = (run.plant_id, run.company_id)
        if not (access.can(perms.SUPERVISE, plant_ref) or access.can(perms.ASSIGN, plant_ref)):
            raise ExecutionDenied(run.entity_type, "handover", run)
        _require_open(run)
        _require_manual(run)
        detect_shift_change(request, run)
        if not operators:
            raise ValidationError({"operators": ["Indica el equipo de operadores del relevo."]})
        for user in operators:
            _check_operator_user(user, run)
        now = timezone.now()
        slot = _start_slot(
            access, run.plant, StartInput(shift=shift, shift_reason=shift_reason), now
        )
        keep = {u.pk for u in operators}
        current = RunOperatorAssignment.objects.filter(
            run=run, assigned_to__isnull=True
        ).select_related("user")
        for item in list(current):
            if item.user_id not in keep:
                _release(request, run, item.user, now, "Relevo de turno")
        for user in operators:
            _assign(request, run, user, now, "Relevo de turno")
        run.current_shift = slot.shift
        run.current_shift_date = slot.day
        run.handover_pending = False
        emit(
            request,
            run,
            EventType.HANDOVER_COMPLETED,
            shift=slot.shift.code,
            shift_date=slot.day,
            operators=[str(u.public_id) for u in operators],
            reason=(reason or shift_reason).strip(),
        )
        _save(run)
        audit(
            request,
            Action.RUN_HANDOVER,
            run,
            code=run.batch.code,
            shift=slot.shift.code,
            shift_date=slot.day,
            operators=[str(u.public_id) for u in operators],
            reason=(reason or shift_reason).strip(),
        )
    return run


# --- Configuración ---------------------------------------------------------------------------------


def save_reason(
    request: HttpRequest, access: ExecutionAccess, item: ExecutionReason, changes: dict[str, Any]
) -> ExecutionReason:
    if not access.can_company(perms.MANAGE_REASONS, item.company_id):
        raise ExecutionDenied(item.entity_type, "save", item)
    with transaction.atomic():
        before = {name: getattr(item, name) for name in changes} if not item._state.adding else {}
        for name, value in changes.items():
            setattr(item, name, value)
        item.updated_by = request.user  # type: ignore[assignment]
        if item._state.adding:
            item.created_by = request.user  # type: ignore[assignment]
        _save(item)
        audit(
            request,
            Action.EXECUTION_CONFIG_CHANGED,
            item,
            changes={k: {"before": str(v), "after": str(changes[k])} for k, v in before.items()},
            category=item.category,
        )
    return item


def save_policy(
    request: HttpRequest, access: ExecutionAccess, company_id: UUID, changes: dict[str, Any]
) -> ExecutionPolicy:
    if not access.can_company(perms.MANAGE_POLICY, company_id):
        raise ExecutionDenied("execution_policy", "save", company_id=company_id)
    with transaction.atomic():
        item = ExecutionPolicy.objects.select_for_update().filter(company_id=company_id).first()
        if item is None:
            item = ExecutionPolicy(company_id=company_id)
        for name, value in changes.items():
            setattr(item, name, value)
        item.updated_by = request.user  # type: ignore[assignment]
        _save(item)
        audit(
            request,
            Action.EXECUTION_CONFIG_CHANGED,
            item,
            changes={k: str(v) for k, v in changes.items()},
        )
    return item


def save_line_config(
    request: HttpRequest,
    access: ExecutionAccess,
    line: ProductionLine,
    mode: str,
    equipment: Any,
) -> LineExecutionConfig:
    plant = line.plant
    if not access.can(perms.MANAGE_PLANNING, plant):
        raise ExecutionDenied(
            "line_execution_config", "save", company_id=plant.company_id, plant_id=plant.pk
        )
    with transaction.atomic():
        ProductionLine.objects.select_for_update().filter(pk=line.pk).first()
        if ProductionRun.objects.filter(line=line, status__in=OPEN_RUN).exists():
            raise Conflict(
                "La línea tiene una ejecución abierta; su modo no cambia.", code="active_run"
            )
        if mode == LineMode.CONTINUOUS:
            equipment = None
        elif equipment is None:
            raise ValidationError(
                {"cycle_equipment": ["Una línea por baches exige su equipo principal."]}
            )
        elif equipment.line_id != line.pk:
            raise _neutral("cycle_equipment")
        elif equipment.cycle_capacity is None:
            raise Conflict(
                "El equipo principal no tiene capacidad por ciclo.", code="cycle_capacity_missing"
            )
        item = LineExecutionConfig.objects.select_for_update().filter(line=line).first()
        if item is None:
            item = LineExecutionConfig(company_id=plant.company_id, plant=plant, line=line)
        item.mode = mode
        item.cycle_equipment = equipment
        item.updated_by = request.user  # type: ignore[assignment]
        _save(item)
        audit(
            request,
            Action.EXECUTION_CONFIG_CHANGED,
            item,
            code=line.code,
            mode=mode,
            equipment=equipment.code if equipment else "",
        )
    return item
