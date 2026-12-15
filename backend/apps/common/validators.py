"""Validadores compartidos sin dependencias entre aplicaciones."""

import zoneinfo
from functools import cache

from django.core.exceptions import ValidationError


@cache
def available_timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def validate_timezone(value: str) -> None:
    """Zona horaria IANA existente (p. ej. ``America/Bogota``)."""
    if value not in available_timezones():
        raise ValidationError(
            "Zona horaria desconocida. Usa un nombre IANA, p. ej. America/Bogota."
        )
