"""Validación estructural, snapshot canónico y comparación de la configuración de una planta.

Una sola carga de datos (número fijo de consultas) alimenta la validación, el diagnóstico y el
snapshot. Todo es estático: nada de aquí abre conexiones ni consulta HMI Lite.

El SHA-256 se calcula sobre el snapshot canónico **sin** ``metadata.version`` ni
``metadata.generated_at``: los mismos datos producen siempre el mismo hash.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from apps.catalog.conversion import round_half_up, to_base
from apps.organization.models import Plant

from .models import (
    MAX_DEPTH,
    NUMERIC_TYPES,
    SCHEMA_VERSION,
    DeviceDefinition,
    EdgeNodeDefinition,
    Equipment,
    EquipmentCapabilityValue,
    EquipmentDeviceAssociation,
    EquipmentTypeCapability,
    LogicalSignal,
    SignalStateMapping,
)
from .validators import canonical_raw_value, inspect_snapshot, redacted_profile

PUBLISHED_EQUIPMENT = ("active", "out_of_service")
PUBLISHED_DEVICES = ("active", "suspended")
SECTIONS = (
    "equipment_types",
    "equipment",
    "edge_nodes",
    "devices",
    "associations",
    "signals",
    "states",
)


def decimal_text(value: Decimal | None) -> str | None:
    """Decimal sin ceros sobrantes ni notación exponencial."""
    if value is None:
        return None
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def capability_value(value: EquipmentCapabilityValue) -> Any:
    if value.value_number is not None:
        return decimal_text(value.value_number)
    return value.value_boolean if value.value_boolean is not None else value.value_text


# --- Carga --------------------------------------------------------------------------------------


@dataclass
class PlantData:
    plant: Plant
    equipment: list[Equipment]
    definitions: dict[UUID, list[EquipmentTypeCapability]]
    values: dict[UUID, dict[UUID, EquipmentCapabilityValue]]
    nodes: dict[UUID, EdgeNodeDefinition]
    devices: dict[UUID, DeviceDefinition]
    associations: list[EquipmentDeviceAssociation]
    signals: list[LogicalSignal]
    mappings: dict[UUID, list[SignalStateMapping]]
    partial: bool = False
    by_id: dict[UUID, Equipment] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_id = {item.pk: item for item in self.equipment}


def load_plant(plant: Plant, only: Equipment | None = None) -> PlantData:
    """Configuración no retirada de la planta (o solo lo relacionado con un equipo)."""
    equipment_q: dict[str, Any] = {"plant": plant}
    child_q: dict[str, Any] = {"equipment__plant": plant}
    if only is not None:
        equipment_q, child_q = {"pk": only.pk}, {"equipment": only}
    equipment = list(
        Equipment.objects.filter(**equipment_q)
        .exclude(lifecycle_status="retired")
        .select_related("area", "line", "equipment_type", "parent")
        .order_by("code", "id")
    )
    definitions: dict[UUID, list[EquipmentTypeCapability]] = defaultdict(list)
    for item in (
        EquipmentTypeCapability.objects.filter(
            equipment_type__in={e.equipment_type_id for e in equipment}
        )
        .select_related("unit_dimension")
        .order_by("sort_order", "code", "id")
    ):
        definitions[item.equipment_type_id].append(item)
    values: dict[UUID, dict[UUID, EquipmentCapabilityValue]] = defaultdict(dict)
    for value in (
        EquipmentCapabilityValue.objects.filter(**child_q)
        .exclude(equipment__lifecycle_status="retired")
        .select_related("uom")
    ):
        values[value.equipment_id][value.definition_id] = value
    active = {"is_active": True, **child_q}
    signals = list(
        LogicalSignal.objects.filter(**active)
        .exclude(equipment__lifecycle_status="retired")
        .select_related("uom")
        .order_by("code", "id")
    )
    mappings: dict[UUID, list[SignalStateMapping]] = defaultdict(list)
    mapping_q: dict[str, Any] = {f"logical_signal__{key}": item for key, item in active.items()}
    for mapping in (
        SignalStateMapping.objects.filter(is_active=True, **mapping_q)
        .select_related("state_definition")
        .order_by("raw_value", "id")
    ):
        mappings[mapping.logical_signal_id].append(mapping)
    return PlantData(
        plant=plant,
        equipment=equipment,
        definitions=definitions,
        values=values,
        nodes={n.pk: n for n in EdgeNodeDefinition.objects.filter(plant=plant).order_by("code")},
        devices={d.pk: d for d in DeviceDefinition.objects.filter(plant=plant).order_by("code")},
        associations=list(
            EquipmentDeviceAssociation.objects.filter(**active).exclude(
                equipment__lifecycle_status="retired"
            )
        ),
        signals=signals,
        mappings=mappings,
        partial=only is not None,
    )


# --- Validación ---------------------------------------------------------------------------------


@dataclass
class Report:
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return not self.errors

    def error(self, code: str, obj: Any, name: str, message: str) -> None:
        self.errors.append(_issue(code, obj, name, message))

    def warning(self, code: str, obj: Any, name: str, message: str) -> None:
        self.warnings.append(_issue(code, obj, name, message))

    def conflict_fields(self) -> dict[str, list[str]]:
        """Errores agrupados por registro, para el campo ``fields`` de un 409."""
        grouped: dict[str, list[str]] = defaultdict(list)
        for item in self.errors[:100]:
            grouped[item["entity_code"] or item["entity_type"]].append(item["message"])
        return dict(grouped)


def _issue(code: str, obj: Any, name: str, message: str) -> dict[str, Any]:
    return {
        "code": code,
        "entity_type": obj.entity_type,
        "entity_id": str(obj.pk),
        "entity_code": getattr(obj, "code", ""),
        "field": name,
        "message": message,
    }


def validate(data: PlantData, *, include_drafts: bool = False) -> Report:
    """Reglas de ``SPRINT-04`` §10. ``include_drafts`` amplía la revisión para el diagnóstico."""
    report = Report()
    in_scope = [
        e for e in data.equipment if include_drafts or e.lifecycle_status in PUBLISHED_EQUIPMENT
    ]
    scope_ids = {e.pk for e in in_scope}
    devices = [
        d
        for d in data.devices.values()
        if d.lifecycle_status in PUBLISHED_DEVICES
        or (include_drafts and d.lifecycle_status == "draft")
    ]
    signals = [s for s in data.signals if s.equipment_id in scope_ids]
    with_signals = {s.equipment_id for s in signals}
    associated = {(a.equipment_id, a.device_id) for a in data.associations}

    _check_codes(report, data.equipment, scope_ids)
    for item in in_scope:
        _check_equipment(report, data, item)
        _check_capabilities(report, data, item)
        if item.lifecycle_status == "active" and item.pk not in with_signals:
            report.warning(
                "equipment_without_signals",
                item,
                "signals",
                f"El equipo «{item.code}» está activo y no tiene señales.",
            )
        if item.lifecycle_status == "out_of_service":
            report.warning(
                "out_of_service_included",
                item,
                "lifecycle_status",
                f"El equipo «{item.code}» está fuera de servicio y se incluye en la publicación.",
            )
    for signal in signals:
        _check_signal(report, data, signal, associated)
    if not data.partial:
        _check_codes(report, data.nodes.values(), set(data.nodes))
        _check_codes(report, data.devices.values(), set(data.devices))
        for device in devices:
            _check_device(report, data, device)
    report.summary = {
        "equipment": len(in_scope),
        "draft_equipment": sum(e.lifecycle_status == "draft" for e in data.equipment),
        "edge_nodes": sum(n.lifecycle_status != "retired" for n in data.nodes.values()),
        "devices": len(devices),
        "associations": len(data.associations),
        "signals": len(signals),
        "errors": 0,
        "warnings": 0,
    }
    if not data.partial and not include_drafts:
        for path, reason in inspect_snapshot(build_content(data)):
            report.errors.append(
                {
                    "code": "sensitive_content",
                    "entity_type": "plant_configuration",
                    "entity_id": str(data.plant.pk),
                    "entity_code": data.plant.code,
                    "field": path,
                    "message": f"El contenido de {path} no se puede publicar ({reason}).",
                }
            )
    for issues in (report.errors, report.warnings):
        issues.sort(
            key=lambda i: (i["entity_type"], i["entity_code"].casefold(), i["code"], i["field"])
        )
    report.summary["errors"] = len(report.errors)
    report.summary["warnings"] = len(report.warnings)
    return report


def _check_codes(report: Report, items: Iterable[Any], scope: set[UUID]) -> None:
    seen: set[str] = set()
    for item in items:
        if item.pk not in scope:
            continue
        key = item.code.casefold()
        if key in seen:
            report.error("duplicate_code", item, "code", f"El código «{item.code}» está repetido.")
        seen.add(key)


def _check_equipment(report: Report, data: PlantData, item: Equipment) -> None:
    kind = item.equipment_type
    if (
        item.area.plant_id != data.plant.pk
        or kind.company_id != data.plant.company_id
        or (item.parent is not None and item.parent.plant_id != data.plant.pk)
    ):
        report.error(
            "foreign_reference",
            item,
            "plant",
            f"El equipo «{item.code}» usa una referencia de otra planta o empresa.",
        )
    if item.line is not None and item.line.area_id != item.area_id:
        report.error(
            "line_area_mismatch",
            item,
            "line",
            f"La línea del equipo «{item.code}» no pertenece a su área.",
        )
    if not kind.is_active and item.lifecycle_status != "out_of_service":
        report.error(
            "inactive_type",
            item,
            "equipment_type",
            f"El tipo «{kind.code}» del equipo «{item.code}» está inactivo.",
        )
    if item.parent is not None and item.parent.lifecycle_status not in PUBLISHED_EQUIPMENT:
        report.error(
            "inactive_parent",
            item,
            "parent",
            f"El equipo padre de «{item.code}» no está activo ni fuera de servicio.",
        )
    for name, place in (("area", item.area), ("line", item.line)):
        if place is not None and not place.is_active:
            report.warning(
                "inactive_location",
                item,
                name,
                f"La ubicación «{place.code}» del equipo «{item.code}» está inactiva.",
            )
    if not data.partial:
        depth, current, seen = 1, item, {item.pk}
        while current.parent_id is not None and current.parent_id in data.by_id:
            current = data.by_id[current.parent_id]
            depth += 1
            if current.pk in seen or depth > MAX_DEPTH:
                report.error(
                    "equipment_cycle" if current.pk in seen else "max_depth",
                    item,
                    "parent",
                    f"La jerarquía del equipo «{item.code}» tiene un ciclo o supera "
                    f"{MAX_DEPTH} niveles.",
                )
                break
            seen.add(current.pk)


def definition_problem(
    definition: EquipmentTypeCapability, value: EquipmentCapabilityValue
) -> tuple[str, str] | None:
    """(código, mensaje) si el valor no cumple su definición. Lo usan el servicio y la API."""
    label = f"La capacidad «{definition.name}»"
    if definition.data_type in NUMERIC_TYPES:
        number = value.value_number
        if number is None:
            return "capability_invalid", f"{label} exige un número."
        if definition.data_type == "integer" and number != number.to_integral_value():
            return "capability_invalid", f"{label} exige un número entero."
    elif definition.data_type == "boolean" and value.value_boolean is None:
        return "capability_invalid", f"{label} exige sí o no."
    elif definition.data_type == "text" and value.value_text is None:
        return "capability_invalid", f"{label} exige un texto."
    dimension = definition.unit_dimension_id
    unit = value.uom
    if dimension is None and unit is not None:
        return "unit_dimension", f"{label} no admite unidad."
    if dimension is not None:
        if unit is None:
            return "unit_dimension", f"{label} exige una unidad."
        if unit.dimension_id != dimension:
            return "unit_dimension", f"La unidad «{unit.code}» no corresponde a {label.lower()}."
        if not unit.is_active:
            return "inactive_unit", f"La unidad «{unit.code}» está inactiva."
    return _range_problem(definition, value, label)


def _range_problem(
    definition: EquipmentTypeCapability, value: EquipmentCapabilityValue, label: str
) -> tuple[str, str] | None:
    """Los límites están en la unidad base de la dimensión: el valor se convierte para comparar."""
    if value.value_number is None:
        return None
    unit = value.uom
    number = value.value_number
    if unit is not None and not unit.is_base:
        # Igual que el disparador de PostgreSQL. Los 9 decimales absorben el redondeo de factores como el de °F.
        number = round_half_up(to_base(number, unit), 9)
    suffix = ""
    if unit is not None:
        suffix = f" {unit.symbol}" if unit.is_base else " en la unidad base de su dimensión"
    low, high = definition.minimum_value, definition.maximum_value
    if low is not None and number < low:
        return "capability_invalid", f"{label} debe ser como mínimo {decimal_text(low)}{suffix}."
    if high is not None and number > high:
        return "capability_invalid", f"{label} debe ser como máximo {decimal_text(high)}{suffix}."
    return None


def _check_capabilities(report: Report, data: PlantData, item: Equipment) -> None:
    values = data.values.get(item.pk, {})
    for definition in data.definitions.get(item.equipment_type_id, []):
        if not definition.is_active:
            continue
        value = values.get(definition.pk)
        if value is None:
            if definition.required:
                report.error(
                    "capability_missing",
                    item,
                    definition.code,
                    f"El equipo «{item.code}» no tiene la capacidad obligatoria "
                    f"«{definition.name}».",
                )
            continue
        problem = definition_problem(definition, value)
        if problem is not None:
            report.error(problem[0], item, definition.code, f"Equipo «{item.code}»: {problem[1]}")


def _check_signal(
    report: Report, data: PlantData, signal: LogicalSignal, associated: set[tuple[UUID, UUID]]
) -> None:
    device_id = signal.device_definition_id
    if device_id is None:
        if signal.is_required_for_operation:
            report.error(
                "signal_without_device",
                signal,
                "device_definition",
                f"La señal requerida «{signal.code}» no tiene dispositivo.",
            )
    elif (signal.equipment_id, device_id) not in associated:
        report.error(
            "signal_device_not_associated",
            signal,
            "device_definition",
            f"El dispositivo de la señal «{signal.code}» no está asociado a su equipo.",
        )
    else:
        device = data.devices.get(device_id)
        if device is None or device.lifecycle_status not in PUBLISHED_DEVICES:
            add = report.error if signal.is_required_for_operation else report.warning
            add(
                "signal_device_inactive",
                signal,
                "device_definition",
                f"El dispositivo de la señal «{signal.code}» no está activo ni suspendido.",
            )
    if signal.uom is not None and not signal.uom.is_active:
        report.error(
            "inactive_unit",
            signal,
            "uom",
            f"La unidad «{signal.uom.code}» de la señal «{signal.code}» está inactiva.",
        )
    if signal.purpose == "state":
        mappings = data.mappings.get(signal.pk, [])
        if not mappings:
            report.error(
                "state_without_mappings",
                signal,
                "state_mappings",
                f"La señal de estado «{signal.code}» no tiene mapeos activos.",
            )
        seen: set[str] = set()
        for mapping in mappings:
            try:
                ok = canonical_raw_value(mapping.raw_value, signal.data_type) == mapping.raw_value
            except Exception:  # noqa: BLE001 - cualquier valor no canónico es un mapeo inválido.
                ok = False
            key = mapping.raw_value.casefold()
            if not ok or key in seen:
                report.error(
                    "state_mapping_invalid",
                    signal,
                    "state_mappings",
                    f"El mapeo «{mapping.raw_value}» de la señal «{signal.code}» está repetido o "
                    "no corresponde a su tipo de dato.",
                )
            seen.add(key)
    if signal.writable_requested:
        report.warning(
            "writable_not_enabled",
            signal,
            "writable_requested",
            f"La señal «{signal.code}» solicita escritura. No habilita escritura PLC.",
        )


def _check_device(report: Report, data: PlantData, device: DeviceDefinition) -> None:
    node = data.nodes.get(device.edge_node_id) if device.edge_node_id else None
    if device.lifecycle_status != "suspended" and (
        node is None or node.lifecycle_status != "installed"
    ):
        report.error(
            "device_without_active_node",
            device,
            "edge_node",
            f"El dispositivo «{device.code}» no tiene un nodo edge instalado.",
        )
    if device.planned_driver == "unassigned":
        report.warning(
            "driver_unassigned",
            device,
            "planned_driver",
            f"El dispositivo «{device.code}» no tiene driver previsto.",
        )
    elif not device.connection_profile_ref:
        report.warning(
            "profile_missing",
            device,
            "connection_profile_ref",
            f"El dispositivo «{device.code}» no tiene referencia de perfil.",
        )


# --- Snapshot -----------------------------------------------------------------------------------


def _ref(obj: Any) -> dict[str, str] | None:
    return None if obj is None else {"id": str(obj.pk), "code": obj.code, "name": obj.name}


def _sorted(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda item: (item.get("code", "").casefold(), item.get("id", "")))


def build_content(data: PlantData) -> dict[str, Any]:
    """Contenido publicable sin metadatos. Sin perfiles completos, actores ni datos vivos."""
    equipment = [e for e in data.equipment if e.lifecycle_status in PUBLISHED_EQUIPMENT]
    equipment_ids = {e.pk for e in equipment}
    devices = [d for d in data.devices.values() if d.lifecycle_status in PUBLISHED_DEVICES]
    device_ids = {d.pk for d in devices}
    types = {e.equipment_type_id: e.equipment_type for e in equipment}
    signals = [s for s in data.signals if s.equipment_id in equipment_ids]
    states = {
        mapping.state_definition.code: mapping.state_definition
        for signal in signals
        if signal.purpose == "state"
        for mapping in data.mappings.get(signal.pk, [])
    }
    return {
        "equipment_types": _sorted(_type_entry(kind, data) for kind in types.values()),
        "equipment": _sorted(_equipment_entry(item, data, equipment_ids) for item in equipment),
        "edge_nodes": _sorted(
            {
                "id": str(node.pk),
                "code": node.code,
                "name": node.name,
                "description": node.description,
                "installation_key": str(node.installation_key),
                "location_description": node.location_description,
                "lifecycle_status": node.lifecycle_status,
            }
            for node in data.nodes.values()
            if node.lifecycle_status != "retired"
        ),
        "devices": _sorted(
            {
                "id": str(device.pk),
                "code": device.code,
                "name": device.name,
                "description": device.description,
                "edge_node_id": str(device.edge_node_id) if device.edge_node_id else None,
                "planned_driver": device.planned_driver,
                "enabled_requested": device.enabled_requested,
                "lifecycle_status": device.lifecycle_status,
                "profile": {
                    "configured": bool(device.connection_profile_ref),
                    "reference": redacted_profile(device.connection_profile_ref),
                    "revision": device.profile_revision,
                },
            }
            for device in devices
        ),
        "associations": sorted(
            (
                {
                    "id": str(item.pk),
                    "equipment_id": str(item.equipment_id),
                    "device_id": str(item.device_id),
                    "role": item.role,
                }
                for item in data.associations
                if item.equipment_id in equipment_ids and item.device_id in device_ids
            ),
            key=lambda item: (item["equipment_id"], item["device_id"], item["role"]),
        ),
        "signals": _sorted(_signal_entry(signal, data, device_ids) for signal in signals),
        "states": [
            {"code": state.code, "name": state.name, "category": state.category}
            for _, state in sorted(states.items())
        ],
    }


def _type_entry(kind: Any, data: PlantData) -> dict[str, Any]:
    return {
        "id": str(kind.pk),
        "code": kind.code,
        "name": kind.name,
        "description": kind.description,
        "capabilities": [
            {
                "id": str(item.pk),
                "code": item.code,
                "name": item.name,
                "data_type": item.data_type,
                "unit_dimension": item.unit_dimension.code if item.unit_dimension else None,
                "required": item.required,
                "minimum_value": decimal_text(item.minimum_value),
                "maximum_value": decimal_text(item.maximum_value),
                "sort_order": item.sort_order,
            }
            for item in data.definitions.get(kind.pk, [])
            if item.is_active
        ],
    }


def _equipment_entry(item: Equipment, data: PlantData, included: set[UUID]) -> dict[str, Any]:
    values = data.values.get(item.pk, {})
    capabilities = []
    for definition in data.definitions.get(item.equipment_type_id, []):
        value = values.get(definition.pk)
        if value is not None and definition.is_active:
            capabilities.append(
                {
                    "definition_id": str(definition.pk),
                    "code": definition.code,
                    "value": capability_value(value),
                    "unit": value.uom.code if value.uom else None,
                }
            )
    return {
        "id": str(item.pk),
        "code": item.code,
        "name": item.name,
        "description": item.description,
        "equipment_type_id": str(item.equipment_type_id),
        "area": _ref(item.area),
        "line": _ref(item.line),
        "parent_id": str(item.parent_id) if item.parent_id in included else None,
        "criticality": item.criticality,
        "lifecycle_status": item.lifecycle_status,
        "manufacturer": item.manufacturer,
        "model": item.model,
        "serial_number": item.serial_number,
        "asset_tag": item.asset_tag,
        "installation_date": (
            item.installation_date.isoformat() if item.installation_date else None
        ),
        "capabilities": capabilities,
    }


def _signal_entry(signal: LogicalSignal, data: PlantData, device_ids: set[UUID]) -> dict[str, Any]:
    device_id = signal.device_definition_id
    return {
        "id": str(signal.pk),
        "code": signal.code,
        "name": signal.name,
        "description": signal.description,
        "equipment_id": str(signal.equipment_id),
        "purpose": signal.purpose,
        "data_type": signal.data_type,
        "unit": signal.uom.code if signal.uom else None,
        "dimensionless_reason": signal.dimensionless_reason,
        "device_id": str(device_id) if device_id in device_ids else None,
        "is_required_for_operation": signal.is_required_for_operation,
        "writable_requested": signal.writable_requested,
        "effective_writable": signal.effective_writable,
        "state_mappings": [
            {
                "raw_value": mapping.raw_value,
                "state": mapping.state_definition.code,
                "label": mapping.label,
            }
            for mapping in data.mappings.get(signal.pk, [])
        ]
        if signal.purpose == "state"
        else [],
    }


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(snapshot: dict[str, Any], plant: Plant) -> str:
    """SHA-256 del contenido más el esquema y la planta, sin versión ni fecha de generación."""
    content = {key: snapshot[key] for key in SECTIONS}
    content["metadata"] = {"schema_version": SCHEMA_VERSION, "plant_id": str(plant.pk)}
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()


def build_snapshot(
    content: dict[str, Any], plant: Plant, version: int, generated_at: datetime
) -> dict[str, Any]:
    return {
        "metadata": {
            "schema_version": SCHEMA_VERSION,
            "plant_id": str(plant.pk),
            "version": version,
            "generated_at": generated_at.isoformat(),
        },
        **content,
    }


# --- Comparación --------------------------------------------------------------------------------


def compare(base: dict[str, Any] | None, target: dict[str, Any]) -> dict[str, Any]:
    """Altas, bajas y cambios por sección, de ``base`` a ``target``."""
    sections: dict[str, Any] = {}
    totals = {"added": 0, "removed": 0, "changed": 0}
    for name in SECTIONS:
        before = _index(name, (base or {}).get(name, []))
        after = _index(name, target.get(name, []))
        added = [_label(after[key]) for key in after if key not in before]
        removed = [_label(before[key]) for key in before if key not in after]
        changed = []
        for key, item in after.items():
            previous = before.get(key)
            if previous is None or previous == item:
                continue
            changed.append(
                {
                    **_label(item),
                    "changes": {
                        field_name: {
                            "before": previous.get(field_name),
                            "after": item.get(field_name),
                        }
                        for field_name in sorted(set(previous) | set(item))
                        if previous.get(field_name) != item.get(field_name)
                    },
                }
            )
        sections[name] = {"added": added, "removed": removed, "changed": changed}
        totals["added"] += len(added)
        totals["removed"] += len(removed)
        totals["changed"] += len(changed)
    return {"totals": totals, "sections": sections}


def _index(section: str, items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    key = "code" if section == "states" else "id"
    return {item[key]: item for item in items}


def _label(item: dict[str, Any]) -> dict[str, Any]:
    if "role" in item:
        return {
            "id": item["id"],
            "code": item["role"],
            "name": "",
            "equipment_id": item["equipment_id"],
            "device_id": item["device_id"],
        }
    return {"id": item.get("id", item["code"]), "code": item["code"], "name": item["name"]}
