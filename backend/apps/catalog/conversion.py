"""Conversión de unidades con ``Decimal`` (servicio reutilizable, sin dependencias HTTP).

Fórmula oficial, pasando por la unidad base de la dimensión::

    valor_base = valor_origen * factor_origen + offset_origen
    valor_destino = (valor_base - offset_destino) / factor_destino

- Nunca ``float``: entradas, factores y resultados son ``Decimal``.
- Los pasos intermedios usan un contexto de 50 dígitos y no se redondean.
- Solo el resultado final se redondea, con ``ROUND_HALF_UP``, a los decimales de presentación
  de la unidad destino (o a los indicados, 0..12).
- Solo entre unidades activas de la misma dimensión.
- Se rechaza un valor por debajo del mínimo físico de la dimensión (cero absoluto).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from typing import Any

from .models import DECIMAL_DIGITS, DECIMAL_PLACES, DISPLAY_DECIMALS_MAX, UnitOfMeasure

_CONTEXT = Context(prec=50)


class ConversionError(Exception):
    def __init__(self, code: str, message: str, field: str = "value") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


@dataclass(frozen=True)
class Conversion:
    value: Decimal  # redondeado para presentar
    exact: Decimal  # sin redondear (precisión interna)
    decimals: int
    source: UnitOfMeasure
    target: UnitOfMeasure


def parse_quantity(raw: Any, field: str = "value") -> Decimal:
    """Cantidad decimal con a lo sumo 24 dígitos y 12 decimales. No acepta float."""
    if isinstance(raw, bool | float):
        raise ConversionError(
            "invalid_number", "Envía la cantidad como texto o entero decimal.", field
        )
    text = str(raw).strip() if raw is not None else ""
    if not text:
        raise ConversionError("required", "La cantidad es obligatoria.", field)
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ConversionError("invalid_number", "Cantidad no válida.", field) from None
    if not value.is_finite():
        raise ConversionError("invalid_number", "Cantidad no válida.", field)
    exponent = value.as_tuple().exponent
    places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    integer_digits = value.adjusted() + 1 if value != 0 and value.adjusted() >= 0 else 0
    if places > DECIMAL_PLACES or integer_digits > DECIMAL_DIGITS - DECIMAL_PLACES:
        raise ConversionError(
            "out_of_range",
            f"Usa a lo sumo {DECIMAL_DIGITS - DECIMAL_PLACES} enteros y {DECIMAL_PLACES} decimales.",
            field,
        )
    return value


def to_base(value: Decimal, unit: UnitOfMeasure) -> Decimal:
    with localcontext(_CONTEXT):
        return value * unit.factor + unit.offset


def from_base(value: Decimal, unit: UnitOfMeasure) -> Decimal:
    with localcontext(_CONTEXT):
        return (value - unit.offset) / unit.factor


def round_half_up(value: Decimal, decimals: int) -> Decimal:
    with localcontext(_CONTEXT):
        return value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def convert(
    value: Decimal, source: UnitOfMeasure, target: UnitOfMeasure, decimals: int | None = None
) -> Conversion:
    if not source.is_active:
        raise ConversionError("inactive_unit", "La unidad de origen está inactiva.", "from_uom")
    if not target.is_active:
        raise ConversionError("inactive_unit", "La unidad de destino está inactiva.", "to_uom")
    if source.dimension_id != target.dimension_id:
        raise ConversionError(
            "incompatible_units",
            "Solo se convierten unidades de la misma dimensión.",
            "to_uom",
        )
    if decimals is not None and not 0 <= decimals <= DISPLAY_DECIMALS_MAX:
        raise ConversionError("out_of_range", "Usa de 0 a 12 decimales.", "decimals")
    base = to_base(value, source)
    minimum = source.dimension.minimum_base_value
    if minimum is not None and base < minimum:
        raise ConversionError(
            "below_physical_minimum",
            "El valor es inferior al mínimo físico de la dimensión (cero absoluto).",
        )
    exact = from_base(base, target)
    places = target.display_decimals if decimals is None else decimals
    return Conversion(round_half_up(exact, places), exact, places, source, target)
