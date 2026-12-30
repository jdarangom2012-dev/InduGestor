"""Aplicación de un mensaje de entrada ya mapeado al contrato v1 (decisiones 1, 2 y 6).

Cada procesador valida contra los maestros vivos y escribe por los mismos servicios o reglas del
MES; nunca hay acceso directo de un tercero a las tablas. Un error de datos es **permanente**:
el mensaje queda rechazado con sus motivos y se puede reintentar a mano después de corregir el
maestro o la equivalencia.

- Orden: crea o actualiza un **borrador** (como la importación del Sprint 06). Nunca se libera
  sola; si la orden ya no está en borrador, el mensaje se rechaza.
- Material y producto: alta o cambio por código, con la unidad base del catálogo.
- Estado de equipo: evento de estado con fuente «SCADA existente» (abre paros automáticos).
- Alarma del SCADA: queda como evento del adaptador (el mensaje mismo), sin tablas compartidas.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models.functions import Lower
from django.http import HttpRequest
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.assets.models import Equipment
from apps.audit.models import AuditEvent
from apps.catalog.audit import audit as catalog_audit
from apps.catalog.audit import changes_between
from apps.catalog.audit import snapshot as catalog_snapshot
from apps.catalog.conversion import ConversionError, parse_quantity
from apps.catalog.dependencies import protected_dependencies
from apps.catalog.models import Material, MaterialType, Product, UnitOfMeasure
from apps.common.errors import Conflict
from apps.downtime import services as downtime
from apps.downtime.models import MachineState, StateSource
from apps.orders import numbering
from apps.orders import services as orders
from apps.orders.audit import audit as orders_audit
from apps.orders.audit import snapshot as order_snapshot
from apps.orders.models import (
    PRIORITY_MAX,
    PRIORITY_MIN,
    OrderStatus,
    Origin,
    ProductionOrder,
    RequirementSource,
)
from apps.organization.models import Plant, ProductionLine

from .mapping import LINES_FIELD, error
from .models import IntegrationDefinition, IntegrationType, MessageType

Action = AuditEvent.Action
TEXT_MAX = 200


class Rejected(Exception):
    """Datos que el MES no acepta. ``errors``: lista de ``{field, code, message}``."""

    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("rejected")
        self.errors = errors


@dataclass
class Outcome:
    entity_type: str
    entity_id: Any
    plant_id: Any = None
    note: str = ""


def _text(data: dict[str, Any], name: str, errors: list, limit: int = TEXT_MAX) -> str:
    value = data.get(name)
    if value is None:
        return ""
    if isinstance(value, dict | list):
        errors.append(error(name, "invalid", "Se espera un texto."))
        return ""
    text = str(value).strip()
    if len(text) > limit:
        errors.append(error(name, "too_long", f"Máximo {limit} caracteres."))
        return ""
    return text


def _required(data: dict[str, Any], names: list[str], errors: list) -> None:
    for name in names:
        if data.get(name) in (None, ""):
            errors.append(error(name, "required", "El campo es obligatorio."))


def _moment(data: dict[str, Any], name: str, errors: list) -> datetime | None:
    raw = data.get(name)
    if raw in (None, ""):
        return None
    moment = parse_datetime(str(raw)) if isinstance(raw, str) else None
    if moment is None or moment.tzinfo is None:
        errors.append(error(name, "invalid_date", "Fecha ISO-8601 con zona horaria."))
        return None
    return moment


def _quantity(raw: Any, field: str, errors: list) -> Decimal | None:
    try:
        value = parse_quantity(raw, field)
    except ConversionError as exc:
        errors.append(error(field, exc.code, str(exc.message)))
        return None
    if value <= 0:
        errors.append(error(field, "out_of_range", "La cantidad debe ser mayor que cero."))
        return None
    return value


def _unit(company_id: Any, code: str, field: str, errors: list) -> UnitOfMeasure | None:
    if not code:
        return None
    # Las unidades son globales (Sprint 03); la empresa no filtra.
    unit = (
        UnitOfMeasure.objects.annotate(lc=Lower("code"))
        .filter(lc=code.lower(), is_active=True)
        .first()
    )
    if unit is None:
        errors.append(
            error(field, "unknown_code", f"La unidad «{code[:40]}» no existe o está inactiva.")
        )
    return unit


def _compatible(unit: UnitOfMeasure | None, base: UnitOfMeasure, field: str, errors: list) -> None:
    if unit is not None and unit.dimension_id != base.dimension_id:
        errors.append(
            error(
                field,
                "incompatible_unit",
                f"La unidad «{unit.code}» no es compatible con «{base.code}».",
            )
        )


def _item(model: type, company_id: Any, code: str, field: str, errors: list) -> Any:
    if not code:
        return None
    found = (
        model.objects.select_related("base_uom")
        .annotate(lc=Lower("code"))
        .filter(company_id=company_id, lc=code.lower(), is_active=True)
        .first()
    )
    if found is None:
        errors.append(
            error(field, "unknown_code", f"El código «{code[:40]}» no existe o está inactivo.")
        )
    return found


def content_hash(data: dict[str, Any]) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# Órdenes -------------------------------------------------------------------------------------


def process_order(
    request: HttpRequest,
    integration: IntegrationDefinition,
    data: dict[str, Any],
    revision: int | None,
    last_revision: int | None,
) -> Outcome:
    errors: list[dict[str, str]] = []
    company_id = integration.company_id
    _required(data, ["external_no", "plant_code", "product_code", "quantity", "uom"], errors)
    external_no = _text(data, "external_no", errors, 100)
    plant_code = _text(data, "plant_code", errors, 40)
    plant = (
        Plant.objects.annotate(lc=Lower("code"))
        .filter(company_id=company_id, lc=plant_code.lower(), is_active=True)
        .first()
        if plant_code
        else None
    )
    if plant_code and plant is None:
        errors.append(
            error(
                "plant_code", "unknown_code", f"La planta «{plant_code}» no existe o está inactiva."
            )
        )
    product = _item(
        Product, company_id, _text(data, "product_code", errors, 50), "product_code", errors
    )
    quantity = _quantity(data.get("quantity"), "quantity", errors) if data.get("quantity") else None
    uom = _unit(company_id, _text(data, "uom", errors, 20), "uom", errors)
    if product is not None:
        _compatible(uom, product.base_uom, "uom", errors)
    line = None
    line_code = _text(data, "line_code", errors, 40)
    if line_code and plant is not None:
        line = (
            ProductionLine.objects.select_related("area")
            .annotate(lc=Lower("code"))
            .filter(plant=plant, lc=line_code.lower(), is_active=True)
            .first()
        )
        if line is None or not line.area.is_active:
            errors.append(
                error(
                    "line_code", "unknown_code", f"La línea «{line_code}» no existe en la planta."
                )
            )
            line = None
    start = _moment(data, "planned_start", errors)
    end = _moment(data, "planned_end", errors)
    if start and end and end <= start:
        errors.append(error("planned_end", "invalid_range", "El fin debe ser posterior al inicio."))
    priority = data.get("priority")
    if priority not in (None, ""):
        try:
            priority = int(str(priority))
        except ValueError:
            priority = -1
        if not PRIORITY_MIN <= priority <= PRIORITY_MAX:
            errors.append(
                error("priority", "out_of_range", f"Prioridad de {PRIORITY_MIN} a {PRIORITY_MAX}.")
            )
    else:
        priority = None
    rows: list[orders.RequirementRow] = []
    components = data.get(LINES_FIELD) or []
    for index, component in enumerate(components):
        prefix = f"{LINES_FIELD}[{index}]."
        line_errors: list[dict[str, str]] = []
        _required(component, ["material_code", "quantity", "uom"], line_errors)
        material = _item(
            Material,
            company_id,
            _text(component, "material_code", line_errors, 50),
            "material_code",
            line_errors,
        )
        qty = (
            _quantity(component.get("quantity"), "quantity", line_errors)
            if component.get("quantity")
            else None
        )
        unit = _unit(company_id, _text(component, "uom", line_errors, 20), "uom", line_errors)
        if material is not None:
            _compatible(unit, material.base_uom, "uom", line_errors)
        position = _text(component, "position", line_errors, 20)
        for item in line_errors:
            item["field"] = prefix + item["field"]
        errors.extend(line_errors)
        if not line_errors and material is not None and qty is not None and unit is not None:
            rows.append(
                orders.RequirementRow(material, qty, unit, position, material.code, "", index + 1)
            )
    if errors:
        raise Rejected(errors)
    assert plant is not None and product is not None and quantity is not None and uom is not None
    if revision is not None and last_revision is not None and revision <= last_revision:
        raise Rejected(
            [
                error(
                    "revision",
                    "out_of_order",
                    f"Ya se procesó la revisión {last_revision} de esta orden.",
                )
            ]
        )
    digest = content_hash(data)
    current = (
        ProductionOrder.objects.select_for_update(of=("self",))
        .filter(company_id=company_id, source_system=integration.system, external_no=external_no)
        .first()
    )
    now = timezone.now()

    def fill(order: ProductionOrder) -> None:
        order.product = product
        order.planned_quantity = quantity
        order.uom = uom
        order.line = line
        order.planned_start = start
        order.planned_end = end
        order.external_type = _text(data, "external_type", [], 100)
        if priority is not None:
            order.priority = priority

    if current is None:
        order_no, sequence = numbering.issue_number(plant)
        order = ProductionOrder(
            company_id=company_id,
            plant=plant,
            order_no=order_no,
            origin=Origin.INTEGRATION,
            sequence=sequence,
            source_system=integration.system,
            external_no=external_no,
            content_hash=digest,
            received_at=now,
            imported_at=now,
        )
        fill(order)
        order.save()
        orders.replace_requirements(order, rows, RequirementSource.IMPORT)
        orders.record_history(
            request, order, "integration_received", "", integration=integration.code
        )
        orders_audit(request, Action.ORDER_CREATED, order, before={}, integration=integration.code)
        return Outcome(
            "production_order", order.pk, plant.pk, f"Orden {order.order_no} creada en borrador."
        )
    if current.plant_id != plant.pk:
        raise Rejected([error("plant_code", "plant_changed", "La orden ya existe en otra planta.")])
    if current.status != OrderStatus.DRAFT:
        raise Rejected(
            [
                error(
                    "external_no",
                    "order_not_draft",
                    f"La orden {current.order_no} está «{current.get_status_display()}» y ya no "
                    "acepta cambios del ERP.",
                )
            ]
        )
    if current.content_hash == digest:
        return Outcome(
            "production_order", current.pk, plant.pk, f"Orden {current.order_no} sin cambios."
        )
    before = order_snapshot(current)
    fill(current)
    current.content_hash = digest
    current.imported_at = now
    orders.replace_requirements(current, rows, RequirementSource.IMPORT)
    orders.refresh_content(current)
    current.save()
    orders.record_history(
        request, current, "integration_updated", current.status, integration=integration.code
    )
    orders_audit(
        request, Action.ORDER_UPDATED, current, before=before, integration=integration.code
    )
    return Outcome(
        "production_order", current.pk, plant.pk, f"Orden {current.order_no} actualizada."
    )


# Maestros ------------------------------------------------------------------------------------


def _active(data: dict[str, Any], errors: list) -> bool | None:
    value = data.get("active")
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "1", "si", "sí", "s", "y", "yes"):
        return True
    if text in ("false", "0", "no", "n"):
        return False
    errors.append(error("active", "invalid", "Usa sí o no."))
    return None


def process_item(
    request: HttpRequest,
    integration: IntegrationDefinition,
    message_type: str,
    data: dict[str, Any],
) -> Outcome:
    model: type[Material | Product] = Material if message_type == MessageType.MATERIAL else Product
    errors: list[dict[str, str]] = []
    company_id = integration.company_id
    required = ["code", "name", "base_uom"] + (["material_type"] if model is Material else [])
    _required(data, required, errors)
    code = _text(data, "code", errors, 50)
    name = _text(data, "name", errors, 200)
    description = _text(data, "description", errors, 2000)
    unit = _unit(company_id, _text(data, "base_uom", errors, 20), "base_uom", errors)
    active = _active(data, errors)
    material_type = ""
    if model is Material:
        material_type = _text(data, "material_type", errors, 20)
        if material_type and material_type not in MaterialType.values:
            errors.append(
                error(
                    "material_type",
                    "unknown_code",
                    f"Tipo de material «{material_type}» desconocido.",
                )
            )
    if errors:
        raise Rejected(errors)
    assert unit is not None
    from apps.catalog.services import ITEM_ACTIONS

    actions = ITEM_ACTIONS[model]
    current = (
        model.objects.select_for_update()
        .annotate(lc=Lower("code"))
        .filter(company_id=company_id, lc=code.lower())
        .first()
    )
    if current is None:
        values: dict[str, Any] = {
            "company_id": company_id,
            "code": code,
            "name": name,
            "description": description,
            "base_uom": unit,
            "is_active": True if active is None else active,
        }
        if model is Material:
            values["material_type"] = material_type
        item = model.objects.create(**values)
        catalog_audit(
            request,
            actions["created"],
            item,
            changes=changes_between({}, catalog_snapshot(item)),
            integration=integration.code,
        )
        return Outcome(model.entity_type, item.pk, None, f"{code} creado.")
    before = catalog_snapshot(current)
    if unit.pk != current.base_uom_id and protected_dependencies(current):
        raise Rejected(
            [
                error(
                    "base_uom",
                    "base_uom_locked",
                    "La unidad base no cambia: el código ya tiene registros que la usan.",
                )
            ]
        )
    current.name = name
    if "description" in data or integration.type != IntegrationType.SQLSERVER:
        # Una vista sin columna de descripción no borra la que se escribió en el MES.
        current.description = description
    current.base_uom = unit
    if model is Material:
        current.material_type = material_type  # type: ignore[union-attr]
    if active is not None:
        current.is_active = active
    current.save()
    changes = changes_between(before, catalog_snapshot(current))
    if changes:
        catalog_audit(
            request, actions["updated"], current, changes=changes, integration=integration.code
        )
    return Outcome(
        model.entity_type,
        current.pk,
        None,
        f"{code} {'actualizado' if changes else 'sin cambios'}.",
    )


# SCADA ---------------------------------------------------------------------------------------


def _line_equipment(
    integration: IntegrationDefinition, data: dict[str, Any], errors: list, required: bool
) -> tuple[ProductionLine | None, Equipment | None]:
    line_code = _text(data, "line_code", errors, 40)
    line = None
    if line_code:
        lines = ProductionLine.objects.annotate(lc=Lower("code")).filter(
            plant__company_id=integration.company_id, lc=line_code.lower(), is_active=True
        )
        if integration.plant_id:
            lines = lines.filter(plant_id=integration.plant_id)
        found = list(lines[:2])
        if len(found) != 1:
            errors.append(
                error(
                    "line_code",
                    "unknown_code",
                    f"La línea «{line_code}» no existe o es ambigua (indica la planta de la integración).",
                )
            )
        else:
            line = found[0]
    elif required:
        errors.append(error("line_code", "required", "El campo es obligatorio."))
    equipment = None
    equipment_code = _text(data, "equipment_code", errors, 50)
    if equipment_code and line is not None:
        equipment = (
            Equipment.objects.annotate(lc=Lower("code"))
            .filter(plant_id=line.plant_id, lc=equipment_code.lower())
            .first()
        )
        if equipment is None:
            errors.append(
                error(
                    "equipment_code",
                    "unknown_code",
                    f"El equipo «{equipment_code}» no existe en la planta.",
                )
            )
    return line, equipment


def process_state(integration: IntegrationDefinition, data: dict[str, Any]) -> Outcome:
    errors: list[dict[str, str]] = []
    _required(data, ["event_id", "line_code", "state", "started_at"], errors)
    event_id = _text(data, "event_id", errors, 100)
    line, equipment = _line_equipment(integration, data, errors, True)
    state = _text(data, "state", errors, 20)
    if state and state not in MachineState.values:
        errors.append(error("state", "unknown_code", f"Estado «{state}» desconocido."))
    started = _moment(data, "started_at", errors)
    ended = _moment(data, "ended_at", errors)
    if started and started > timezone.now() + timedelta(minutes=5):
        errors.append(error("started_at", "future", "La fecha no puede estar en el futuro."))
    if started and ended and ended <= started:
        errors.append(error("ended_at", "invalid_range", "El fin debe ser posterior al inicio."))
    if errors:
        raise Rejected(errors)
    assert line is not None and started is not None
    event = downtime.record_state(
        line=line,
        equipment=equipment,
        state=state,
        source=StateSource.EXISTING_SCADA,
        external_id=event_id,
        started_at=started,
        ended_at=ended,
    )
    if ended and event.ended_at is None:
        downtime.close_state(
            source=StateSource.EXISTING_SCADA, line=line, external_id=event_id, ended_at=ended
        )
    return Outcome(
        "equipment_state_event", event.pk, line.plant_id, f"Estado {state} en {line.code}."
    )


def process_alarm(integration: IntegrationDefinition, data: dict[str, Any]) -> Outcome:
    errors: list[dict[str, str]] = []
    _required(data, ["alarm_code", "text", "occurred_at"], errors)
    if data.get("active") in (None, ""):
        errors.append(error("active", "required", "El campo es obligatorio."))
    _text(data, "alarm_code", errors, 60)
    _text(data, "text", errors, 200)
    severity = _text(data, "severity", errors, 20)
    if severity and severity not in ("low", "medium", "high", "critical"):
        errors.append(error("severity", "unknown_code", "Severidad: low, medium, high o critical."))
    line, _equipment = _line_equipment(integration, data, errors, False)
    _moment(data, "occurred_at", errors)
    if errors:
        raise Rejected(errors)
    plant_id = line.plant_id if line else integration.plant_id
    return Outcome("", None, plant_id, "Alarma registrada como evento del adaptador.")


def process(
    request: HttpRequest,
    integration: IntegrationDefinition,
    message_type: str,
    data: dict[str, Any],
    revision: int | None = None,
    last_revision: int | None = None,
) -> Outcome:
    try:
        if message_type == MessageType.ORDER:
            return process_order(request, integration, data, revision, last_revision)
        if message_type in (MessageType.MATERIAL, MessageType.PRODUCT):
            return process_item(request, integration, message_type, data)
        if message_type == MessageType.SCADA_STATE:
            return process_state(integration, data)
        return process_alarm(integration, data)
    except Conflict as exc:
        codes = exc.get_codes()
        code = codes if isinstance(codes, str) else "conflict"
        raise Rejected([error("", code, str(exc.detail))]) from None
