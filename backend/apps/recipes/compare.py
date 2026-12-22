"""Comparador de versiones: cabecera, líneas por número, totales por material, parámetros y adjuntos.

Compara el contenido productivo (el mismo del hash) y la vigencia. No interpreta las diferencias:
qué hacer con ellas lo decide el usuario o, para las órdenes, el Sprint 06.
"""

from decimal import Decimal
from typing import Any

from .hashing import fixed
from .models import RecipeVersion
from .scaling import to_unit

LINE_FIELDS = (
    "sequence",
    "phase",
    "material",
    "quantity",
    "uom",
    "tolerance_mode",
    "lower_tolerance",
    "upper_tolerance",
    "optional",
    "is_balance",
)
HEADER_FIELDS = (
    "base_quantity",
    "base_uom",
    "expected_yield_percent",
    "min_scale_quantity",
    "max_scale_quantity",
    "effective_from",
    "effective_to",
)


def _header(version: RecipeVersion) -> dict[str, Any]:
    return {
        "base_quantity": fixed(version.base_quantity),
        "base_uom": version.base_uom.code,
        "expected_yield_percent": fixed(version.expected_yield_percent),
        "min_scale_quantity": fixed(version.min_scale_quantity),
        "max_scale_quantity": fixed(version.max_scale_quantity),
        "effective_from": version.effective_from.isoformat(),
        "effective_to": version.effective_to.isoformat() if version.effective_to else None,
    }


def _lines(version: RecipeVersion) -> dict[int, dict[str, Any]]:
    result = {}
    for item in version.components.select_related("material", "uom").order_by("line_no"):
        result[item.line_no] = {
            "sequence": item.sequence,
            "phase": item.phase,
            "material": item.material.code,
            "material_name": item.material.name,
            "quantity": fixed(item.quantity),
            "uom": item.uom.code,
            "tolerance_mode": item.tolerance_mode,
            "lower_tolerance": fixed(item.lower_tolerance),
            "upper_tolerance": fixed(item.upper_tolerance),
            "optional": item.optional,
            "is_balance": item.is_balance,
        }
    return result


def _materials(version: RecipeVersion) -> dict[str, dict[str, Any]]:
    """Cantidad total por material en la unidad base de la versión."""
    totals: dict[str, dict[str, Any]] = {}
    for item in version.components.select_related("material", "uom"):
        entry = totals.setdefault(
            item.material.code,
            {"name": item.material.name, "quantity": Decimal(0), "lines": 0},
        )
        entry["quantity"] += to_unit(item.quantity, item.uom, version.base_uom)
        entry["lines"] += 1
    return totals


def _parameters(version: RecipeVersion) -> dict[str, dict[str, Any]]:
    return {
        item.code.upper(): {
            "name": item.name,
            "equipment_type": item.equipment_type.code if item.equipment_type else None,
            "target": fixed(item.target),
            "min": fixed(item.min_value),
            "max": fixed(item.max_value),
            "uom": item.uom.code if item.uom else None,
        }
        for item in version.parameters.select_related("equipment_type", "uom")
    }


def _attachments(version: RecipeVersion) -> dict[str, dict[str, Any]]:
    return {
        item.sha256: {
            "file_name": item.file_name,
            "document_type": item.document_type,
            "is_binding": item.is_binding,
        }
        for item in version.attachments.all()
    }


def _diff_maps(
    left: dict[Any, dict[str, Any]], right: dict[Any, dict[str, Any]], key_name: str
) -> list[dict[str, Any]]:
    rows = []
    for key in sorted(set(left) | set(right), key=lambda value: (str(type(value)), value)):
        a, b = left.get(key), right.get(key)
        if a is None:
            rows.append(
                {key_name: key, "change": "added", "before": None, "after": b, "fields": []}
            )
        elif b is None:
            rows.append(
                {key_name: key, "change": "removed", "before": a, "after": None, "fields": []}
            )
        else:
            fields = sorted(name for name in set(a) | set(b) if a.get(name) != b.get(name))
            rows.append(
                {
                    key_name: key,
                    "change": "changed" if fields else "unchanged",
                    "before": a,
                    "after": b,
                    "fields": fields,
                }
            )
    return rows


def compare(base: RecipeVersion, other: RecipeVersion) -> dict[str, Any]:
    left_header, right_header = _header(base), _header(other)
    header = [
        {"field": name, "before": left_header[name], "after": right_header[name]}
        for name in HEADER_FIELDS
        if left_header[name] != right_header[name]
    ]
    left_materials, right_materials = _materials(base), _materials(other)
    for table in (left_materials, right_materials):
        for entry in table.values():
            entry["quantity"] = fixed(entry["quantity"])
    lines = _diff_maps(_lines(base), _lines(other), "line_no")
    materials = _diff_maps(left_materials, right_materials, "material")
    parameters = _diff_maps(_parameters(base), _parameters(other), "code")
    attachments = _diff_maps(_attachments(base), _attachments(other), "sha256")
    changed = lambda rows: sum(1 for row in rows if row["change"] != "unchanged")
    return {
        "same_content": bool(
            base.content_hash and other.content_hash and base.content_hash == other.content_hash
        ),
        "summary": {
            "header": len(header),
            "lines": changed(lines),
            "materials": changed(materials),
            "parameters": changed(parameters),
            "attachments": changed(attachments),
        },
        "header": header,
        "lines": lines,
        "materials": materials,
        "parameters": parameters,
        "attachments": attachments,
    }
