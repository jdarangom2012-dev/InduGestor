"""Contenido canónico y ``content_hash`` de una versión (SPRINT-05 §A5.1).

``content_hash`` = SHA-256 en hexadecimal minúsculo de un JSON canónico en UTF-8: claves
ordenadas, sin espacios, nulos escritos como ``null``, decimales como texto sin exponente con la
escala fija de su campo (6), UUID en minúsculas y listas en el orden indicado.

Incluye todos los datos productivos: esquema, receta (código, producto, tipo), política copiada,
cabecera productiva, componentes por número de línea, parámetros por código y adjuntos
vinculantes por SHA-256. Excluye identificadores de la versión y de sus filas, número, estado,
actores, fechas técnicas, vigencia, auditoría, adjuntos no vinculantes y el propio hash.

Si este contenido cambia, ``HASH_SCHEMA`` aumenta: un hash guardado nunca se recalcula con otro
esquema.
"""

import hashlib
import json
from decimal import Decimal
from typing import Any

from .models import HASH_SCHEMA, QTY_PLACES, RecipeVersion

_SCALE = Decimal(1).scaleb(-QTY_PLACES)


def fixed(value: Decimal | int | str | None) -> str | None:
    """Decimal con la escala fija de los campos de la receta (6), sin exponente."""
    if value is None:
        return None
    return format(Decimal(value).quantize(_SCALE), "f")


def canonical_content(version: RecipeVersion, policy: dict[str, Any]) -> dict[str, Any]:
    recipe = version.recipe
    components = version.components.select_related("material", "uom").order_by("line_no")
    parameters = version.parameters.select_related("equipment_type", "uom").order_by("code")
    attachments = version.attachments.filter(is_binding=True).order_by("sha256")
    return {
        "hash_schema": HASH_SCHEMA,
        "recipe": {
            "code": recipe.code,
            "product": {"id": str(recipe.product_id).lower(), "code": recipe.product.code},
            "recipe_type": recipe.recipe_type.code,
        },
        "policy": policy,
        "version": {
            "base_quantity": fixed(version.base_quantity),
            "base_uom": version.base_uom.code,
            "expected_yield_percent": fixed(version.expected_yield_percent),
            "min_scale_quantity": fixed(version.min_scale_quantity),
            "max_scale_quantity": fixed(version.max_scale_quantity),
        },
        "components": [
            {
                "line_no": item.line_no,
                "sequence": item.sequence,
                "phase": item.phase,
                "material": {"id": str(item.material_id).lower(), "code": item.material.code},
                "quantity": fixed(item.quantity),
                "uom": item.uom.code,
                "tolerance_mode": item.tolerance_mode,
                "lower_tolerance": fixed(item.lower_tolerance),
                "upper_tolerance": fixed(item.upper_tolerance),
                "optional": item.optional,
                "is_balance": item.is_balance,
            }
            for item in components
        ],
        "parameters": [
            {
                "code": item.code,
                "equipment_type": item.equipment_type.code if item.equipment_type else None,
                "target": fixed(item.target),
                "min": fixed(item.min_value),
                "max": fixed(item.max_value),
                "uom": item.uom.code if item.uom else None,
            }
            for item in parameters
        ],
        "binding_attachments": [
            {"sha256": item.sha256, "document_type": item.document_type} for item in attachments
        ],
    }


def canonical_bytes(content: dict[str, Any]) -> bytes:
    return json.dumps(
        content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def content_hash(version: RecipeVersion, policy: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(canonical_content(version, policy))).hexdigest()
