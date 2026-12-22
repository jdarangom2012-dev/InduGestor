"""Dependencias que impiden cambiar la unidad base de un material o producto.

Los módulos futuros (recetas aprobadas, órdenes, lotes, existencias, movimientos, históricos
productivos) registran aquí una función que cuenta sus registros que usan el elemento. Si
alguna devuelve un número mayor que cero, la unidad base ya no puede cambiar: las cantidades
históricas nunca se convierten en silencio.

Códigos alternos, auditoría e importaciones no bloquean por sí solos.

Uso desde otro módulo (en su ``AppConfig.ready``)::

    from apps.catalog.dependencies import register_base_uom_dependency
    register_base_uom_dependency("approved_recipes", lambda item: Recipe.objects.filter(...).count())
"""

from collections.abc import Callable
from typing import Any

Checker = Callable[[Any], int]

_CHECKERS: dict[str, Checker] = {}


def register_base_uom_dependency(name: str, checker: Checker) -> None:
    _CHECKERS[name] = checker


def unregister_base_uom_dependency(name: str) -> None:
    _CHECKERS.pop(name, None)


def protected_dependencies(item: Any) -> dict[str, int]:
    """Dependencias protegidas del material o producto (solo las que tienen registros)."""
    found: dict[str, int] = {}
    for name, checker in _CHECKERS.items():
        count = checker(item)
        if count:
            found[name] = count
    return found


# --- Uso de unidades por otros módulos ----------------------------------------------------------

_UNIT_USAGE: dict[str, Checker] = {}


def register_unit_usage(name: str, counter: Checker) -> None:
    """Cuenta registros de otro módulo que usan una unidad (bloquean su código y conversión)."""
    _UNIT_USAGE[name] = counter


def external_unit_usage(unit: Any) -> int:
    return sum(counter(unit) for counter in _UNIT_USAGE.values())


def can_change_base_uom(item: Any) -> bool:
    return not protected_dependencies(item)
