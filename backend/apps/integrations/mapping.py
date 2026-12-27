"""Contratos v1 y mapeos declarativos (decisión 7).

Un mapeo traduce el mensaje externo al contrato interno de su tipo. Es **solo datos**: rutas de
origen, valores por defecto y transformaciones de una lista cerrada. Nunca se evalúa código.

Definición::

    {
      "fields": {"<campo interno>": {"source": "a.b", "transforms": [...], "default": ...}},
      "lines": {"source": "items", "fields": {...}}      # solo órdenes (componentes)
    }

Transformaciones permitidas:

- ``"trim"``, ``"upper"``, ``"lower"``.
- ``{"decimal": ","}``: separador decimal (quita el separador de miles contrario).
- ``{"date": "%d/%m/%Y %H:%M", "tz": "America/Bogota"}``: fecha del texto a ISO-8601 con zona.
- ``{"code_map": "unit"}``: equivalencia de códigos del Sprint 06 (unidad, planta, línea, tipo de
  orden, receta o ubicación) para el sistema de la integración. Devuelve el código interno.
- ``{"map": {"A": "running", "P": "stopped"}}``: tabla fija de valores (por ejemplo estados).

Sin mapeo publicado, el mensaje ya viene en el contrato interno (mismo nombre de campo).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import MessageType

SOURCE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}(\.[A-Za-z_][A-Za-z0-9_-]{0,63}){0,4}$")
MAX_TRANSFORMS = 8
MAX_MAP_ENTRIES = 200
VALUE_MAX = 500

# Contrato v1: campo interno → obligatorio.
CONTRACTS: dict[str, dict[str, bool]] = {
    MessageType.ORDER: {
        "external_no": True,
        "plant_code": True,
        "product_code": True,
        "quantity": True,
        "uom": True,
        "line_code": False,
        "planned_start": False,
        "planned_end": False,
        "priority": False,
        "external_type": False,
    },
    MessageType.MATERIAL: {
        "code": True,
        "name": True,
        "base_uom": True,
        "material_type": True,
        "description": False,
        "active": False,
    },
    MessageType.PRODUCT: {
        "code": True,
        "name": True,
        "base_uom": True,
        "description": False,
        "active": False,
    },
    MessageType.SCADA_STATE: {
        "event_id": True,
        "line_code": True,
        "equipment_code": False,
        "state": True,
        "started_at": True,
        "ended_at": False,
    },
    MessageType.SCADA_ALARM: {
        "alarm_code": True,
        "text": True,
        "severity": False,
        "line_code": False,
        "equipment_code": False,
        "active": True,
        "occurred_at": True,
    },
}
LINE_CONTRACT = {"material_code": True, "quantity": True, "uom": True, "position": False}
LINES_FIELD = "components"
CODE_MAP_KINDS = ("unit", "plant", "line", "order_type", "recipe", "storage_location")


class MappingError(Exception):
    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("mapping")
        self.errors = errors


def error(field: str, code: str, message: str) -> dict[str, str]:
    return {"field": field[:100], "code": code, "message": message[:VALUE_MAX]}


# Validación de la definición -----------------------------------------------------------------


def _check_transform(path: str, item: Any, problems: list[str]) -> None:
    if item in ("trim", "upper", "lower"):
        return
    if not isinstance(item, dict) or len(item) == 0:
        problems.append(f"{path}: transformación no permitida.")
        return
    keys = set(item)
    if keys == {"decimal"} and item["decimal"] in (",", "."):
        return
    if keys <= {"date", "tz"} and "date" in keys and isinstance(item["date"], str):
        if not 2 <= len(item["date"]) <= 40 or "%" not in item["date"]:
            problems.append(f"{path}: formato de fecha no válido.")
        if "tz" in item:
            try:
                ZoneInfo(str(item["tz"]))
            except ZoneInfoNotFoundError, ValueError:
                problems.append(f"{path}: zona horaria desconocida.")
        return
    if keys == {"code_map"} and item["code_map"] in CODE_MAP_KINDS:
        return
    if keys == {"map"} and isinstance(item["map"], dict):
        entries = item["map"]
        if not 1 <= len(entries) <= MAX_MAP_ENTRIES or not all(
            isinstance(k, str) and isinstance(v, str | int | bool) for k, v in entries.items()
        ):
            problems.append(f"{path}: la tabla de valores debe tener de 1 a 200 textos.")
        return
    problems.append(f"{path}: transformación no permitida.")


def _check_fields(prefix: str, fields: Any, contract: dict[str, bool], problems: list[str]) -> None:
    if not isinstance(fields, dict) or not fields:
        problems.append(f"{prefix}: indica al menos un campo.")
        return
    for name, rule in fields.items():
        path = f"{prefix}.{name}"
        if name not in contract:
            problems.append(f"{path}: campo interno desconocido.")
            continue
        if not isinstance(rule, dict) or not set(rule) <= {"source", "transforms", "default"}:
            problems.append(f"{path}: usa source, transforms y default.")
            continue
        source = rule.get("source")
        if source is None and "default" not in rule:
            problems.append(f"{path}: indica source o default.")
        if source is not None and (not isinstance(source, str) or not SOURCE_RE.match(source)):
            problems.append(f"{path}: ruta de origen no válida.")
        default = rule.get("default")
        if default is not None and not isinstance(default, str | int | bool):
            problems.append(f"{path}: el valor por defecto es texto, número o sí/no.")
        transforms = rule.get("transforms", [])
        if not isinstance(transforms, list) or len(transforms) > MAX_TRANSFORMS:
            problems.append(f"{path}: hasta {MAX_TRANSFORMS} transformaciones.")
            continue
        for index, item in enumerate(transforms):
            _check_transform(f"{path}.transforms[{index}]", item, problems)
    for name, required in contract.items():
        if required and name not in fields:
            problems.append(f"{prefix}.{name}: el campo es obligatorio en el contrato.")


def validate_definition(message_type: str, definition: Any) -> list[str]:
    """Problemas de la definición (vacío si es válida)."""
    problems: list[str] = []
    contract = CONTRACTS.get(message_type)
    if contract is None:
        return ["Tipo de mensaje sin mapeo de entrada."]
    if not isinstance(definition, dict) or not set(definition) <= {"fields", "lines"}:
        return ["La definición tiene fields y, en órdenes, lines."]
    _check_fields("fields", definition.get("fields"), contract, problems)
    lines = definition.get("lines")
    if lines is not None:
        if message_type != MessageType.ORDER:
            problems.append("lines: solo las órdenes tienen componentes.")
        elif not isinstance(lines, dict) or not set(lines) <= {"source", "fields"}:
            problems.append("lines: usa source y fields.")
        else:
            source = lines.get("source")
            if not isinstance(source, str) or not SOURCE_RE.match(source):
                problems.append("lines.source: ruta de origen no válida.")
            _check_fields("lines.fields", lines.get("fields"), LINE_CONTRACT, problems)
    return problems[:50]


# Aplicación ----------------------------------------------------------------------------------


def _get(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


class Resolver:
    """Resuelve equivalencias de códigos (``imports.CodeMapping``) para un sistema."""

    def __init__(self, company_id: Any, system: str) -> None:
        self.company_id = company_id
        self.system = system
        self._cache: dict[tuple[str, str], str | None] = {}

    def code(self, kind: str, external: str) -> str | None:
        key = (kind, external)
        if key not in self._cache:
            self._cache[key] = self._lookup(kind, external)
        return self._cache[key]

    def _lookup(self, kind: str, external: str) -> str | None:
        from apps.catalog.models import UnitOfMeasure
        from apps.imports.models import CodeMapping
        from apps.inventory.models import StorageLocation
        from apps.organization.models import Plant, ProductionLine
        from apps.recipes.models import Recipe

        mapping = CodeMapping.objects.filter(
            company_id=self.company_id,
            system__iexact=self.system,
            kind=kind,
            external_code=external,
            is_active=True,
        ).first()
        if mapping is None:
            return None
        if kind == "order_type":
            return mapping.internal_value
        model = {
            "unit": UnitOfMeasure,
            "plant": Plant,
            "line": ProductionLine,
            "recipe": Recipe,
            "storage_location": StorageLocation,
        }[kind]
        target = model.objects.filter(pk=mapping.internal_id).values_list("code", flat=True).first()
        return target


def _apply_transform(value: Any, item: Any, field: str, resolver: Resolver) -> Any:
    if value is None:
        return None
    if item == "trim":
        return str(value).strip()
    if item == "upper":
        return str(value).upper()
    if item == "lower":
        return str(value).lower()
    if "decimal" in item:
        text = str(value).strip().replace(" ", "")
        if item["decimal"] == ",":
            return text.replace(".", "").replace(",", ".")
        return text.replace(",", "")
    if "date" in item:
        try:
            moment = datetime.strptime(str(value).strip(), item["date"])
        except ValueError:
            raise MappingError(
                [error(field, "invalid_date", f"La fecha no tiene el formato {item['date']}.")]
            ) from None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=ZoneInfo(item.get("tz", "UTC")))
        return moment.isoformat()
    if "code_map" in item:
        found = resolver.code(item["code_map"], str(value))
        if found is None:
            raise MappingError(
                [
                    error(
                        field,
                        "unknown_code",
                        f"El código «{str(value)[:60]}» no tiene equivalencia "
                        f"({item['code_map']}) para este sistema.",
                    )
                ]
            )
        return found
    if "map" in item:
        key = str(value)
        if key not in item["map"]:
            raise MappingError(
                [error(field, "unknown_code", f"El valor «{key[:60]}» no está en la tabla.")]
            )
        return item["map"][key]
    return value  # pragma: no cover - la definición ya se validó


def _map_fields(
    source: dict[str, Any], rules: dict[str, Any], prefix: str, resolver: Resolver
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    result: dict[str, Any] = {}
    problems: list[dict[str, str]] = []
    for name, rule in rules.items():
        value = _get(source, rule["source"]) if rule.get("source") else None
        if value in (None, "") and "default" in rule:
            value = rule["default"]
        try:
            for item in rule.get("transforms", []):
                value = _apply_transform(value, item, f"{prefix}{name}", resolver)
        except MappingError as exc:
            problems.extend(exc.errors)
            continue
        if value is not None:
            result[name] = value
    return result, problems


def identity(message_type: str) -> dict[str, Any]:
    """Mapeo implícito: el mensaje ya trae los campos del contrato."""
    contract = CONTRACTS[message_type]
    definition: dict[str, Any] = {"fields": {name: {"source": name} for name in contract}}
    if message_type == MessageType.ORDER:
        definition["lines"] = {
            "source": LINES_FIELD,
            "fields": {name: {"source": name} for name in LINE_CONTRACT},
        }
    return definition


def apply(
    message_type: str, definition: dict[str, Any] | None, data: dict[str, Any], resolver: Resolver
) -> tuple[dict[str, Any], list[dict[str, str]], list[str]]:
    """Devuelve (contrato interno, errores, campos externos ignorados)."""
    definition = definition or identity(message_type)
    mapped, problems = _map_fields(data, definition["fields"], "", resolver)
    used = {
        rule["source"].split(".")[0] for rule in definition["fields"].values() if rule.get("source")
    }
    lines = definition.get("lines")
    if lines:
        used.add(lines["source"].split(".")[0])
        raw_lines = _get(data, lines["source"])
        if raw_lines is None:
            raw_lines = []
        if not isinstance(raw_lines, list):
            problems.append(error(LINES_FIELD, "invalid", "Los componentes son una lista."))
            raw_lines = []
        components = []
        for index, row in enumerate(raw_lines[:500]):
            if not isinstance(row, dict):
                problems.append(error(f"{LINES_FIELD}[{index}]", "invalid", "Fila no válida."))
                continue
            item, row_problems = _map_fields(
                row, lines["fields"], f"{LINES_FIELD}[{index}].", resolver
            )
            problems.extend(row_problems)
            components.append(item)
        if len(raw_lines) > 500:
            problems.append(
                error(LINES_FIELD, "too_many", "Una orden admite hasta 500 componentes.")
            )
        mapped[LINES_FIELD] = components
    ignored = sorted(key for key in data if key not in used)[:50]
    return mapped, problems, ignored
