"""Reglas de contenido de una versión.

- ``line_errors``: reglas de cada línea que se exigen siempre al guardar el borrador.
- ``issues``: todo lo que impide enviar o aprobar (incluye la suma y los repetidos según la
  política, que un borrador incompleto todavía puede incumplir).
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .models import RecipeComponent, RecipeVersion, SumRule, ToleranceMode
from .scaling import q, sum_tolerance, to_unit


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    line_no: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "line_no": self.line_no}


def line_errors(version: RecipeVersion, item: RecipeComponent) -> list[Issue]:
    """Reglas por línea: unidad convertible, material y unidad activos, tolerancias coherentes."""
    found: list[Issue] = []
    line = item.line_no
    if not item.material.is_active:
        found.append(
            Issue("inactive_material", f"El material {item.material.code} está inactivo.", line)
        )
    if not item.uom.is_active:
        found.append(Issue("inactive_unit", f"La unidad {item.uom.code} está inactiva.", line))
    if item.uom.dimension_id != version.base_uom.dimension_id:
        found.append(
            Issue(
                "uom_not_convertible",
                f"La unidad {item.uom.code} no se convierte a la unidad base de la versión.",
                line,
            )
        )
    if item.uom.dimension_id != item.material.base_uom.dimension_id:
        found.append(
            Issue(
                "uom_not_convertible",
                f"La unidad {item.uom.code} no se convierte a la unidad del material.",
                line,
            )
        )
    if item.quantity <= 0:
        found.append(Issue("invalid_quantity", "La cantidad debe ser mayor que cero.", line))
    if item.lower_tolerance < 0 or item.upper_tolerance < 0:
        found.append(Issue("invalid_tolerance", "Las tolerancias no pueden ser negativas.", line))
    elif item.tolerance_mode == ToleranceMode.PERCENTAGE and (
        item.lower_tolerance > 100 or item.upper_tolerance > 100
    ):
        found.append(Issue("invalid_tolerance", "Una tolerancia porcentual no supera 100.", line))
    elif item.tolerance_mode == ToleranceMode.ABSOLUTE and item.lower_tolerance > item.quantity:
        found.append(
            Issue(
                "invalid_tolerance",
                "La tolerancia inferior absoluta no puede superar la cantidad.",
                line,
            )
        )
    return found


def structure_errors(items: list[RecipeComponent], policy: dict[str, Any]) -> list[Issue]:
    """Reglas entre líneas: balance único, líneas distinguibles y repetidos según política."""
    found: list[Issue] = []
    balance = [item.line_no for item in items if item.is_balance]
    if len(balance) > 1:
        found.append(
            Issue("multiple_balance_lines", "Solo una línea puede ser de balance.", balance[1])
        )
    seen_lines: set[int] = set()
    seen_keys: set[tuple[Any, str, int]] = set()
    by_material: dict[Any, int] = {}
    for item in items:
        if item.line_no in seen_lines:
            found.append(Issue("duplicate_line", "El número de línea se repite.", item.line_no))
        seen_lines.add(item.line_no)
        key = (item.material_id, item.phase.lower(), item.sequence)
        if key in seen_keys:
            found.append(
                Issue(
                    "indistinguishable_lines",
                    "Dos líneas con el mismo material, fase y secuencia no se distinguen.",
                    item.line_no,
                )
            )
        seen_keys.add(key)
        if item.material_id in by_material and not policy["allow_repeated_materials"]:
            found.append(
                Issue(
                    "repeated_material",
                    f"El tipo de receta no permite repetir el material {item.material.code}.",
                    item.line_no,
                )
            )
        by_material.setdefault(item.material_id, item.line_no)
    return found


def total(version: RecipeVersion, items: list[RecipeComponent]) -> Decimal:
    return q(
        sum(
            (
                to_unit(item.quantity, item.uom, version.base_uom)
                for item in items
                if item.uom.dimension_id == version.base_uom.dimension_id
            ),
            Decimal(0),
        )
    )


def issues(
    version: RecipeVersion, items: list[RecipeComponent], policy: dict[str, Any]
) -> list[Issue]:
    recipe = version.recipe
    found: list[Issue] = []
    if not recipe.is_active:
        found.append(Issue("inactive_recipe", "La receta está inactiva."))
    if not recipe.recipe_type.is_active:
        found.append(Issue("inactive_recipe_type", "El tipo de receta está inactivo."))
    if not recipe.product.is_active:
        found.append(Issue("inactive_product", "El producto de la receta está inactivo."))
    if not version.base_uom.is_active:
        found.append(Issue("inactive_unit", "La unidad base de la versión está inactiva."))
    if not items:
        found.append(Issue("no_components", "La versión no tiene componentes."))
    for item in items:
        found.extend(line_errors(version, item))
    found.extend(structure_errors(items, policy))
    if items and policy["sum_rule"] == SumRule.EQUAL_BASE:
        current = total(version, items)
        tolerance = q(sum_tolerance_from(policy, version.base_quantity))
        if abs(current - version.base_quantity) > tolerance:
            found.append(
                Issue(
                    "sum_out_of_tolerance",
                    f"Los componentes suman {current} {version.base_uom.code} y la cantidad base es "
                    f"{q(version.base_quantity)} (tolerancia {tolerance}).",
                )
            )
    for parameter in version.parameters.select_related("equipment_type", "uom"):
        if parameter.equipment_type is not None and not parameter.equipment_type.is_active:
            found.append(
                Issue(
                    "inactive_equipment_type",
                    f"El tipo de equipo del parámetro {parameter.code} está inactivo.",
                )
            )
        if parameter.uom is not None and not parameter.uom.is_active:
            found.append(
                Issue("inactive_unit", f"La unidad del parámetro {parameter.code} está inactiva.")
            )
    return found


def sum_tolerance_from(policy: dict[str, Any], quantity: Decimal) -> Decimal:
    return quantity * Decimal(str(policy["sum_tolerance_percent"])) / 100


__all__ = ["Issue", "issues", "line_errors", "structure_errors", "sum_tolerance", "total"]
