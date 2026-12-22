"""Escalado proporcional, determinista y en ``Decimal`` (SPRINT-05 §A4).

- Factor = cantidad pedida / cantidad base, ambas en la unidad base de la versión.
- Cantidad exacta de la línea = cantidad de la línea × factor (contexto de 50 dígitos), con 6
  decimales internos; la cantidad entregada se redondea (``ROUND_HALF_UP``) a los decimales de la
  unidad de la línea (Sprint 03), con un máximo de 6.
- Residuo = suma exacta − suma redondeada, en la unidad base de la versión.
- Con línea de balance, el residuo se suma o resta solo a esa línea; si queda ≤ 0 o fuera de su
  tolerancia, el escalado se bloquea. Sin ella, un residuo fuera de la tolerancia de suma bloquea
  el escalado (``rounding_residual_out_of_tolerance``). Nunca se reparte en otras líneas.
- El rendimiento esperado no interviene. Escalar no modifica la versión.

Todas las unidades de las líneas son de la dimensión de la unidad base de la versión (P12), y las
cantidades se convierten solo con su factor (las dimensiones de masa y volumen no tienen offset).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Any

from apps.catalog.models import UnitOfMeasure

from .models import QTY_PLACES, RecipeComponent, RecipeVersion, ToleranceMode

_CONTEXT = Context(prec=50)
_INTERNAL = Decimal(1).scaleb(-QTY_PLACES)
FACTOR_PLACES = 12
PERCENT_PLACES = 4


class ScaleError(Exception):
    def __init__(self, code: str, message: str, field: str = "quantity", **data: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.data = data


def q(value: Decimal, places: int = QTY_PLACES) -> Decimal:
    with localcontext(_CONTEXT):
        return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def to_unit(value: Decimal, source: UnitOfMeasure, target: UnitOfMeasure) -> Decimal:
    """Convierte una cantidad entre unidades de la misma dimensión (solo factor)."""
    if source.pk == target.pk:
        return value
    with localcontext(_CONTEXT):
        return value * source.factor / target.factor


def line_decimals(unit: UnitOfMeasure) -> int:
    return min(unit.display_decimals, QTY_PLACES)


def tolerance_limits(
    mode: str, lower: Decimal, upper: Decimal, quantity: Decimal
) -> tuple[Decimal, Decimal]:
    """Desviación permitida (por debajo, por encima) en la unidad de la línea."""
    if mode == ToleranceMode.PERCENTAGE:
        with localcontext(_CONTEXT):
            return quantity * lower / 100, quantity * upper / 100
    return lower, upper


@dataclass
class ScaledLine:
    component: RecipeComponent
    exact: Decimal
    quantity: Decimal
    adjustment: Decimal = Decimal(0)
    lower_limit: Decimal = Decimal(0)
    upper_limit: Decimal = Decimal(0)


@dataclass
class ScaleResult:
    version: RecipeVersion
    requested: Decimal
    requested_uom: UnitOfMeasure
    quantity: Decimal  # en la unidad base de la versión
    factor: Decimal
    lines: list[ScaledLine] = field(default_factory=list)
    exact_total: Decimal = Decimal(0)
    total: Decimal = Decimal(0)
    residual: Decimal = Decimal(0)
    residual_tolerance: Decimal = Decimal(0)
    balance_line: int | None = None


def sum_tolerance(version: RecipeVersion, quantity: Decimal) -> Decimal:
    """Tolerancia de suma en la unidad base: % de la política sobre ``quantity``."""
    policy = version.policy_snapshot or version.recipe.recipe_type.policy()
    percent = Decimal(str(policy["sum_tolerance_percent"]))
    with localcontext(_CONTEXT):
        return quantity * percent / 100


def scale(
    version: RecipeVersion,
    components: list[RecipeComponent],
    requested: Decimal,
    unit: UnitOfMeasure,
) -> ScaleResult:
    base_uom = version.base_uom
    if requested <= 0:
        raise ScaleError("invalid_quantity", "La cantidad pedida debe ser mayor que cero.")
    if unit.dimension_id != base_uom.dimension_id:
        raise ScaleError(
            "uom_not_convertible",
            "La unidad no es convertible a la unidad base de la versión.",
            "uom",
        )
    if not components:
        raise ScaleError("no_components", "La versión no tiene componentes.", "version")
    quantity = q(to_unit(requested, unit, base_uom))
    low, high = version.min_scale_quantity, version.max_scale_quantity
    if (low is not None and quantity < low) or (high is not None and quantity > high):
        raise ScaleError(
            "quantity_out_of_range",
            "La cantidad está fuera del rango de escalado de la versión.",
            minimum=low,
            maximum=high,
        )
    with localcontext(_CONTEXT):
        factor = quantity / version.base_quantity
    result = ScaleResult(version, requested, unit, quantity, factor)
    for item in components:
        with localcontext(_CONTEXT):
            exact = q(item.quantity * factor)
        rounded = q(exact, line_decimals(item.uom))
        low_tol, high_tol = tolerance_limits(
            item.tolerance_mode, item.lower_tolerance, item.upper_tolerance, exact
        )
        result.lines.append(ScaledLine(item, exact, rounded, Decimal(0), q(low_tol), q(high_tol)))
    _totals(result)
    result.residual_tolerance = q(sum_tolerance(version, quantity))
    balance = next((line for line in result.lines if line.component.is_balance), None)
    if balance is not None and result.residual != 0:
        result.balance_line = balance.component.line_no
        delta = to_unit(result.residual, base_uom, balance.component.uom)
        adjusted = q(balance.quantity + delta, line_decimals(balance.component.uom))
        balance.adjustment = adjusted - balance.quantity
        balance.quantity = adjusted
        deviation = adjusted - balance.exact
        if adjusted <= 0 or deviation < -balance.lower_limit or deviation > balance.upper_limit:
            raise ScaleError(
                "balance_line_out_of_tolerance",
                f"La línea de balance {balance.component.line_no} quedaría en {adjusted} "
                f"{balance.component.uom.code}, fuera de su tolerancia.",
                line_no=balance.component.line_no,
                adjusted=adjusted,
            )
        _totals(result)
    elif balance is not None:
        result.balance_line = balance.component.line_no
    if abs(result.residual) > result.residual_tolerance:
        raise ScaleError(
            "rounding_residual_out_of_tolerance",
            f"El residuo de redondeo ({result.residual} {base_uom.code}) supera la tolerancia "
            f"de suma ({result.residual_tolerance} {base_uom.code}) y la versión no tiene línea "
            "de balance."
            if balance is None
            else f"Tras ajustar la línea de balance queda un residuo de {result.residual} "
            f"{base_uom.code}, fuera de la tolerancia de suma.",
            residual=result.residual,
            tolerance=result.residual_tolerance,
        )
    return result


def _totals(result: ScaleResult) -> None:
    base_uom = result.version.base_uom
    exact = sum(
        (to_unit(line.exact, line.component.uom, base_uom) for line in result.lines), Decimal(0)
    )
    total = sum(
        (to_unit(line.quantity, line.component.uom, base_uom) for line in result.lines), Decimal(0)
    )
    result.exact_total = q(exact)
    result.total = q(total)
    result.residual = q(exact - total)


def line_percent(item: RecipeComponent, version: RecipeVersion) -> Decimal:
    """Porcentaje de la línea sobre la cantidad base (solo para mostrar)."""
    with localcontext(_CONTEXT):
        value = to_unit(item.quantity, item.uom, version.base_uom) * 100 / version.base_quantity
    return q(value, PERCENT_PLACES)
