"""Dominio de HMI Lite: dispositivos, tags, valores y calidad del dato."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
MIN_INTERVAL_MS = 100
MAX_INTERVAL_MS = 3_600_000
STALE_CYCLES = 3
BACKOFF_MIN_S = 1.0
BACKOFF_MAX_S = 60.0
# Variación aleatoria de la espera (±20 %) para que los equipos no reintenten a la vez.
BACKOFF_JITTER = 0.2
READ_TIMEOUT_S = 10.0

# Claves de un perfil de conexión que solo admiten una referencia a variable de entorno.
SECRET_KEY_RE = re.compile(r"(pass|secret|token|key|credential|cert)", re.IGNORECASE)
SECRET_REF_RE = re.compile(r"^env:[A-Z_][A-Z0-9_]{0,63}$")
REDACTED = "***"


class AccessMode(StrEnum):
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"


class DataType(StrEnum):
    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    STRING = "string"


class Quality(StrEnum):
    GOOD = "good"
    UNCERTAIN = "uncertain"
    BAD = "bad"
    STALE = "stale"


class DeviceState(StrEnum):
    STOPPED = "stopped"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    BACKOFF = "backoff"
    DISABLED = "disabled"


# Motivos de calidad.
REASON_OUT_OF_RANGE = "out_of_range"
REASON_RECONNECTED = "first_value_after_reconnect"
REASON_DEVICE_UNREACHABLE = "device_unreachable"
REASON_NO_UPDATE = "no_update"
REASON_RESTORED = "restored_after_restart"
REASON_READ_TIMEOUT = "read_timeout"
# Motivos que vienen del dispositivo completo: generan un evento del dispositivo, no uno por tag.
DEVICE_REASONS = frozenset({REASON_DEVICE_UNREACHABLE, REASON_NO_UPDATE, REASON_RESTORED})


@dataclass(frozen=True, slots=True)
class DeviceConfig:
    id: str
    code: str
    name: str
    driver: str
    endpoint_profile: dict[str, Any]
    enabled: bool


@dataclass(frozen=True, slots=True)
class TagConfig:
    id: str
    device_id: str
    code: str
    name: str
    address: str
    data_type: DataType
    access: AccessMode = AccessMode.READ_ONLY
    scale: Decimal = Decimal(1)
    offset: Decimal = Decimal(0)
    unit: str | None = None
    poll_interval_ms: int = 1000
    deadband: Decimal = Decimal(0)
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class ReadResult:
    tag_id: str
    value: Any = None
    error: str | None = None


@dataclass(slots=True)
class TagValue:
    tag_id: str
    tag_code: str
    device_id: str
    value: Any
    quality: Quality
    reason: str | None
    source_ts: datetime
    received_ts: datetime
    sequence: int
    persisted_value: Any = None
    persisted_quality: Quality | None = None
    last_update: float = 0.0
    pending_reconnect: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


class DeviceError(Exception):
    """Falla del dispositivo completo (conexión o lectura)."""


def is_secret_key(key: str) -> bool:
    return bool(SECRET_KEY_RE.search(key))


def redact_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Copia del perfil con las referencias a secretos ocultas."""
    return {
        key: (REDACTED if is_secret_key(key) else value) for key, value in (profile or {}).items()
    }


def merge_profile(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Un valor redactado en una edición conserva la referencia guardada."""
    merged = dict(new)
    for key, value in new.items():
        if value == REDACTED and is_secret_key(key) and key in old:
            merged[key] = old[key]
    return merged


def check_profile_secrets(profile: dict[str, Any]) -> list[str]:
    """Errores si una clave de secreto trae un valor que no es ``env:NOMBRE``."""
    errors = []
    for key, value in profile.items():
        if is_secret_key(key) and not (isinstance(value, str) and SECRET_REF_RE.match(value)):
            errors.append(
                f"«{key}» solo admite una referencia a variable de entorno (env:NOMBRE); "
                "nunca el secreto."
            )
    return errors


def scale_value(raw: Any, tag: TagConfig) -> Any:
    """Aplica escala y desplazamiento con aritmética decimal a los tipos numéricos."""
    if tag.data_type == DataType.BOOL:
        if isinstance(raw, str):
            return raw.strip().lower() in {"1", "true", "on"}
        return bool(raw) if not isinstance(raw, int | float) else float(raw) >= 0.5
    if tag.data_type == DataType.STRING:
        return str(raw)
    number = Decimal(str(raw)) * tag.scale + tag.offset
    if tag.data_type == DataType.INT:
        return int(number.to_integral_value())
    return float(number)


def out_of_range(value: Any, tag: TagConfig) -> bool:
    if tag.data_type not in (DataType.INT, DataType.FLOAT) or value is None:
        return False
    number = Decimal(str(value))
    if tag.min_value is not None and number < tag.min_value:
        return True
    return tag.max_value is not None and number > tag.max_value


def beyond_deadband(old: Any, new: Any, tag: TagConfig) -> bool:
    if old is None:
        return new is not None
    if tag.data_type in (DataType.INT, DataType.FLOAT) and new is not None:
        return abs(Decimal(str(new)) - Decimal(str(old))) > tag.deadband or (
            tag.deadband == 0 and new != old
        )
    return new != old
