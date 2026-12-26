"""Contrato común de los drivers (ADR-0007 y ADR-0009).

Leer es obligatorio. Escribir es opcional: solo los drivers que declaran la capacidad ``write``
implementan ``write``, y el servicio de comandos la usa únicamente con una política publicada.
"""

from __future__ import annotations

import math
import os
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from ..domain import DataType, DeviceError, ReadResult, TagConfig

# Motivos de error de lectura comunes. Nunca llevan direcciones IP, credenciales ni trazas.
ERR_CONNECT = "connect_failed"
ERR_TIMEOUT = "read_timeout"
ERR_CLOSED = "connection_lost"
ERR_SECRET_MISSING = "secret_env_missing"
ERR_INVALID_VALUE = "invalid_value"
ERR_TYPE_MISMATCH = "type_mismatch"
ERR_NOT_WRITABLE = "address_not_writable"
ERR_WRITE_TIMEOUT = "write_timeout"


class WriteRejected(Exception):
    """El equipo recibió la escritura y la rechazó (enclavamiento, rango, acceso).

    El motivo es un código corto, sin datos de conexión: se muestra como rechazo, no como error.
    """


@dataclass(frozen=True, slots=True)
class DriverInfo:
    """Ficha del driver: lo que declara y lo que se probó, sin afirmaciones generales."""

    id: str
    label: str
    version: str
    library: str
    capabilities: tuple[str, ...]
    data_types: tuple[str, ...]
    address_help: str
    profile_fields: tuple[dict[str, Any], ...]
    tested_against: tuple[str, ...]
    limits: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "version": self.version,
            "library": self.library,
            "capabilities": list(self.capabilities),
            "data_types": list(self.data_types),
            "address_help": self.address_help,
            "profile_fields": [dict(item) for item in self.profile_fields],
            "tested_against": list(self.tested_against),
            "limits": dict(self.limits),
            "write": "write" in self.capabilities,
        }


class PlcDriver(Protocol):
    """Lo que el motor de lectura espera de un driver."""

    name: str

    async def connect(self) -> None: ...

    async def disconnect(self) -> None: ...

    async def read_batch(self, tags: list[TagConfig]) -> list[ReadResult]: ...

    def health(self) -> dict[str, Any]: ...

    async def test(self) -> dict[str, Any]: ...


class WritableDriver(PlcDriver, Protocol):
    """Driver con la capacidad ``write``. ``raw`` ya viene sin escala ni desplazamiento."""

    async def write(self, tag: TagConfig, raw: Any) -> None: ...


def unscale(value: Any, tag: TagConfig) -> Any:
    """Valor de ingeniería → valor crudo del equipo, inverso de ``domain.scale_value``.

    Lanza ``ValueError`` si el resultado no cabe en el tipo (por ejemplo un entero con decimales).
    """
    if tag.data_type == DataType.BOOL:
        if not isinstance(value, bool):
            raise ValueError(ERR_TYPE_MISMATCH)
        return value
    if tag.data_type == DataType.STRING:
        raise ValueError(ERR_NOT_WRITABLE)
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise ValueError(ERR_TYPE_MISMATCH)  # noqa: TRY004 - los llamadores esperan ValueError
    number = (Decimal(str(value)) - tag.offset) / tag.scale
    if tag.data_type == DataType.INT:
        if number != number.to_integral_value():
            raise ValueError(ERR_INVALID_VALUE)
        return int(number)
    return float(number)


class DriverStats:
    """Contadores del driver para el diagnóstico. Solo cifras y motivos, nunca datos de conexión."""

    def __init__(self) -> None:
        self.requests = 0
        self.request_errors = 0
        self.last_request_ms: float | None = None
        self.last_plan: dict[str, Any] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=50)

    def as_dict(self) -> dict[str, Any]:
        return {
            "requests_total": self.requests,
            "request_errors_total": self.request_errors,
            "last_request_ms": self.last_request_ms,
            "plan": dict(self.last_plan),
        }


def resolve_secret(profile: dict[str, Any], key: str) -> str | None:
    """Lee el secreto de la variable de entorno referida. Nunca se guarda ni se registra."""
    ref = profile.get(key)
    if not ref:
        return None
    value = os.environ.get(str(ref).removeprefix("env:"))
    if value is None:
        raise DeviceError(ERR_SECRET_MISSING)
    return value


def coerce(value: Any, data_type: DataType) -> Any:
    """Comprueba que el valor leído encaja con el tipo del tag; si no, ``ValueError``."""
    if isinstance(value, list | tuple | dict | bytes | bytearray):
        raise ValueError(ERR_TYPE_MISMATCH)  # noqa: TRY004 - los llamadores esperan ValueError
    if data_type == DataType.BOOL:
        if isinstance(value, bool):
            return value
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
        raise ValueError(ERR_TYPE_MISMATCH)
    if data_type == DataType.STRING:
        if isinstance(value, str):
            return value
        raise ValueError(ERR_TYPE_MISMATCH)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int | float):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(ERR_INVALID_VALUE)
        return value
    raise ValueError(ERR_TYPE_MISMATCH)
