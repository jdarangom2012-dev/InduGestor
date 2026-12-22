"""Transformaciones y validaciones de la lista cerrada de un perfil.

Cada una falla con un mensaje claro y nunca adivina: un número con otro separador, una fecha
con otro formato o un texto vacío donde se exige valor son errores, no se corrigen solos.
"""

import zoneinfo
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from . import safe_regex

CONTROL = {chr(code) for code in range(32)} - {"\t"}


class FieldError(Exception):
    def __init__(self, code: str, message: str, severity: str = "error") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.severity = severity


def to_decimal(text: str, numbers: dict[str, str]) -> Decimal:
    value = text.strip()
    thousands = numbers["thousands_separator"]
    decimal = numbers["decimal_separator"]
    if thousands:
        value = value.replace(thousands, "")
    other = "," if decimal == "." else "."
    if other in value and other != thousands:
        raise FieldError(
            "invalid_decimal", f"«{text[:40]}» no usa el separador decimal «{decimal}»."
        )
    if decimal != ".":
        value = value.replace(decimal, ".")
    if not value or any(ch not in "+-0123456789." for ch in value) or value.count(".") > 1:
        raise FieldError("invalid_decimal", f"«{text[:40]}» no es un número válido.")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise FieldError("invalid_decimal", f"«{text[:40]}» no es un número válido.") from None
    if not number.is_finite():
        raise FieldError("invalid_decimal", f"«{text[:40]}» no es un número válido.")
    return number


def to_datetime(text: str, fmt: str, tz: str) -> datetime:
    try:
        parsed = datetime.strptime(text.strip(), fmt)
    except ValueError:
        raise FieldError(
            "invalid_date", f"«{text[:40]}» no tiene el formato de fecha «{fmt}»."
        ) from None
    return parsed.replace(tzinfo=zoneinfo.ZoneInfo(tz))


def apply(
    value: str | None,
    transforms: list[dict[str, Any]],
    get: Any,
    definition: dict[str, Any],
) -> str | None:
    """Aplica las transformaciones en orden. ``get(source)`` lee otro campo del registro."""
    for item in transforms:
        op = item["op"]
        if op == "constant":
            value = item["value"]
            continue
        if value is None:
            continue
        if op == "trim":
            value = value.strip()
        elif op == "upper":
            value = value.upper()
        elif op == "lower":
            value = value.lower()
        elif op == "strip_zeros":
            stripped = value.lstrip("0")
            value = stripped or ("0" if value else value)
        elif op == "pad_zeros":
            if len(value) > item["length"]:
                raise FieldError(
                    "too_long", f"«{value[:40]}» supera {item['length']} caracteres al completar."
                )
            value = value.zfill(item["length"])
        elif op == "decimal":
            value = format(to_decimal(value, definition["numbers"]), "f")
        elif op == "date":
            zone = definition["dates"]["timezone"]
            value = to_datetime(value, item["format"], zone).isoformat()
        elif op == "substring":
            start = item["start"] - 1
            value = value[start : start + item["length"]]
        elif op == "concat":
            parts = [value]
            for source in item["sources"]:
                part = get(source)
                if part is None:
                    raise FieldError("missing_value", "Falta un campo para concatenar.")
                parts.append(part)
            value = item.get("separator", "").join(parts)
    return value


def check_text(value: str, limit: int) -> None:
    if len(value) > limit:
        raise FieldError("too_long", f"El valor supera {limit} caracteres.")
    if any(ch in CONTROL for ch in value):
        raise FieldError("control_characters", "El valor contiene caracteres de control.")


def validate(
    value: Any, validations: list[dict[str, Any]], display: str | None
) -> list[FieldError]:
    """Errores o advertencias de las validaciones declaradas (``value`` ya convertido)."""
    found: list[FieldError] = []
    for item in validations:
        rule = item["rule"]
        severity = item.get("severity", "error")
        if rule == "required":
            if value is None or value == "":
                found.append(FieldError("required", "Valor obligatorio.", severity))
            continue
        if value is None or value == "":
            continue
        text = display if display is not None else str(value)
        if rule == "length":
            low, high = item.get("min", 0), item.get("max", 10**6)
            if not low <= len(text) <= high:
                found.append(
                    FieldError("length", f"Largo fuera de {low} a {high} caracteres.", severity)
                )
        elif rule == "pattern":
            if safe_regex.fullmatch(item["regex"], text) is None:
                found.append(FieldError("pattern", "El valor no cumple el patrón.", severity))
        elif rule == "range":
            try:
                number = value if isinstance(value, Decimal | int) else Decimal(text)
            except InvalidOperation:
                found.append(FieldError("range", "El valor no es numérico.", severity))
                continue
            if "min" in item and number < Decimal(str(item["min"])):
                found.append(FieldError("range", f"Menor que {item['min']}.", severity))
            if "max" in item and number > Decimal(str(item["max"])):
                found.append(FieldError("range", f"Mayor que {item['max']}.", severity))
    return found
